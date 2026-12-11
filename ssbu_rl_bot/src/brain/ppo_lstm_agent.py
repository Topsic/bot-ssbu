"""
Agent RecurrentPPO (Actor-Critic + LSTM via sb3-contrib) optimisé GPU CUDA.
Supporte :
- L'inférence temps réel à 60 FPS (< 0.8 ms) avec maintien de l'état caché LSTM.
- L'échantillonnage calibré par Température (tau) pour les Modes 2 (Human) et 3 (Coaching DDA).
- L'apprentissage en ligne (Online RL Fine-Tuning) pendant un match en Mode 3.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import warnings

import gymnasium as gym
import numpy as np
import torch
import torch.nn.functional as F
from sb3_contrib import RecurrentPPO
from stable_baselines3.common.callbacks import BaseCallback

from .rtx_gpu_optimizer import RTXHardwareProfile, get_optimal_rtx_profile

# Masque l'avertissement générique SB3 MlpPolicy/MlpLstmPolicy sur GPU CUDA
warnings.filterwarnings("ignore", message=".*You are trying to run PPO on the GPU.*")


def resolve_torch_device(device: str = "auto") -> str:
    """Sélectionne et optimise automatiquement le GPU NVIDIA RTX (Turing/Ampere/Ada/Blackwell)."""
    return get_optimal_rtx_profile(device).device_str


def format_torch_device_label(device_str: str) -> str:
    """Retourne le libellé matériel complet de la carte RTX active."""
    if device_str.startswith("cuda") and torch.cuda.is_available():
        return get_optimal_rtx_profile(device_str).short_label
    return device_str.upper()


class SSBURecurrentPPOAgent:
    """Cerveau neuronal RecurrentPPO (MlpLstmPolicy) pour Super Smash Bros. Ultimate."""

    def __init__(
        self,
        env: gym.Env,
        learning_rate: float = 3e-4,
        n_steps: int = 512,
        batch_size: int = 128,
        n_epochs: int = 6,
        gamma: float = 0.993,
        gae_lambda: float = 0.95,
        clip_range: float = 0.2,
        ent_coef: float = 0.012,
        lstm_hidden_size: int = 256,
        device: str = "auto",
        tensorboard_log: Optional[str] = None,
    ) -> None:
        self.env = env
        self.rtx_profile: RTXHardwareProfile = get_optimal_rtx_profile(device)
        self.device_str = self.rtx_profile.device_str
        self.device_label = self.rtx_profile.short_label
        self._grad_scaler = torch.amp.GradScaler(
            "cuda",
            enabled=(self.rtx_profile.online_rl_amp_enabled and self.rtx_profile.amp_dtype_name == "float16"),
        )

        policy_kwargs: Dict[str, Any] = {
            "lstm_hidden_size": lstm_hidden_size,
            "n_lstm_layers": 1,
            "shared_lstm": False,
            "enable_critic_lstm": True,
            "net_arch": dict(pi=[256, 256], vf=[256, 256]),
            "ortho_init": True,
        }

        self.model = RecurrentPPO(
            policy="MlpLstmPolicy",
            env=env,
            learning_rate=learning_rate,
            n_steps=n_steps,
            batch_size=batch_size,
            n_epochs=n_epochs,
            gamma=gamma,
            gae_lambda=gae_lambda,
            clip_range=clip_range,
            ent_coef=ent_coef,
            policy_kwargs=policy_kwargs,
            tensorboard_log=tensorboard_log,
            device=self.device_str,
            verbose=0,
        )

        self._lstm_states: Any = None
        self._episode_start = np.ones((1,), dtype=bool)

        # Buffer léger pour l'apprentissage en direct (Mode 3 : Online Reinforcement Learning)
        self._online_obs: List[np.ndarray] = []
        self._online_actions: List[np.ndarray] = []
        self._online_rewards: List[float] = []
        self.online_updates_count: int = 0

    def reset_recurrent_state(self) -> None:
        """Réinitialise la mémoire court-terme LSTM au début d'un match ou d'un stock."""
        self._lstm_states = None
        self._episode_start = np.ones((1,), dtype=bool)

    @torch.no_grad()
    def predict_action(
        self,
        obs: np.ndarray,
        deterministic: bool = True,
        temperature: float = 1.0,
    ) -> np.ndarray:
        """
        Prédit l'action MultiDiscrete [9, 5, 8] à 60 FPS en conservant l'état caché LSTM.
        Si `deterministic=False` et `temperature != 1.0`, applique un scaling Softmax par branche.
        """
        obs_batch = np.asarray(obs, dtype=np.float32).reshape(1, -1)

        if deterministic or abs(temperature - 1.0) < 1e-3:
            action, self._lstm_states = self.model.predict(
                obs_batch,
                state=self._lstm_states,
                episode_start=self._episode_start,
                deterministic=deterministic,
            )
            self._episode_start = np.zeros((1,), dtype=bool)
            return np.asarray(action[0], dtype=np.int64)

        # Inférence directe PyTorch avec contrôle fin de la Température Softmax (DDA / Human-Like)
        policy = self.model.policy
        device = policy.device
        obs_tensor = torch.as_tensor(obs_batch, dtype=torch.float32, device=device)
        ep_tensor = torch.as_tensor(self._episode_start, dtype=torch.float32, device=device)

        if self._lstm_states is None:
            shape = (policy.lstm_actor.num_layers, 1, policy.lstm_actor.hidden_size)
            zeros = torch.zeros(shape, dtype=torch.float32, device=device)
            lstm_pi = (zeros, zeros.clone())
        else:
            lstm_pi = (
                torch.as_tensor(self._lstm_states[0], dtype=torch.float32, device=device),
                torch.as_tensor(self._lstm_states[1], dtype=torch.float32, device=device),
            )

        features = policy.extract_features(obs_tensor)
        pi_feat = features[0] if isinstance(features, tuple) else features

        latent_pi, lstm_pi = policy._process_sequence(pi_feat, lstm_pi, ep_tensor, policy.lstm_actor)
        latent_pi = policy.mlp_extractor.forward_actor(latent_pi)
        logits = policy.action_net(latent_pi)  # Concaténation des logits [9 + 5 + 8 = 22]

        tau = max(0.08, float(temperature))
        scaled_logits = logits / tau

        sampled_branches: List[int] = []
        offset = 0
        for dim in self.env.action_space.nvec:
            branch_logits = scaled_logits[0, offset : offset + int(dim)]
            probs = F.softmax(branch_logits, dim=-1)
            choice = int(torch.multinomial(probs, num_samples=1).item())
            sampled_branches.append(choice)
            offset += int(dim)

        # Format canonique identique à sb3-contrib RecurrentPPO.predict : (h_np, c_np)
        self._lstm_states = (
            lstm_pi[0].detach().cpu().numpy(),
            lstm_pi[1].detach().cpu().numpy(),
        )
        self._episode_start = np.zeros((1,), dtype=bool)
        return np.array(sampled_branches, dtype=np.int64)

    def record_online_transition(
        self,
        obs: np.ndarray,
        action: np.ndarray,
        reward: float,
        update_every: int = 360,
        online_lr: float = 1.5e-4,
    ) -> Optional[float]:
        """
        Stocke l'expérience temps réel en Mode 3 (Adaptive Coaching) et déclenche une
        mise à jour PPO rapide sur GPU toutes les `update_every` frames (~6 secondes).
        Retourne la loss moyenne si une mise à jour a eu lieu, sinon None.
        """
        self._online_obs.append(np.asarray(obs, dtype=np.float32))
        self._online_actions.append(np.asarray(action, dtype=np.int64))
        self._online_rewards.append(float(reward))

        if len(self._online_rewards) < update_every:
            return None

        loss_val = self._perform_fast_online_update(online_lr=online_lr)
        self._online_obs.clear()
        self._online_actions.clear()
        self._online_rewards.clear()
        self.online_updates_count += 1
        return loss_val

    def _perform_fast_online_update(self, online_lr: float = 1.5e-4) -> float:
        """Micro-update Actor-Critic sur fenêtre glissante (s'exécute en ~4 ms sur GPU RTX)."""
        policy = self.model.policy
        device = policy.device
        gamma = float(self.model.gamma)

        # Calcul des retours escomptés normalisés G_t
        returns: List[float] = []
        running_g = 0.0
        for r in reversed(self._online_rewards):
            running_g = r + gamma * running_g
            returns.append(running_g)
        returns.reverse()

        obs_t = torch.as_tensor(np.stack(self._online_obs), dtype=torch.float32, device=device)
        act_t = torch.as_tensor(np.stack(self._online_actions), dtype=torch.long, device=device)
        ret_t = torch.as_tensor(returns, dtype=torch.float32, device=device)

        n = obs_t.shape[0]
        shape = (policy.lstm_actor.num_layers, 1, policy.lstm_actor.hidden_size)
        z_pi = (torch.zeros(shape, device=device), torch.zeros(shape, device=device))
        z_vf = (torch.zeros(shape, device=device), torch.zeros(shape, device=device))
        ep_starts = torch.zeros((n,), dtype=torch.float32, device=device)
        ep_starts[0] = 1.0

        policy.train()
        total_loss_val = 0.0

        # Ajustement temporaire du LR pour stabiliser l'adaptation en ligne
        old_lrs = [pg["lr"] for pg in policy.optimizer.param_groups]
        for pg in policy.optimizer.param_groups:
            pg["lr"] = online_lr

        use_amp = self.rtx_profile.online_rl_amp_enabled and device.type == "cuda"
        amp_dtype = self.rtx_profile.amp_dtype

        try:
            for _ in range(2):
                policy.optimizer.zero_grad(set_to_none=True)
                with torch.amp.autocast("cuda", dtype=amp_dtype, enabled=use_amp):
                    dist, values = self._evaluate_sequence(policy, obs_t, z_pi, z_vf, ep_starts)
                    values = values.flatten()
                    advantages = ret_t - values.detach()
                    advantages = (advantages - advantages.mean()) / (advantages.std() + 1e-6)

                    log_prob = dist.log_prob(act_t)
                    entropy = dist.entropy().mean()

                    policy_loss = -(advantages * log_prob).mean()
                    value_loss = F.mse_loss(values, ret_t)
                    loss = policy_loss + 0.5 * value_loss - 0.01 * entropy

                if self._grad_scaler.is_enabled():
                    # Turing RTX 20xx (FP16 avec GradScaler)
                    self._grad_scaler.scale(loss).backward()
                    self._grad_scaler.unscale_(policy.optimizer)
                    torch.nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
                    self._grad_scaler.step(policy.optimizer)
                    self._grad_scaler.update()
                else:
                    # Ampere RTX 3050 / Ada RTX 40xx / Blackwell RTX 5060 (BF16 Tensor Cores sans scaler) ou CPU
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
                    policy.optimizer.step()
                total_loss_val = float(loss.item())
        finally:
            for pg, lr in zip(policy.optimizer.param_groups, old_lrs):
                pg["lr"] = lr
            policy.eval()

        return total_loss_val

    @staticmethod
    def _evaluate_sequence(
        policy: Any,
        obs_t: torch.Tensor,
        z_pi: Tuple[torch.Tensor, torch.Tensor],
        z_vf: Tuple[torch.Tensor, torch.Tensor],
        ep_starts: torch.Tensor,
    ) -> Tuple[Any, torch.Tensor]:
        features = policy.extract_features(obs_t)
        if isinstance(features, tuple):
            pi_f, vf_f = features
        else:
            pi_f = vf_f = features

        latent_pi, _ = policy._process_sequence(pi_f, z_pi, ep_starts, policy.lstm_actor)
        latent_vf, _ = policy._process_sequence(vf_f, z_vf, ep_starts, policy.lstm_critic)

        latent_pi = policy.mlp_extractor.forward_actor(latent_pi)
        latent_vf = policy.mlp_extractor.forward_critic(latent_vf)

        dist = policy._get_action_dist_from_latent(latent_pi)
        values = policy.value_net(latent_vf)
        return dist, values

    def train_offline(
        self,
        total_timesteps: int,
        callback: Optional[BaseCallback] = None,
    ) -> None:
        """Entraînement intensif PPO (ex: 5 000+ FPS sur le simulateur ou en Turbo Ryujinx)."""
        self.model.learn(total_timesteps=total_timesteps, callback=callback, reset_num_timesteps=False)

    def save_checkpoint(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.model.save(str(target))
        return target

    def load_checkpoint(self, path: str | Path) -> None:
        n_envs = int(getattr(self.env, "num_envs", 1))
        n_steps = int(self.model.n_steps)
        safe_bs = min(int(self.model.batch_size), n_steps * n_envs)
        self.model = RecurrentPPO.load(
            str(path),
            env=self.env,
            device=self.device_str,
            custom_objects={"n_steps": n_steps, "batch_size": safe_bs},
        )
        self.reset_recurrent_state()
