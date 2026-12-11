"""
Orchestrateur central des 3 Modes de Comportement IA.
Permet de basculer à chaud (0 ms d'interruption) depuis l'interface graphique PyQt6
entre God Mode, Human-Like Mode et Adaptive Coaching Mode.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

from ..controller.micro_macros import FrameMacroExecutor
from ..env.observation_encoder import ObservationEncoder
from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import ControllerCommand
from ..rewards.composite_reward import CompositeRewardEngine
from .modes.coaching_mode import AdaptiveCoachingModeController
from .modes.god_mode import GodModeController, ModeTelemetry
from .modes.human_mode import HumanLikeModeController
from .modes.live_training_mode import LiveProTrainingModeController
from .opponent_profiler import OpponentHabitProfiler
from .ppo_lstm_agent import SSBURecurrentPPOAgent
from .tactical_reflex_shield import TacticalReflexShield


class BotBehaviorMode(str, Enum):
    GOD_MODE = "god_mode"
    HUMAN_LIKE = "human_like"
    ADAPTIVE_COACHING = "adaptive_coaching"
    LIVE_PRO_TRAINING = "live_pro_training"


class BehaviorOrchestrator:
    """Route chaque frame à 60 FPS vers le mode comportemental actif."""

    def __init__(
        self,
        agent: SSBURecurrentPPOAgent,
        encoder: ObservationEncoder,
        reward_engine: CompositeRewardEngine,
        initial_mode: BotBehaviorMode = BotBehaviorMode.GOD_MODE,
        autosave_path: Optional[Path] = None,
    ) -> None:
        self.agent = agent
        self.encoder = encoder
        self.reward_engine = reward_engine
        self.reflex_shield = TacticalReflexShield(encoder=encoder)
        self.profiler = OpponentHabitProfiler()
        self.macro_executor = FrameMacroExecutor()

        self.god_ctrl = GodModeController(agent, encoder, self.reflex_shield)
        self.human_ctrl = HumanLikeModeController(agent, encoder, self.reflex_shield)
        self.coaching_ctrl = AdaptiveCoachingModeController(
            agent, encoder, self.reflex_shield, reward_engine, profiler=self.profiler
        )
        self.live_train_ctrl = LiveProTrainingModeController(
            agent,
            encoder,
            self.reflex_shield,
            reward_engine,
            profiler=self.profiler,
            autosave_path=autosave_path,
        )

        self.active_mode: BotBehaviorMode = initial_mode

    def set_mode(self, mode: BotBehaviorMode) -> None:
        if mode != self.active_mode:
            self.active_mode = mode
            self.macro_executor.clear()

    def reset_match(self) -> None:
        self.macro_executor.clear()
        self.god_ctrl.reset()
        self.human_ctrl.reset()
        self.coaching_ctrl.reset()
        self.live_train_ctrl.reset()

    def step_frame(
        self, state: GameStateSnapshot
    ) -> Tuple[ControllerCommand, np.ndarray, ModeTelemetry]:
        if self.active_mode == BotBehaviorMode.GOD_MODE:
            return self.god_ctrl.decide(state, self.macro_executor)
        if self.active_mode == BotBehaviorMode.HUMAN_LIKE:
            return self.human_ctrl.decide(state, self.macro_executor)
        if self.active_mode == BotBehaviorMode.LIVE_PRO_TRAINING:
            return self.live_train_ctrl.decide(state, self.macro_executor)
        return self.coaching_ctrl.decide(state, self.macro_executor)
