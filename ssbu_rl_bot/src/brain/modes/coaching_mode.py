"""
Mode 3 : "Adaptive Coaching Mode" (Online Reinforcement Learning + Habit Profiler + DDA).
- Apprend "sur le tas" : met à jour les poids RecurrentPPO en temps réel toutes les 360 frames (6s).
- Analyse les habitudes du joueur humain (Roll-In, Spot-Dodge, Shield Camp, Saut du coin)
  via `OpponentHabitProfiler` et les punit dès qu'elles dépassent 52% de récurrence.
- Dynamic Difficulty Adjustment (régulateur PID) : ajuste en continu le temps de réaction
  (1 à 22 frames), la température Softmax (0.35 à 1.85) et la précision des réflexes pour rester
  TOUJOURS légèrement meilleur que le joueur (+0.20 d'avantage cible) sans l'écraser.
"""

from __future__ import annotations

from collections import deque
from typing import Deque, Optional, Tuple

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


class AdaptiveCoachingModeController:
    """Coach IA auto-adaptatif avec Online PPO et régulation dynamique de difficulté (PID DDA)."""

    def __init__(
        self,
        agent: SSBURecurrentPPOAgent,
        encoder: ObservationEncoder,
        reflex_shield: TacticalReflexShield,
        reward_engine: CompositeRewardEngine,
        profiler: Optional[OpponentHabitProfiler] = None,
        target_advantage: float = 0.20,
        enable_online_rl: bool = True,
    ) -> None:
        self.agent = agent
        self.encoder = encoder
        self.reflex_shield = reflex_shield
        self.reward_engine = reward_engine
        self.profiler = profiler if profiler is not None else OpponentHabitProfiler()
        self.target_advantage = target_advantage
        self.enable_online_rl = enable_online_rl

        self._state_fifo: Deque[GameStateSnapshot] = deque(maxlen=40)
        self._prev_state: Optional[GameStateSnapshot] = None
        self._prev_obs: Optional[np.ndarray] = None
        self._prev_action: Optional[np.ndarray] = None
        self._prev_cmd: Optional[ControllerCommand] = None

        # État interne du régulateur PID de Dynamic Difficulty Adjustment (skill in [0.10, 1.00])
        self.skill_level: float = 0.50
        self._integral_err: float = 0.0
        self._prev_err: float = 0.0
        self.last_online_loss: Optional[float] = None

    def reset(self) -> None:
        self.agent.reset_recurrent_state()
        self._state_fifo.clear()
        self._prev_state = None
        self._prev_obs = None
        self._prev_action = None
        self._prev_cmd = None
        self._integral_err = 0.0
        self._prev_err = 0.0

    def _update_dda_pid(self, state: GameStateSnapshot) -> None:
        """
        Calibre `self.skill_level` in [0.12, 1.0] pour maintenir le bot légèrement devant le joueur :
        Avantage mesuré A_t = (stocks_bot - stocks_opp)/3 + (opp_% - bot_%)/260.
        Si A_t < target_advantage (le joueur domine), skill_level monte !
        Si A_t > target_advantage (le bot écrase le joueur), skill_level baisse !
        """
        b, o = state.bot, state.opponent
        current_adv = ((b.stocks - o.stocks) / 3.0) + ((o.percent - b.percent) / 260.0)
        error = self.target_advantage - current_adv  # > 0 si le bot doit hausser son niveau

        self._integral_err = max(-1.0, min(1.0, self._integral_err + error * 0.002))
        deriv = error - self._prev_err
        self._prev_err = error

        delta = 0.008 * error + 0.002 * self._integral_err + 0.004 * deriv
        self.skill_level = float(max(0.12, min(1.0, self.skill_level + delta)))

    def decide(
        self,
        state: GameStateSnapshot,
        macro_executor: FrameMacroExecutor,
    ) -> Tuple[ControllerCommand, np.ndarray, ModeTelemetry]:
        # 1. Observation des habitudes du joueur humain à la frame courante
        self.profiler.observe_frame(state)
        habit_probs = self.profiler.get_probabilities()

        # 2. Mise à jour Online PPO sur la transition précédente (uniquement en match actif)
        if (
            self.enable_online_rl
            and state.is_in_match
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
            )
            if loss is not None:
                self.last_online_loss = loss

        # 3. Calibration continue du niveau par Dynamic Difficulty Adjustment (DDA)
        self._update_dda_pid(state)

        # Mapping du skill_level [0.12 .. 1.00] vers latence, température et réflexes
        delay_frames = int(round(22.0 * (1.0 - self.skill_level)))  # 1.0 -> 0f (1f moteur), 0.12 -> 19f
        temperature = float(1.80 - 1.45 * self.skill_level)         # 1.0 -> 0.35, 0.12 -> 1.63
        reflex_sharpness = float(0.10 + 0.88 * (self.skill_level ** 1.4))

        self._state_fifo.append(state)
        idx = max(0, len(self._state_fifo) - 1 - delay_frames)
        perceived_state = self._state_fifo[idx]

        # 4. Encodage avec injection des probabilités d'habitudes en direct !
        obs = self.encoder.encode(perceived_state, habit_probs=habit_probs)
        raw_action = self.agent.predict_action(
            obs,
            deterministic=(self.skill_level > 0.92),
            temperature=temperature,
        )

        # 5. Vérification d'un contre d'habitude (Hard Read) ou d'un réflexe calibré DDA
        habit_counter_cmd = self.profiler.suggest_counter_override(perceived_state)
        reflex_cmd = self.reflex_shield.evaluate_override(
            state=perceived_state,
            macro_executor=macro_executor,
            parry_prob=reflex_sharpness * 0.85,
            tech_prob=min(1.0, 0.45 + 0.55 * self.skill_level),
            two_frame_prob=reflex_sharpness * 0.80,
            oos_enabled=(self.skill_level >= 0.45),
            recovery_guard_enabled=True,
        )

        active_tag = "Online PPO + DDA"
        if reflex_cmd is not None:
            cmd = reflex_cmd
            active_tag = self.reflex_shield.last_triggered_reflex
        elif habit_counter_cmd is not None:
            cmd = habit_counter_cmd
            active_tag = "HABIT HARD-READ PUNISH"
        else:
            policy_cmd = ActionSpaceMapper.decode(raw_action, macro_executor=macro_executor)
            cmd = macro_executor.resolve_frame_command(policy_cmd)

        _, _, insight = self.profiler.dominant_habit()

        self._prev_state = state
        self._prev_obs = obs
        self._prev_action = raw_action
        self._prev_cmd = cmd

        telemetry = ModeTelemetry(
            mode_name="Adaptive Coaching (Online RL)",
            effective_delay_frames=max(1, delay_frames),
            effective_temperature=temperature,
            active_reflex=active_tag,
            coaching_insight=insight,
            dda_difficulty_pct=round(self.skill_level * 100.0, 1),
            online_updates=self.agent.online_updates_count,
        )
        return cmd, raw_action, telemetry
