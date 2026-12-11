"""
Mode 2 : "Human-Like Mode" (Joueur Humain Réaliste).
- Input lag artificiel réaliste de 12 à 18 frames (200 ms à 300 ms) via file FIFO dynamique.
- Bruit moteur continu d'Ornstein-Uhlenbeck sur le stick gauche (micro-erreurs de spacing).
- Échantillonnage stochastique (température = 1.25) générant parfois des combos sous-optimaux.
- Taux de réussite humains sur les Techs (~72%) et les Parries anticipés (~22%).
"""

from __future__ import annotations

import random
from collections import deque
from typing import Deque, Optional, Tuple

import numpy as np

from ...controller.micro_macros import FrameMacroExecutor
from ...env.action_space import ActionSpaceMapper
from ...env.observation_encoder import ObservationEncoder
from ...memory.ryujinx_reader import GameStateSnapshot
from ...memory.simulator_backend import ControllerCommand
from ..ppo_lstm_agent import SSBURecurrentPPOAgent
from ..tactical_reflex_shield import TacticalReflexShield
from .god_mode import ModeTelemetry


class HumanLikeModeController:
    """Simule fidèlement la latence visuo-motrice (12-18f) et l'imperfection d'un bon joueur humain."""

    def __init__(
        self,
        agent: SSBURecurrentPPOAgent,
        encoder: ObservationEncoder,
        reflex_shield: TacticalReflexShield,
        delay_min: int = 12,
        delay_max: int = 18,
        temperature: float = 1.25,
        ou_sigma: float = 0.11,
        ou_theta: float = 0.18,
        seed: Optional[int] = None,
    ) -> None:
        self.agent = agent
        self.encoder = encoder
        self.reflex_shield = reflex_shield
        self.delay_min = max(1, delay_min)
        self.delay_max = max(self.delay_min, delay_max)
        self.temperature = temperature
        self.ou_sigma = ou_sigma
        self.ou_theta = ou_theta

        self._rng = random.Random(seed)
        self._state_fifo: Deque[GameStateSnapshot] = deque(maxlen=40)
        self._current_delay: int = 15
        self._frames_until_delay_jitter: int = 90
        self._ou_dx: float = 0.0
        self._ou_dy: float = 0.0

    def reset(self) -> None:
        self.agent.reset_recurrent_state()
        self._state_fifo.clear()
        self._current_delay = self._rng.randint(self.delay_min, self.delay_max)
        self._ou_dx = 0.0
        self._ou_dy = 0.0

    def decide(
        self,
        state: GameStateSnapshot,
        macro_executor: FrameMacroExecutor,
    ) -> Tuple[ControllerCommand, np.ndarray, ModeTelemetry]:
        self._state_fifo.append(state)

        # Variation naturelle de l'attention humaine entre 12 et 18 frames toutes les ~1.5 secondes
        self._frames_until_delay_jitter -= 1
        if self._frames_until_delay_jitter <= 0:
            self._current_delay = self._rng.randint(self.delay_min, self.delay_max)
            self._frames_until_delay_jitter = self._rng.randint(75, 135)

        # Extraction de l'état perçu avec `current_delay` frames de retard
        idx = max(0, len(self._state_fifo) - 1 - self._current_delay)
        perceived_state = self._state_fifo[idx]

        # Les Techs sur longue trajectoire peuvent être anticipés visuellement (~72%),
        # mais basés sur l'état perçu / anticipé avec probabilité faillible
        override_cmd = self.reflex_shield.evaluate_override(
            state=perceived_state,
            macro_executor=macro_executor,
            parry_prob=0.22,
            tech_prob=0.72,
            two_frame_prob=0.30,
            oos_enabled=False,
            recovery_guard_enabled=True,
        )

        obs = self.encoder.encode(perceived_state)
        raw_action = self.agent.predict_action(
            obs, deterministic=False, temperature=self.temperature
        )

        if override_cmd is not None:
            cmd = override_cmd
        else:
            policy_cmd = ActionSpaceMapper.decode(raw_action, macro_executor=macro_executor)
            cmd = macro_executor.resolve_frame_command(policy_cmd)

        # Application du bruit moteur d'Ornstein-Uhlenbeck (erreurs réalistes de micro-spacing !)
        self._ou_dx += -self.ou_theta * self._ou_dx + self.ou_sigma * self._rng.gauss(0.0, 1.0)
        self._ou_dy += -self.ou_theta * self._ou_dy + self.ou_sigma * self._rng.gauss(0.0, 1.0)

        # On n'ajoute pas de bruit si le stick est strictement au neutre pendant un relâchement Parry
        if abs(cmd.stick_x) > 0.05 or abs(cmd.stick_y) > 0.05:
            noisy_sx = max(-1.0, min(1.0, cmd.stick_x + self._ou_dx))
            noisy_sy = max(-1.0, min(1.0, cmd.stick_y + self._ou_dy * 0.6))
            cmd = ControllerCommand(
                stick_x=noisy_sx,
                stick_y=noisy_sy,
                c_stick_x=cmd.c_stick_x,
                c_stick_y=cmd.c_stick_y,
                btn_a=cmd.btn_a,
                btn_b=cmd.btn_b,
                btn_jump=cmd.btn_jump,
                btn_shield=cmd.btn_shield,
                btn_grab=cmd.btn_grab,
            )

        telemetry = ModeTelemetry(
            mode_name="Human-Like Mode",
            effective_delay_frames=self._current_delay,
            effective_temperature=self.temperature,
            active_reflex=self.reflex_shield.last_triggered_reflex or "Human Stochastic",
            coaching_insight=(
                f"Réaction humaine simulée : {self._current_delay} frames "
                f"({self._current_delay * 16.67:.0f} ms) + bruit de spacing."
            ),
            dda_difficulty_pct=55.0,
            online_updates=self.agent.online_updates_count,
        )
        return cmd, raw_action, telemetry
