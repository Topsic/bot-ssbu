"""
Pilier 3 : Reward Shaping pour l'Offense, le Micro-Spacing, les Grabs & les Combos Aériens :
- Différentiel de dégâts & Knockouts
- Spacing optimal (toucher à la pointe disjointe de la hitbox hors de portée de Jab/Grab)
- Utilisation des Grabs contre les boucliers + combos post-projection (Throw -> Aerial)
- Domination aérienne (Air Fights, Fast-Falls et Meteor Spikes off-stage)
"""

from __future__ import annotations

import math
from typing import Dict

from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import (
    STATUS_ATTACK_BAIR,
    STATUS_ATTACK_DAIR,
    STATUS_ATTACK_FAIR,
    STATUS_ATTACK_NAIR,
    STATUS_ATTACK_UAIR,
    STATUS_GRAB,
    ControllerCommand,
)

AERIAL_STATUSES = {
    STATUS_ATTACK_NAIR,
    STATUS_ATTACK_FAIR,
    STATUS_ATTACK_BAIR,
    STATUS_ATTACK_DAIR,
    STATUS_ATTACK_UAIR,
}


class OffenseSpacingReward:
    """Enseigne la gestion du spacing, les grabs anti-shield et les combos aériens fast-fall."""

    def __init__(self) -> None:
        self._frames_since_grab_throw: int = 999

    def reset(self) -> None:
        self._frames_since_grab_throw = 999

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

        self._frames_since_grab_throw = min(999, self._frames_since_grab_throw + 1)

        # 1. Différentiel de dégâts infligés vs subis (hors réinitialisation à 0% sur KO)
        dmg_dealt = max(0.0, o1.percent - o0.percent) if o1.stocks == o0.stocks else 0.0
        dmg_taken = max(0.0, b1.percent - b0.percent) if b1.stocks == b0.stocks else 0.0

        reward += weights.get("damage_dealt_scale", 0.06) * dmg_dealt
        reward -= weights.get("damage_taken_scale", 0.055) * dmg_taken

        # 2. Micro-Spacing & Sweetspot : bonus si le coup touche à distance de sécurité [10.5 .. 18.0]
        dist_at_hit = math.hypot(o0.x - b0.x, o0.y - b0.y)
        if dmg_dealt > 0.0:
            if 10.5 <= dist_at_hit <= 18.5:
                reward += weights.get("optimal_spacing_hit", 0.45)

            # 3. Domination Aérienne & Combos post-Grab
            if not b0.is_grounded or b0.status_kind in AERIAL_STATUSES:
                reward += weights.get("aerial_fastfall_followup", 0.8) * 0.5
                # Bonus spécial Meteor Smash (Dair Spike off-stage !)
                if b0.status_kind == STATUS_ATTACK_DAIR and abs(o1.x) > 85.0 and o1.vy < -0.8:
                    reward += 1.6

            # Combo confirmé après un Grab/Throw dans les 38 dernières frames !
            if self._frames_since_grab_throw <= 38:
                reward += weights.get("aerial_fastfall_followup", 0.8)

        # Fast-fall maîtrisé après un coup aérien réussi pour maintenir la pression au sol
        if not b1.is_grounded and b1.vy < -2.2 and o1.is_in_hitstun and abs(o1.x - b1.x) < 24.0:
            reward += 0.03

        # 4. Grabs contre le bouclier adverse (casse le turtle/shield-camping !)
        grabbed_shield = sim_events.get("bot_grabbed_shield", False) or (
            b0.status_kind == STATUS_GRAB and o0.is_shielding and dmg_dealt > 0.0
        )
        if grabbed_shield:
            reward += weights.get("grab_on_shield", 1.8)
            self._frames_since_grab_throw = 0
        elif b0.status_kind == STATUS_GRAB and dmg_dealt > 0.0:
            reward += 0.65
            self._frames_since_grab_throw = 0

        # Légère incitation au contrôle du centre du stage (Stage Control) en Neutral
        if b1.is_grounded and o1.is_grounded and not b1.is_in_hitstun and not o1.is_in_hitstun:
            center_adv = (abs(o1.x) - abs(b1.x)) / 85.0
            reward += 0.004 * max(-1.0, min(1.0, center_adv))

        return reward
