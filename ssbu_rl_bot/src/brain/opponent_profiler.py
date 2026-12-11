"""
Profiler Bayésien d'Habitudes Adverses en Temps Réel (Mode 3 : Adaptive Coaching).
Analyse à 60 FPS les réflexes défensifs du joueur humain (Roll-In sous pression,
Spot-Dodge, Camping Bouclier, Saut de panique hors du coin / Ledge) avec oubli exponentiel,
fournit le vecteur 4D au LSTM et génère des conseils de coaching en français.
"""

from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import (
    STATUS_GUARD,
    STATUS_ROLL,
    STATUS_SPOT_DODGE,
    STATUS_TECH,
    ControllerCommand,
)


class OpponentHabitProfiler:
    """Détecteur en ligne des habitudes défensives et de remontée de rebord de l'adversaire."""

    HABIT_NAMES = (
        "Roll vers le centre (Roll-In)",
        "Spot-Dodge / Neutral Getup sur place",
        "Bouclier passif (Shield Camp)",
        "Saut défensif (Jump Out / Ledge Jump)",
    )

    def __init__(
        self,
        decay: float = 0.94,
        confidence_threshold: float = 0.52,
    ) -> None:
        self.decay = decay
        self.confidence_threshold = confidence_threshold
        # Pseudo-comptes de Dirichlet initiaux uniformes (prior = 0.25 chacun)
        self._counts = np.array([1.5, 1.5, 1.5, 1.5], dtype=np.float64)
        self._prev_opp_status: int = -1
        self._prev_opp_on_ledge: bool = False
        self._shield_hold_frames: int = 0
        self.total_observations: int = 0

    def reset(self) -> None:
        self._counts = np.array([1.5, 1.5, 1.5, 1.5], dtype=np.float64)
        self._prev_opp_status = -1
        self._prev_opp_on_ledge = False
        self._shield_hold_frames = 0
        self.total_observations = 0

    def get_probabilities(self) -> Tuple[float, float, float, float]:
        probs = self._counts / np.sum(self._counts)
        return (float(probs[0]), float(probs[1]), float(probs[2]), float(probs[3]))

    def dominant_habit(self) -> Tuple[Optional[int], float, str]:
        """Retourne (index_habitude, probabilité, message_coaching) si une habitude dépasse le seuil."""
        probs = self.get_probabilities()
        best_idx = int(np.argmax(probs))
        best_p = probs[best_idx]

        if self.total_observations < 3 or best_p < self.confidence_threshold:
            return (
                None,
                best_p,
                "Analyse en cours : jeu adverse équilibré, aucune habitude flagrante.",
            )

        advice_map = {
            0: f"Habitude détectée : {self.HABIT_NAMES[0]} ({best_p*100:.0f}%) -> Le bot pré-couvre ta destination de roulade !",
            1: f"Habitude détectée : {self.HABIT_NAMES[1]} ({best_p*100:.0f}%) -> Le bot décale ses timings (frame-trap) !",
            2: f"Habitude détectée : {self.HABIT_NAMES[2]} ({best_p*100:.0f}%) -> Le bot augmente fortement ses Grabs !",
            3: f"Habitude détectée : {self.HABIT_NAMES[3]} ({best_p*100:.0f}%) -> Le bot intercepte tes sauts avec des Anti-Airs !",
        }
        return best_idx, best_p, advice_map[best_idx]

    def observe_frame(self, state: GameStateSnapshot) -> None:
        """Met à jour la distribution Bayésienne selon les choix de l'adversaire sous pression."""
        b = state.bot
        o = state.opponent
        dist = abs(o.x - b.x)
        under_pressure = dist < 26.0 or self._prev_opp_on_ledge

        if o.is_shielding and dist < 24.0:
            self._shield_hold_frames += 1
            if self._shield_hold_frames == 22:
                self._register_choice(2)  # Shield camping prolongé !
        else:
            self._shield_hold_frames = 0

        if under_pressure and o.status_kind != self._prev_opp_status:
            if o.status_kind == STATUS_ROLL:
                self._register_choice(0)  # Roll !
            elif o.status_kind in (STATUS_SPOT_DODGE, STATUS_TECH) and (
                self._prev_opp_on_ledge or dist < 20.0
            ):
                self._register_choice(1)  # Spot-dodge / Neutral getup !
            elif not o.is_grounded and o.vy > 1.5 and (
                self._prev_opp_on_ledge or abs(o.x) > 52.0
            ):
                self._register_choice(3)  # Saut hors du coin / Ledge jump !

        self._prev_opp_status = o.status_kind
        self._prev_opp_on_ledge = o.is_on_ledge

    def suggest_counter_override(
        self, state: GameStateSnapshot
    ) -> Optional[ControllerCommand]:
        """
        Si une habitude adverse est très marquée (>= seuil), propose un contre proactif
        (ex: Grab immédiat contre un campeur de bouclier, ou couverture de la destination de Roll).
        """
        idx, prob, _ = self.dominant_habit()
        if idx is None or prob < self.confidence_threshold:
            return None

        b = state.bot
        o = state.opponent
        dx = o.x - b.x

        if not b.is_grounded or b.is_in_hitstun or b.faf > b.action_frame:
            return None

        # Contre 1 : L'adversaire abuse du Bouclier -> Tomahawk / Dash Grab immédiat !
        if idx == 2 and o.is_shielding and abs(dx) <= 13.5:
            dir_x = 1.0 if dx >= 0 else -1.0
            return ControllerCommand(stick_x=dir_x * 0.4, btn_grab=True)

        # Contre 2 : L'adversaire roule systématiquement vers le centre depuis le rebord/coin -> Hard Read Smash !
        if idx == 0 and (o.is_on_ledge or (o.status_kind == STATUS_ROLL and o.action_frame <= 10)):
            inward = -1.0 if o.x > 0 else 1.0
            predicted_x = o.x + (inward * 18.0 if o.is_on_ledge else 0.0)
            if abs(predicted_x - b.x) <= 16.5:
                aim = 1.0 if predicted_x >= b.x else -1.0
                return ControllerCommand(c_stick_x=aim)

        # Contre 3 : L'adversaire saute systématiquement du rebord/coin -> Anti-Air Up-Air / Up-Smash !
        if idx == 3 and not o.is_grounded and o.y > b.y + 8.0 and abs(dx) <= 15.0:
            return ControllerCommand(c_stick_y=1.0, btn_jump=(o.y > b.y + 20.0))

        return None

    def _register_choice(self, habit_index: int) -> None:
        self._counts = np.maximum(0.5, self._counts * self.decay)
        self._counts[habit_index] += 1.0
        self.total_observations += 1
