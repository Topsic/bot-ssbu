"""
Pilier 1 : Reward Shaping Mathématique pour la Recovery, le Ledge et le Two-Frame.
Implémente exactement la formulation PBRS (Ng et al., 1999) + Barrière Blast Zone +
Enveloppe Cinématique M_y(s_t) (Point-of-No-Return) + Sweetspot Ledge + Two-Frame Snipe.
"""

from __future__ import annotations

import math
from typing import Dict, Tuple

from ..env.observation_encoder import ObservationEncoder
from ..memory.ryujinx_reader import FighterSnapshot, GameStateSnapshot, StageSnapshot
from ..memory.simulator_backend import STATUS_CLIFF_CATCH, ControllerCommand


class RecoveryLedgeReward:
    """Corrige définitivement le défaut du bot qui ne remonte pas ou se suicide off-stage."""

    def __init__(
        self,
        encoder: ObservationEncoder,
        gamma: float = 0.993,
        alpha_x: float = 1.0,
        alpha_y: float = 1.8,
        beta_bz: float = 5.0,
    ) -> None:
        self.encoder = encoder
        self.gamma = gamma
        self.alpha_x = alpha_x
        self.alpha_y = alpha_y
        self.beta_bz = beta_bz
        self._was_offstage_excursion: bool = False
        self._excursion_started_recoverable: bool = True

    def reset(self) -> None:
        self._was_offstage_excursion = False
        self._excursion_started_recoverable = True

    @staticmethod
    def is_offstage(f: FighterSnapshot, st: StageSnapshot) -> bool:
        if f.is_grounded or f.is_on_ledge:
            return False
        ledge_min_x = min(st.ledge_left[0], st.ledge_right[0])
        ledge_max_x = max(st.ledge_left[0], st.ledge_right[0])
        ledge_y = 0.5 * (st.ledge_left[1] + st.ledge_right[1])
        return f.x < ledge_min_x or f.x > ledge_max_x or f.y < (ledge_y - 1.0)

    @staticmethod
    def nearest_ledge(f: FighterSnapshot, st: StageSnapshot) -> Tuple[float, float]:
        d_left = math.hypot(f.x - st.ledge_left[0], f.y - st.ledge_left[1])
        d_right = math.hypot(f.x - st.ledge_right[0], f.y - st.ledge_right[1])
        return st.ledge_left if d_left <= d_right else st.ledge_right

    def potential_phi(self, f: FighterSnapshot, st: StageSnapshot) -> float:
        """Potentiel borné Phi(s) in [-1, 0] (0 sur le stage ou accroché au rebord)."""
        if not self.is_offstage(f, st):
            return 0.0

        lx, ly = self.nearest_ledge(f, st)
        side_bz = st.blastzone_left if lx < 0 else st.blastzone_right
        w_off = max(20.0, abs(side_bz - lx))
        h_off = max(20.0, abs(ly - st.blastzone_bottom))

        horiz_term = self.alpha_x * (abs(f.x - lx) / w_off)
        vert_deficit = self.alpha_y * (max(0.0, ly - f.y) / h_off)
        return -math.tanh(horiz_term + vert_deficit)

    def compute(
        self,
        prev_state: GameStateSnapshot,
        cmd: ControllerCommand,
        next_state: GameStateSnapshot,
        sim_events: Dict[str, bool],
        weights: Dict[str, float],
    ) -> Tuple[float, bool]:
        """
        Retourne (reward_recovery, was_preventable_sd).
        `was_preventable_sd` indique au moteur composite si une perte de vie est un suicide évitable.
        """
        b0, b1 = prev_state.bot, next_state.bot
        o0, o1 = prev_state.opponent, next_state.opponent
        st = next_state.stage

        off0 = self.is_offstage(b0, st)
        off1 = self.is_offstage(b1, st)
        lx0, ly0 = self.nearest_ledge(b0, st)
        lx1, ly1 = self.nearest_ledge(b1, st)

        m_y0 = self.encoder.compute_kinematic_margin_y(b0, ly0)
        m_y1 = self.encoder.compute_kinematic_margin_y(b1, ly1)

        # Suivi d'une excursion off-stage (pour valider un retour sain ou identifier un SD)
        if not off0 and off1:
            self._was_offstage_excursion = True
            self._excursion_started_recoverable = m_y1 >= -5.0

        reward = 0.0
        stock_lost = b1.stocks < b0.stocks

        # 1. Terme PBRS (Ng et al.) - seulement hors perte de stock (respawn réinitialise la position)
        if not stock_lost:
            phi0 = self.potential_phi(b0, st)
            phi1 = self.potential_phi(b1, st)
            reward += weights.get("recovery_pbrs", 2.5) * (self.gamma * phi1 - phi0)

        # 2. Barrière exponentielle des Blast Zones (uniquement si contrôlable : hitstun == 0)
        is_controllable = not b1.is_in_hitstun
        if off1 and is_controllable and not stock_lost:
            side_bz = st.blastzone_left if b1.x < 0 else st.blastzone_right
            w_off = max(20.0, abs(side_bz - lx1))
            h_off = max(20.0, abs(ly1 - st.blastzone_bottom))
            d_bz = max(
                0.0,
                min((b1.y - st.blastzone_bottom) / h_off, (abs(side_bz) - abs(b1.x)) / w_off),
            )
            reward -= weights.get("blastzone_barrier", 0.15) * math.exp(-self.beta_bz * d_bz)

            # Alignement du vecteur vitesse vers le rebord le plus proche
            to_lx, to_ly = lx1 - b1.x, ly1 - b1.y
            norm_v = math.hypot(b1.vx, b1.vy)
            norm_l = math.hypot(to_lx, to_ly)
            if norm_v > 0.1 and norm_l > 2.0:
                cos_align = (b1.vx * to_lx + b1.vy * to_ly) / (norm_v * norm_l + 1e-6)
                reward += 0.04 * cos_align

        # 3. Enveloppe Cinématique : Pénalité immédiate au Point de Non-Retour (M_y >= 0 -> M_y < 0)
        if off0 and off1 and not b0.is_in_hitstun and not stock_lost:
            if m_y0 >= 0.0 and m_y1 < 0.0:
                reward -= weights.get("point_of_no_return", 3.5)

            # Pénalité de gaspillage du double saut très haut au-dessus du rebord sans menace adverse
            opp_dist = math.hypot(o0.x - b0.x, o0.y - b0.y)
            if (
                b1.jumps_left < b0.jumps_left
                and b0.y > (ly0 + 26.0)
                and b0.vy > 0.2
                and opp_dist > 32.0
            ):
                reward -= weights.get("wasted_jump", 0.6)

        # 4. Bonus de Sweetspot Ledge (accroche par en dessous y <= y_L -> anti Two-Frame !)
        if not b0.is_on_ledge and b1.is_on_ledge:
            sweetspot_mult = 1.0 if b0.y <= (ly0 + 1.5) else 0.55
            reward += weights.get("sweetspot_ledge", 1.8) * sweetspot_mult

        # 5. Bonus de retour sain et sauf sur le terrain après une phase off-stage
        if self._was_offstage_excursion and b1.is_grounded and not b1.is_in_hitstun and not stock_lost:
            reward += weights.get("safe_stage_return", 1.5)
            self._was_offstage_excursion = False

        # 6. Contrepartie Offensive : Punition Two-Frame de l'adversaire au rebord !
        two_framed_opp = sim_events.get("bot_two_framed_opp", False) or (
            o0.is_in_two_frame_window and (o1.percent > o0.percent or o1.is_in_hitstun)
        )
        if two_framed_opp:
            reward += weights.get("two_frame_snipe", 3.5)

        preventable_sd = (
            stock_lost
            and self._was_offstage_excursion
            and self._excursion_started_recoverable
            and not b0.is_in_hitstun
        )
        if stock_lost:
            self._was_offstage_excursion = False

        return reward, preventable_sd
