"""
Mode 1 : "God Mode" (IA Parfaite).
- Temps de réaction frame-perfect (1 frame, aucun buffer de retard).
- Ne rate jamais un Tech, Wall-Tech, Perfect Parry, Two-Frame ou Punition OoS.
- Politique RecurrentPPO 100 % déterministe (argmax) sans bruit analogique.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import numpy as np

from ...controller.micro_macros import FrameMacroExecutor
from ...env.action_space import ActionSpaceMapper
from ...env.observation_encoder import ObservationEncoder
from ...memory.ryujinx_reader import GameStateSnapshot
from ...memory.simulator_backend import ControllerCommand
from ..ppo_lstm_agent import SSBURecurrentPPOAgent
from ..tactical_reflex_shield import TacticalReflexShield


@dataclass
class ModeTelemetry:
    mode_name: str
    effective_delay_frames: int
    effective_temperature: float
    active_reflex: str
    coaching_insight: str
    dda_difficulty_pct: float
    online_updates: int


class GodModeController:
    """Exécution frame-perfect (1 frame) sans aucune erreur ni latence artificielle."""

    def __init__(
        self,
        agent: SSBURecurrentPPOAgent,
        encoder: ObservationEncoder,
        reflex_shield: TacticalReflexShield,
    ) -> None:
        self.agent = agent
        self.encoder = encoder
        self.reflex_shield = reflex_shield

    def reset(self) -> None:
        self.agent.reset_recurrent_state()

    def decide(
        self,
        state: GameStateSnapshot,
        macro_executor: FrameMacroExecutor,
    ) -> Tuple[ControllerCommand, np.ndarray, ModeTelemetry]:
        # 1. Priorité absolue aux réflexes frame-perfect 1-frame (Parry, Tech, Two-Frame, OoS, Save)
        override_cmd = self.reflex_shield.evaluate_override(
            state=state,
            macro_executor=macro_executor,
            parry_prob=1.0,
            tech_prob=1.0,
            two_frame_prob=1.0,
            oos_enabled=True,
            recovery_guard_enabled=True,
        )

        obs = self.encoder.encode(state)
        raw_action = self.agent.predict_action(obs, deterministic=True, temperature=0.15)

        if override_cmd is not None:
            cmd = override_cmd
        else:
            policy_cmd = ActionSpaceMapper.decode(raw_action, macro_executor=macro_executor)
            cmd = macro_executor.resolve_frame_command(policy_cmd)

        telemetry = ModeTelemetry(
            mode_name="God Mode (1-Frame)",
            effective_delay_frames=1,
            effective_temperature=0.15,
            active_reflex=self.reflex_shield.last_triggered_reflex or "PPO Optimal",
            coaching_insight="Exécution maximale active : 0 erreur, 100% Parry/Tech/OoS.",
            dda_difficulty_pct=100.0,
            online_updates=self.agent.online_updates_count,
        )
        return cmd, raw_action, telemetry
