"""
Encodeur d'observations déterministe 48D pour RecurrentPPO (MlpLstmPolicy).
Normalise toutes les grandeurs physiques, frame-data, menaces de hitboxes, armure,
enveloppe cinématique de recovery M_y(s_t) et profil d'habitudes adverses.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np

from ..memory.ryujinx_reader import FighterSnapshot, GameStateSnapshot

OBSERVATION_DIM = 48


class ObservationEncoder:
    """Convertit un `GameStateSnapshot` en vecteur `np.ndarray(48, dtype=np.float32)` sans NaN."""

    def __init__(
        self,
        gravity: float = 0.092,
        double_jump_height: float = 34.0,
        up_b_vertical_gain: float = 48.0,
        ledge_snap_tol: float = 9.0,
    ) -> None:
        self.gravity = max(1e-4, gravity)
        self.double_jump_height = double_jump_height
        self.up_b_vertical_gain = up_b_vertical_gain
        self.ledge_snap_tol = ledge_snap_tol

    def compute_kinematic_margin_y(
        self, bot: FighterSnapshot, ledge_y: float
    ) -> float:
        """
        Calcule la marge cinématique verticale exacte M_y(s_t) :
        Y_max(s_t) - (y_L - epsilon_snap).
        Si M_y(s_t) < 0 alors que le bot est off-stage, il a franchi le point de non-retour !
        """
        ballistic_gain = (max(0.0, bot.vy) ** 2) / (2.0 * self.gravity)
        jump_gain = (1.0 if bot.jumps_left > 0 else 0.0) * self.double_jump_height
        up_b_gain = (1.0 if (bot.up_b_available and not bot.is_helpless) else 0.0) * self.up_b_vertical_gain
        y_max = bot.y + ballistic_gain + jump_gain + up_b_gain
        return y_max - (ledge_y - self.ledge_snap_tol)

    def encode(
        self,
        state: GameStateSnapshot,
        habit_probs: Optional[Sequence[float]] = None,
    ) -> np.ndarray:
        b = state.bot
        o = state.opponent
        st = state.stage

        # Ledge le plus proche du bot
        dl_left = math.hypot(b.x - st.ledge_left[0], b.y - st.ledge_left[1])
        dl_right = math.hypot(b.x - st.ledge_right[0], b.y - st.ledge_right[1])
        nearest_lx, nearest_ly = (
            st.ledge_left if dl_left <= dl_right else st.ledge_right
        )
        ledge_dx = nearest_lx - b.x
        ledge_dy = nearest_ly - b.y

        # Distances aux Blast Zones
        dist_bottom_bz = b.y - st.blastzone_bottom
        dist_side_bz = min(b.x - st.blastzone_left, st.blastzone_right - b.x)
        margin_my = self.compute_kinematic_margin_y(b, nearest_ly)

        # Frame lag résiduel
        bot_rem_lag = max(0.0, b.faf - b.action_frame) if b.faf > 0 else 0.0
        opp_rem_lag = max(0.0, o.faf - o.action_frame) if o.faf > 0 else 0.0

        # Analyse géométrique des Hitboxes actives de l'adversaire vs Hurtbox du bot
        opp_has_hb = 1.0 if len(o.active_hitboxes) > 0 else 0.0
        min_hb_dist = 60.0
        max_hb_dmg = 0.0
        hurt_cx = 0.5 * (b.hurtbox[0] + b.hurtbox[2])
        hurt_cy = 0.5 * (b.hurtbox[1] + b.hurtbox[3])

        for hb in o.active_hitboxes:
            d = math.hypot(hb.p1[0] - hurt_cx, hb.p1[1] - hurt_cy) - hb.radius
            if d < min_hb_dist:
                min_hb_dist = d
            if hb.damage > max_hb_dmg:
                max_hb_dmg = hb.damage

        # Plateforme la plus proche au-dessus/autour du bot
        nearest_plat_dy = 60.0
        for px_min, px_max, py, _ in st.platforms:
            if (px_min - 15.0) <= b.x <= (px_max + 15.0):
                if abs(py - b.y) < abs(nearest_plat_dy):
                    nearest_plat_dy = py - b.y

        # Probabilités d'habitudes adverses (Mode 3 Online Habit Profiler, neutre = 0.25)
        if habit_probs is not None and len(habit_probs) == 4:
            h0, h1, h2, h3 = (
                float(habit_probs[0]),
                float(habit_probs[1]),
                float(habit_probs[2]),
                float(habit_probs[3]),
            )
        else:
            h0 = h1 = h2 = h3 = 0.25

        obs = np.array(
            [
                # --- 1. Cinématique & État du Bot (14) ---
                b.x / 240.0,
                b.y / 180.0,
                b.vx / 4.0,
                b.vy / 4.0,
                b.facing,
                b.percent / 150.0,
                b.shield_hp / 50.0,
                b.stocks / 3.0,
                float(b.is_grounded),
                float(b.is_on_ledge),
                float(b.is_in_hitstun),
                float(b.is_helpless),
                float(b.is_shielding),
                float(b.can_tech_now),
                # --- 2. Ressources de Recovery & Timers du Bot (10) ---
                b.jumps_left / 2.0,
                float(b.up_b_available),
                float(b.airdodge_available),
                ledge_dx / 160.0,
                ledge_dy / 140.0,
                dist_bottom_bz / 140.0,
                dist_side_bz / 160.0,
                margin_my / 80.0,
                bot_rem_lag / 40.0,
                min(1.0, b.invincibility_frames / 30.0),
                # --- 3. Cinématique & Vulnérabilité de l'Adversaire (14) ---
                (o.x - b.x) / 120.0,
                (o.y - b.y) / 120.0,
                o.vx / 4.0,
                o.vy / 4.0,
                o.facing,
                o.percent / 150.0,
                o.shield_hp / 50.0,
                o.stocks / 3.0,
                float(o.is_grounded),
                float(o.is_on_ledge),
                float(o.is_shielding),
                float(o.is_in_hitstun),
                float(o.is_in_two_frame_window),
                opp_rem_lag / 40.0,
                # --- 4. Menaces Hitboxes, Armure & Géométrie (6) ---
                opp_has_hb,
                min_hb_dist / 40.0,
                max_hb_dmg / 25.0,
                float(o.armor_type > 0),
                o.armor_threshold / 25.0,
                nearest_plat_dy / 60.0,
                # --- 5. Profil d'Habitudes Adverses en Temps Réel (4) ---
                h0,
                h1,
                h2,
                h3,
            ],
            dtype=np.float32,
        )

        # Sécurité ML stricte contre toute valeur NaN/Inf issue d'une lecture RAM transitoire
        np.nan_to_num(obs, copy=False, nan=0.0, posinf=5.0, neginf=-5.0)
        np.clip(obs, -5.0, 5.0, out=obs)
        return obs
