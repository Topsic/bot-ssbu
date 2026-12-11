"""
Espace d'actions MultiDiscrete factorisé [9, 5, 8] pour Super Smash Bros. Ultimate.
Couvre 100 % des mécaniques compétitives (Tilts vs Dash/Smashes, Short-Hop vs Full-Hop,
Fast-Fall, Angles de Recovery Up-B, C-Stick Aerials/Smashes, Shield/Parry/Tech et Grabs).
"""

from __future__ import annotations

from typing import Sequence, Tuple

import gymnasium as gym
import numpy as np

from ..controller.micro_macros import FrameMacroExecutor, MacroType
from ..memory.simulator_backend import ControllerCommand

# Branche 0 : Stick Gauche (x, y) - 9 directions/magnitudes calibrées SSBU
LEFT_STICK_TABLE: Tuple[Tuple[float, float], ...] = (
    (0.0, 0.0),     # 0 : Neutre (indispensable pour Jab, Nair, Spot-Dodge, Perfect Parry release)
    (-0.52, 0.0),   # 1 : Marche / F-Tilt Gauche (sans déclencher un Dash)
    (0.52, 0.0),    # 2 : Marche / F-Tilt Droite
    (-1.0, 0.0),    # 3 : Dash / Drift Aérien Max Gauche
    (1.0, 0.0),     # 4 : Dash / Drift Aérien Max Droite
    (0.0, 1.0),     # 5 : Haut (Up-B, Up-Tilt, Uair)
    (0.0, -1.0),    # 6 : Bas (Fast-Fall, D-Tilt Two-Frame, Spot-Dodge, Drop plateforme)
    (-0.68, 0.75),  # 7 : Diagonale Haut-Gauche (Angle optimal Up-B Recovery)
    (0.68, 0.75),   # 8 : Diagonale Haut-Droite (Angle optimal Up-B Recovery)
)

# Branche 1 : C-Stick (x, y) - 5 directions (Smashes au sol / Aerials indépendants du drift en l'air !)
C_STICK_TABLE: Tuple[Tuple[float, float], ...] = (
    (0.0, 0.0),     # 0 : Neutre
    (-1.0, 0.0),    # 1 : C-Stick Gauche
    (1.0, 0.0),     # 2 : C-Stick Droite
    (0.0, 1.0),     # 3 : C-Stick Haut (Up-Smash OoS / Uair)
    (0.0, -1.0),    # 4 : C-Stick Bas (Down-Smash / Dair Spike)
)

# Branche 2 : Boutons d'action - 8 choix tactiques
# 0 = Aucun bouton (déplacement pur / drift / relâchement Parry)
# 1 = Bouton A (Attaque / Tilt / Aerial)
# 2 = Bouton B (Spécial / Up-B Recovery & OoS)
# 3 = Bouton Saut (Full-Hop / Double Saut aérien)
# 4 = Short-Hop Aerial (Jump + A simultanés)
# 5 = Bouclier (Shield / Tech / Wall-Tech / Roll / Spot-Dodge / Air-Dodge)
# 6 = Grab (Chope anti-bouclier / Shield-Grab OoS)
# 7 = Short-Hop Pur (micro-macro 2f Jump + relâchement f3 pour Tomahawk Grab / Bait)


class ActionSpaceMapper:
    """Traduit les actions `MultiDiscrete([9, 5, 8])` du réseau PPO en `ControllerCommand`."""

    ACTION_DIMENSIONS = [9, 5, 8]

    @classmethod
    def create_gym_space(cls) -> gym.spaces.MultiDiscrete:
        return gym.spaces.MultiDiscrete(cls.ACTION_DIMENSIONS)

    @staticmethod
    def decode(
        action: Sequence[int] | np.ndarray,
        macro_executor: FrameMacroExecutor | None = None,
    ) -> ControllerCommand:
        stick_idx = int(action[0]) % len(LEFT_STICK_TABLE)
        cstick_idx = int(action[1]) % len(C_STICK_TABLE)
        btn_idx = int(action[2]) % 8

        sx, sy = LEFT_STICK_TABLE[stick_idx]
        cx, cy = C_STICK_TABLE[cstick_idx]

        if btn_idx == 7 and macro_executor is not None and not macro_executor.is_busy:
            macro_executor.trigger(MacroType.SHORT_HOP, target_dir_x=sx if sx != 0 else 1.0)
            return macro_executor.resolve_frame_command(ControllerCommand(stick_x=sx, stick_y=sy))

        return ControllerCommand(
            stick_x=sx,
            stick_y=sy,
            c_stick_x=cx,
            c_stick_y=cy,
            btn_a=(btn_idx in (1, 4)),
            btn_b=(btn_idx == 2),
            btn_jump=(btn_idx in (3, 4)),
            btn_shield=(btn_idx == 5),
            btn_grab=(btn_idx == 6),
        )
