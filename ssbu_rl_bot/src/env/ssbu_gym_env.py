"""
Environnement Gymnasium 60 FPS pour Super Smash Bros. Ultimate (Ryujinx RAM & Simulateur).
Compatible Stable-Baselines3 & sb3-contrib (RecurrentPPO / MlpLstmPolicy).
Intègre nativement le Curriculum Learning (Standard, Off-Stage Recovery, Defense Pressure).
"""

from __future__ import annotations

import random
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import gymnasium as gym
import numpy as np
from stable_baselines3.common.vec_env import DummyVecEnv

from ..controller.micro_macros import FrameMacroExecutor
from ..controller.vgamepad_driver import VirtualGamepadDriver
from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import ControllerCommand
from ..memory.source_manager import AcquisitionMode, MemorySourceManager
from ..rewards.composite_reward import CompositeRewardEngine, RewardWeights
from .action_space import ActionSpaceMapper
from .observation_encoder import OBSERVATION_DIM, ObservationEncoder


class SSBUGymEnv(gym.Env):
    """Environnement RL déterministe pour SSBU (mode Simulateur 5000+ FPS ou Ryujinx Live 60 FPS)."""

    metadata = {"render_modes": ["none"]}

    def __init__(
        self,
        acquisition_mode: AcquisitionMode = AcquisitionMode.SIMULATOR,
        bot_player_index: int = 0,
        max_episode_frames: int = 3600,  # 60 secondes à 60 FPS par épisode d'entraînement
        curriculum_enabled: bool = True,
        opponent_style: str = "habit_roller",
        reward_weights: Optional[RewardWeights] = None,
        gamepad: Optional[VirtualGamepadDriver] = None,
        seed: Optional[int] = None,
    ) -> None:
        super().__init__()
        self.acquisition_mode = acquisition_mode
        self.max_episode_frames = max_episode_frames
        self.curriculum_enabled = curriculum_enabled
        self.base_opponent_style = opponent_style
        self._rng = random.Random(seed)
        self.curriculum_probs: Tuple[float, float] = (0.32, 0.48)  # (offstage, +defense)

        # Support Ligue Self-Play Neuronal (individuel ou batché GPU via BatchedGPUSelfPlayVecEnv)
        self._self_play_model: Any = None
        self._self_play_prob: float = 0.0
        self._use_self_play_this_ep: bool = False
        self._batched_sp_managed: bool = False
        self._batched_opp_cmd: Optional[ControllerCommand] = None
        self._opp_lstm_states: Any = None
        self._opp_ep_start = np.ones((1,), dtype=bool)

        self.observation_space = gym.spaces.Box(
            low=-5.0, high=5.0, shape=(OBSERVATION_DIM,), dtype=np.float32
        )
        self.action_space = ActionSpaceMapper.create_gym_space()

        self.source = MemorySourceManager(
            mode=acquisition_mode,
            bot_player_index=bot_player_index,
            opponent_style=opponent_style,
        )
        self.source.connect()

        self.encoder = ObservationEncoder()
        self.reward_engine = CompositeRewardEngine(
            encoder=self.encoder, weights=reward_weights
        )
        self.macro_executor = FrameMacroExecutor()
        self.gamepad = gamepad

        self._prev_state: Optional[GameStateSnapshot] = None
        self._episode_frames: int = 0
        self._habit_probs: Tuple[float, float, float, float] = (0.25, 0.25, 0.25, 0.25)
        self.episode_stats: Dict[str, float] = {}

    def set_habit_probabilities(self, probs: Sequence[float]) -> None:
        """Permet au Profiler du Mode 3 d'injecter les probabilités d'habitudes adverses."""
        if len(probs) == 4:
            self._habit_probs = (
                float(probs[0]),
                float(probs[1]),
                float(probs[2]),
                float(probs[3]),
            )

    def set_self_play_opponent(self, frozen_sb3_model: Any, probability: float = 0.45) -> None:
        """Active le Self-Play contre un clone neuronal RecurrentPPO figé sur `probability` des matchs."""
        self._self_play_model = frozen_sb3_model
        self._self_play_prob = max(0.0, min(1.0, float(probability)))

    def set_curriculum_distribution(self, offstage_prob: float, defense_prob: float) -> None:
        """Ajuste dynamiquement la proportion d'épisodes Off-Stage Recovery et Defense Pressure."""
        p_off = max(0.0, min(1.0, offstage_prob))
        p_def = max(p_off, min(1.0, p_off + defense_prob))
        self.curriculum_probs = (p_off, p_def)

    def reset(
        self,
        *,
        seed: Optional[int] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[np.ndarray, Dict[str, Any]]:
        super().reset(seed=seed)
        if seed is not None:
            self._rng.seed(seed)

        self.macro_executor.clear()
        self.reward_engine.reset()
        self._episode_frames = 0

        # Rotation automatique des archétypes adverses et du Self-Play neuronal
        self._use_self_play_this_ep = (
            (self._self_play_model is not None or self._batched_sp_managed)
            and self.acquisition_mode == AcquisitionMode.SIMULATOR
            and self._rng.random() < self._self_play_prob
        )
        self._batched_opp_cmd = None
        self._opp_lstm_states = None
        self._opp_ep_start = np.ones((1,), dtype=bool)

        if self.base_opponent_style == "mixed_league":
            chosen_style = self._rng.choice(
                ["balanced", "aggressive", "shield_camper", "edgeguarder", "habit_roller"]
            )
            self.source.simulator.opponent_style = chosen_style
        else:
            self.source.simulator.opponent_style = self.base_opponent_style

        # Curriculum Learning : force le bot à pratiquer intensivement la Recovery et la Défense !
        scenario = "standard"
        if options and "scenario" in options:
            scenario = str(options["scenario"])
        elif self.curriculum_enabled and self.acquisition_mode == AcquisitionMode.SIMULATOR:
            r = self._rng.random()
            if r < self.curriculum_probs[0]:
                scenario = "offstage_recovery"
            elif r < self.curriculum_probs[1]:
                scenario = "defense_pressure"

        self._prev_state = self.source.reset(scenario=scenario)
        self.episode_stats = {
            "total_reward": 0.0,
            "recovery_reward": 0.0,
            "defense_reward": 0.0,
            "offense_reward": 0.0,
            "oos_reward": 0.0,
            "preventable_sds": 0.0,
        }

        obs = self.encoder.encode(self._prev_state, habit_probs=self._habit_probs)
        return obs, {"scenario": scenario, "frame": self._prev_state.frame_count}

    def step(
        self, action: np.ndarray | Sequence[int]
    ) -> Tuple[np.ndarray, float, bool, bool, Dict[str, Any]]:
        if self._prev_state is None:
            obs, info = self.reset()
            return obs, 0.0, False, False, info

        self._episode_frames += 1

        # 1. Décodage de l'action PPO + exécution éventuelle d'une micro-macro en cours
        raw_cmd = ActionSpaceMapper.decode(action, macro_executor=self.macro_executor)
        final_cmd = self.macro_executor.resolve_frame_command(raw_cmd)

        # 2. Envoi à la manette virtuelle vgamepad si connectée en live sur Ryujinx
        if self.gamepad is not None and self.acquisition_mode == AcquisitionMode.RYUJINX_LIVE:
            self.gamepad.send(final_cmd)

        # 2b. Inférence du clone Self-Play adverse (pré-batchée GPU ou individuelle)
        opp_cmd: Optional[ControllerCommand] = None
        if self._batched_opp_cmd is not None:
            opp_cmd = self._batched_opp_cmd
            self._batched_opp_cmd = None
        elif self._use_self_play_this_ep and self._self_play_model is not None:
            flipped_state = GameStateSnapshot(
                frame_count=self._prev_state.frame_count,
                timestamp_ns=self._prev_state.timestamp_ns,
                is_in_match=self._prev_state.is_in_match,
                stage=self._prev_state.stage,
                bot=self._prev_state.opponent,
                opponent=self._prev_state.bot,
            )
            opp_obs = self.encoder.encode(flipped_state).reshape(1, -1)
            opp_act, self._opp_lstm_states = self._self_play_model.predict(
                opp_obs,
                state=self._opp_lstm_states,
                episode_start=self._opp_ep_start,
                deterministic=False,
            )
            self._opp_ep_start = np.zeros((1,), dtype=bool)
            opp_cmd = ActionSpaceMapper.decode(opp_act[0])

        # 3. Acquisition de l'état à la frame t+1
        next_state = self.source.next_state(applied_cmd=final_cmd, opp_cmd=opp_cmd)
        if next_state is None:
            next_state = self._prev_state

        sim_events = (
            self.source.simulator.last_events
            if self.acquisition_mode == AcquisitionMode.SIMULATOR
            else None
        )

        # 4. Calcul du Reward Shaping multi-piliers
        reward, breakdown = self.reward_engine.compute(
            self._prev_state, final_cmd, next_state, sim_events=sim_events
        )

        self.episode_stats["total_reward"] += reward
        self.episode_stats["recovery_reward"] += breakdown["recovery"]
        self.episode_stats["defense_reward"] += breakdown["defense_tech"]
        self.episode_stats["offense_reward"] += breakdown["offense_spacing"]
        self.episode_stats["oos_reward"] += breakdown["oos_punish"]
        self.episode_stats["preventable_sds"] += breakdown["preventable_sd"]

        # 5. Conditions de fin d'épisode
        terminated = (
            not next_state.is_in_match
            or next_state.bot.stocks <= 0
            or next_state.opponent.stocks <= 0
        )
        truncated = self._episode_frames >= self.max_episode_frames

        self._prev_state = next_state
        obs = self.encoder.encode(next_state, habit_probs=self._habit_probs)

        info: Dict[str, Any] = {
            "reward_breakdown": breakdown,
            "bot_stocks": next_state.bot.stocks,
            "opp_stocks": next_state.opponent.stocks,
            "bot_percent": next_state.bot.percent,
            "opp_percent": next_state.opponent.percent,
        }
        if terminated or truncated:
            info["episode_summary"] = dict(self.episode_stats)

        return obs, float(reward), terminated, truncated, info

    def close(self) -> None:
        if self.gamepad is not None:
            self.gamepad.release_all()
        self.source.close()


class BatchedGPUSelfPlayVecEnv(DummyVecEnv):
    """
    Environnement vectorisé haute performance pour GPU NVIDIA RTX (RTX 3050 / RTX 5060+).
    Regroupe les prédictions du clone neuronal Self-Play des 32/64 arènes en UN SEUL appel
    CUDA `[N_envs, 48]` par frame (au lieu de 32/64 lancements de noyaux `[1, 48]` séparés).
    """

    def __init__(self, env_fns: List[Callable[[], gym.Env]]) -> None:
        super().__init__(env_fns)
        self._batched_sp_model: Any = None
        self._sp_obs_buffer = np.zeros((self.num_envs, OBSERVATION_DIM), dtype=np.float32)
        self._sp_lstm_states: Any = None
        self._sp_ep_starts = np.ones((self.num_envs,), dtype=bool)

    def enable_batched_self_play(self, frozen_sb3_model: Any, probability: float = 0.45) -> None:
        """Active le Self-Play GPU batché sur l'ensemble des arènes parallèles."""
        self._batched_sp_model = frozen_sb3_model
        self._sp_lstm_states = None
        self._sp_ep_starts = np.ones((self.num_envs,), dtype=bool)
        p = max(0.0, min(1.0, float(probability)))
        for env in self.envs:
            if isinstance(env, SSBUGymEnv):
                env._self_play_model = None
                env._batched_sp_managed = True
                env._self_play_prob = p
                env._use_self_play_this_ep = (
                    env.acquisition_mode == AcquisitionMode.SIMULATOR and env._rng.random() < p
                )

    def step_wait(self):
        if self._batched_sp_model is not None:
            any_active = False
            for idx, env in enumerate(self.envs):
                if isinstance(env, SSBUGymEnv) and env._use_self_play_this_ep and env._prev_state is not None:
                    any_active = True
                    st = env._prev_state
                    flipped = GameStateSnapshot(
                        frame_count=st.frame_count,
                        timestamp_ns=st.timestamp_ns,
                        is_in_match=st.is_in_match,
                        stage=st.stage,
                        bot=st.opponent,
                        opponent=st.bot,
                    )
                    self._sp_obs_buffer[idx] = env.encoder.encode(flipped)

            if any_active:
                opp_acts, self._sp_lstm_states = self._batched_sp_model.predict(
                    self._sp_obs_buffer,
                    state=self._sp_lstm_states,
                    episode_start=self._sp_ep_starts,
                    deterministic=False,
                )
                self._sp_ep_starts.fill(False)
                for idx, env in enumerate(self.envs):
                    if isinstance(env, SSBUGymEnv) and env._use_self_play_this_ep:
                        env._batched_opp_cmd = ActionSpaceMapper.decode(opp_acts[idx])

        obs, rews, dones, infos = super().step_wait()
        if self._batched_sp_model is not None:
            # Réinitialise proprement la mémoire LSTM uniquement sur les arènes dont le match s'est terminé
            self._sp_ep_starts = np.logical_or(self._sp_ep_starts, dones)
        return obs, rews, dones, infos
