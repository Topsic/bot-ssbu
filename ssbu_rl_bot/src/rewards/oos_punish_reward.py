"""
Pilier 4 : Reward Shaping pour les Punitions Out-of-Shield (OoS) & le Frame Advantage.
Enseigne au bot à punir systématiquement toute attaque non-safe sur son bouclier
avec l'option OoS la plus rapide (Up-B, Up-Smash, Short-Hop Nair ou Shield-Grab),
et à ne pas lancer lui-même d'attaques lourdes non-safe sur le bouclier adverse.
"""

from __future__ import annotations

import math
from typing import Dict

from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import ControllerCommand


class OutOfShieldPunishReward:
    """Optimise les punitions Out-of-Shield et la sécurité sur bouclier (Shield Safety)."""

    def __init__(self, fastest_oos_frame: int = 6) -> None:
        self.fastest_oos_frame = fastest_oos_frame
        self._oos_opportunity_window: int = 0

    def reset(self) -> None:
        self._oos_opportunity_window = 0

    def compute(
        self,
        prev_state: GameStateSnapshot,
        cmd: ControllerCommand,
        next_state: GameStateSnapshot,
        sim_events: Dict[str, bool],
        weights: Dict[str, float],
    ) -> float:
        b0, b1 = prev_state.bot, next_state.bot
        o0, o1 = prev_state.opponent, next_state.opponent
        reward = 0.0

        if self._oos_opportunity_window > 0:
            self._oos_opportunity_window -= 1

        # Détection d'une attaque adverse non-safe bloquée par notre bouclier (ou parée)
        opp_rem_lag = max(0.0, o0.faf - o0.action_frame) if o0.faf > 0 else 0.0
        dist = math.hypot(o0.x - b0.x, o0.y - b0.y)

        just_exited_shieldstun = (
            b0.shieldstun_frames_left > 0.0 and b1.shieldstun_frames_left == 0.0
        )
        if (just_exited_shieldstun or b0.is_shielding) and opp_rem_lag >= self.fastest_oos_frame and dist < 24.0:
            self._oos_opportunity_window = 14

        dmg_dealt = max(0.0, o1.percent - o0.percent) if o1.stocks == o0.stocks else 0.0
        dmg_taken = max(0.0, b1.percent - b0.percent) if b1.stocks == b0.stocks else 0.0

        # 1. Récompense d'une punition Out-of-Shield réussie !
        if sim_events.get("bot_oos_punish", False) or (
            self._oos_opportunity_window > 0 and dmg_dealt > 0.0
        ):
            reward += weights.get("oos_punish", 2.4)
            self._oos_opportunity_window = 0

        # 2. Pénalité si le bot frappe le bouclier adverse avec un coup lent et se fait punir en retour
        bot_rem_lag = max(0.0, b0.faf - b0.action_frame) if b0.faf > 0 else 0.0
        if bot_rem_lag >= 10.0 and dmg_taken > 0.0:
            reward -= weights.get("whiff_punished_penalty", 0.6)

        return reward
