"""
Pilier 2 : Reward Shaping pour la Défense & les Techs :
- Perfect Parry (relâchement bouclier à la frame près)
- Gestion intelligente du Shield HP (évite les Shield Breaks et le camping passif)
- Tech au sol & Wall-Tech (survie aux Stage Spikes et gros knockbacks)
- Esquives optimales (Spot-Dodge, Roll, Air-Dodge esquivant réellement une hitbox active)
"""

from __future__ import annotations

import math
from typing import Dict

from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import (
    STATUS_AIR_DODGE,
    STATUS_PARRY,
    STATUS_ROLL,
    STATUS_SHIELD_BREAK,
    STATUS_SPOT_DODGE,
    STATUS_TECH,
    ControllerCommand,
)


class DefenseTechReward:
    """Force l'apprentissage du Perfect Parry, du Shielding discipliné, des Techs et des Dodges."""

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

        # 1. PERFECT PARRY !
        parried = sim_events.get("bot_parried", False) or (
            b0.status_kind != STATUS_PARRY and b1.status_kind == STATUS_PARRY
        )
        if parried:
            reward += weights.get("perfect_parry", 3.0)

        # 2. TECH AU SOL & WALL-TECH
        teched = sim_events.get("bot_teched", False) or (
            b0.is_in_hitstun and b1.status_kind == STATUS_TECH
        )
        if teched:
            reward += weights.get("tech_success", 2.2)

        if sim_events.get("bot_missed_tech", False):
            reward -= weights.get("tech_missed", 1.5)

        # 3. GESTION DU BOUCLIER (SHIELD)
        # Récompense le blocage effectif d'une attaque adverse quand le bouclier est en bonne santé
        blocked_attack = (
            b1.is_shielding
            and b1.shieldstun_frames_left > b0.shieldstun_frames_left
            and b1.shield_hp > 10.0
        )
        if blocked_attack:
            reward += 0.35

        # Pénalise le maintien inutile du bouclier loin de l'adversaire (draine le Shield HP)
        dist = math.hypot(o1.x - b1.x, o1.y - b1.y)
        if b1.is_shielding and dist > 38.0 and not o1.active_hitboxes:
            reward -= 0.025

        # Pénalité lourde de Shield Break
        shield_broken = sim_events.get("bot_shield_broken", False) or (
            b0.status_kind != STATUS_SHIELD_BREAK and b1.status_kind == STATUS_SHIELD_BREAK
        )
        if shield_broken:
            reward -= weights.get("shield_break_penalty", 4.0)

        # 4. ESQUIVES PERTINENTES (Spot-Dodge, Roll, Air-Dodge)
        is_dodging = b1.status_kind in (STATUS_SPOT_DODGE, STATUS_ROLL, STATUS_AIR_DODGE)
        started_dodge = b0.status_kind != b1.status_kind and is_dodging
        if is_dodging and b1.invincibility_frames > 0 and o1.active_hitboxes and dist < 20.0:
            # Une hitbox adverse active traverse l'intangibilité de notre esquive !
            reward += weights.get("dodge_evade", 1.0) * 0.35
        elif started_dodge and dist > 42.0 and not o0.active_hitboxes:
            # Pénalise les Rolls / Air-Dodges de panique dans le vide
            reward -= 0.22

        return reward
