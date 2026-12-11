"""
Mode 4 : "Live Pro Training" (1-Frame God Reflexes + Online PPO + Auto-Save).
Conçu spécifiquement pour entraîner le bot EN DIRECT dans Ryujinx (ex: match 99 Vies
contre un CPU Niveau 9 de SSBU en VSync Unbounded F1, ou contre un joueur humain fort) :
- Zéro handicap DDA : latence 1 frame pure, 100% Parry/Tech/OoS/Two-Frame + Hard-Reads d'habitudes.
- Apprentissage Online PPO actif toutes les 360 frames sur le vrai moteur physique SSBU v13.0.3.
- Sauvegarde automatique périodique du checkpoint `checkpoints/base_policy.zip` !
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from ...controller.micro_macros import FrameMacroExecutor
from ...env.action_space import ActionSpaceMapper
from ...env.observation_encoder import ObservationEncoder
from ...memory.ryujinx_reader import GameStateSnapshot
from ...memory.simulator_backend import ControllerCommand
from ...rewards.composite_reward import CompositeRewardEngine
from ..opponent_profiler import OpponentHabitProfiler
from ..ppo_lstm_agent import SSBURecurrentPPOAgent
from ..tactical_reflex_shield import TacticalReflexShield
from .god_mode import ModeTelemetry


class LiveProTrainingModeController:
    """Entraînement intensif en temps réel à pleine puissance (1-frame) avec Auto-Save."""

    def __init__(
        self,
        agent: SSBURecurrentPPOAgent,
        encoder: ObservationEncoder,
        reflex_shield: TacticalReflexShield,
        reward_engine: CompositeRewardEngine,
        profiler: OpponentHabitProfiler,
        autosave_path: Optional[Path] = None,
        autosave_every_updates: int = 8,
    ) -> None:
        self.agent = agent
        self.encoder = encoder
        self.reflex_shield = reflex_shield
        self.reward_engine = reward_engine
        self.profiler = profiler
        self.autosave_path = autosave_path
        self.autosave_every_updates = max(1, autosave_every_updates)

        self._prev_state: Optional[GameStateSnapshot] = None
        self._prev_obs: Optional[np.ndarray] = None
        self._prev_action: Optional[np.ndarray] = None
        self._prev_cmd: Optional[ControllerCommand] = None
        self._last_saved_update: int = 0
        self.last_loss: Optional[float] = None

    def reset(self) -> None:
        self.agent.reset_recurrent_state()
        self._prev_state = None
        self._prev_obs = None
        self._prev_action = None
        self._prev_cmd = None

    def decide(
        self,
        state: GameStateSnapshot,
        macro_executor: FrameMacroExecutor,
    ) -> Tuple[ControllerCommand, np.ndarray, ModeTelemetry]:
        self.profiler.observe_frame(state)
        habit_probs = self.profiler.get_probabilities()

        # 1. Apprentissage Online PPO continu uniquement sur les frames de combat actif
        if (
            state.is_in_match
            and self._prev_state is not None
            and self._prev_state.is_in_match
            and self._prev_obs is not None
            and self._prev_action is not None
            and self._prev_cmd is not None
        ):
            r_step, _ = self.reward_engine.compute(self._prev_state, self._prev_cmd, state)
            loss = self.agent.record_online_transition(
                obs=self._prev_obs,
                action=self._prev_action,
                reward=r_step,
                update_every=360,
                online_lr=2.0e-4,
            )
            if loss is not None:
                self.last_loss = loss
                if (
                    self.autosave_path is not None
                    and self.agent.online_updates_count - self._last_saved_update >= self.autosave_every_updates
                ):
                    self.agent.save_checkpoint(self.autosave_path)
                    self._last_saved_update = self.agent.online_updates_count

        # 2. Encodage & Prédiction avec légère exploration contrôlée (tau = 0.65) pour découvrir des combos
        obs = self.encoder.encode(state, habit_probs=habit_probs)
        raw_action = self.agent.predict_action(obs, deterministic=False, temperature=0.65)

        # 3. Réflexes 1-Frame à 100% + Lecture d'habitudes adverses
        reflex_cmd = self.reflex_shield.evaluate_override(
            state=state,
            macro_executor=macro_executor,
            parry_prob=1.0,
            tech_prob=1.0,
            two_frame_prob=1.0,
            oos_enabled=True,
            recovery_guard_enabled=True,
        )
        habit_cmd = self.profiler.suggest_counter_override(state)

        active_tag = "Live PPO Explore"
        if reflex_cmd is not None:
            cmd = reflex_cmd
            active_tag = self.reflex_shield.last_triggered_reflex
        elif habit_cmd is not None:
            cmd = habit_cmd
            active_tag = "HABIT HARD-READ PUNISH"
        else:
            policy_cmd = ActionSpaceMapper.decode(raw_action, macro_executor=macro_executor)
            cmd = macro_executor.resolve_frame_command(policy_cmd)

        loss_txt = f"Loss: {self.last_loss:.3f}" if self.last_loss is not None else "Collecte rollout..."
        insight = (
            f"Entraînement Live 1-Frame actif ({loss_txt} | "
            f"Auto-Save checkpoints/base_policy.zip toutes les {self.autosave_every_updates} maj)."
        )

        self._prev_state = state
        self._prev_obs = obs
        self._prev_action = raw_action
        self._prev_cmd = cmd

        telemetry = ModeTelemetry(
            mode_name="Live Pro Training (1f + Online RL)",
            effective_delay_frames=1,
            effective_temperature=0.65,
            active_reflex=active_tag,
            coaching_insight=insight,
            dda_difficulty_pct=100.0,
            online_updates=self.agent.online_updates_count,
        )
        return cmd, raw_action, telemetry
