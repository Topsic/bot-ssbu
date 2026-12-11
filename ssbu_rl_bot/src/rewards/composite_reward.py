"""
Moteur Composite de Reward Shaping regroupant les 4 piliers compétitifs SSBU :
1. Recovery, Ledge Sweetspot & Two-Frame (PBRS + Cinématique)
2. Défense, Perfect Parry, Shield & Techs Sol/Mur
3. Offense, Micro-Spacing, Grabs & Combos Aériens Fast-Fall
4. Punitions Out-of-Shield (OoS) & Frame Advantage
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Optional, Tuple

from ..env.observation_encoder import ObservationEncoder
from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import ControllerCommand
from .defense_tech_reward import DefenseTechReward
from .offense_spacing_reward import OffenseSpacingReward
from .oos_punish_reward import OutOfShieldPunishReward
from .recovery_reward import RecoveryLedgeReward


@dataclass
class RewardWeights:
    recovery_pbrs: float = 2.5
    blastzone_barrier: float = 0.15
    point_of_no_return: float = 3.5
    wasted_jump: float = 0.6
    sweetspot_ledge: float = 1.8
    safe_stage_return: float = 1.5
    two_frame_snipe: float = 3.5
    perfect_parry: float = 3.0
    tech_success: float = 2.2
    tech_missed: float = 1.5
    dodge_evade: float = 1.0
    shield_break_penalty: float = 4.0
    damage_dealt_scale: float = 0.06
    damage_taken_scale: float = 0.055
    optimal_spacing_hit: float = 0.45
    grab_on_shield: float = 1.8
    aerial_fastfall_followup: float = 0.8
    oos_punish: float = 2.4
    whiff_punished_penalty: float = 0.6
    ko_scored: float = 6.0
    stock_lost: float = 5.5
    self_destruct_extra: float = 5.5

    def to_dict(self) -> Dict[str, float]:
        return asdict(self)


class CompositeRewardEngine:
    """Calcule la récompense totale et ventile les sous-scores pour la GUI PyQt6 & TensorBoard."""

    def __init__(
        self,
        encoder: ObservationEncoder,
        weights: Optional[RewardWeights] = None,
        gamma: float = 0.993,
        fastest_oos_frame: int = 6,
    ) -> None:
        self.weights = weights if weights is not None else RewardWeights()
        self.recovery = RecoveryLedgeReward(encoder=encoder, gamma=gamma)
        self.defense = DefenseTechReward()
        self.offense = OffenseSpacingReward()
        self.oos = OutOfShieldPunishReward(fastest_oos_frame=fastest_oos_frame)

    def reset(self) -> None:
        self.recovery.reset()
        self.offense.reset()
        self.oos.reset()

    def compute(
        self,
        prev_state: GameStateSnapshot,
        cmd: ControllerCommand,
        next_state: GameStateSnapshot,
        sim_events: Optional[Dict[str, bool]] = None,
    ) -> Tuple[float, Dict[str, float]]:
        events = sim_events if sim_events is not None else {}
        w = self.weights.to_dict()

        r_rec, preventable_sd = self.recovery.compute(prev_state, cmd, next_state, events, w)
        r_def = self.defense.compute(prev_state, cmd, next_state, events, w)
        r_off = self.offense.compute(prev_state, cmd, next_state, events, w)
        r_oos = self.oos.compute(prev_state, cmd, next_state, events, w)

        # Événements de Stocks (KO infligé vs Vie perdue vs Suicide évitable)
        r_stocks = 0.0
        if next_state.opponent.stocks < prev_state.opponent.stocks:
            r_stocks += w["ko_scored"]
        if next_state.bot.stocks < prev_state.bot.stocks:
            r_stocks -= w["stock_lost"]
            if preventable_sd:
                r_stocks -= w["self_destruct_extra"]

        total = float(r_rec + r_def + r_off + r_oos + r_stocks)
        breakdown = {
            "total": total,
            "recovery": float(r_rec),
            "defense_tech": float(r_def),
            "offense_spacing": float(r_off),
            "oos_punish": float(r_oos),
            "stocks_ko": float(r_stocks),
            "preventable_sd": 1.0 if preventable_sd else 0.0,
        }
        return total, breakdown
