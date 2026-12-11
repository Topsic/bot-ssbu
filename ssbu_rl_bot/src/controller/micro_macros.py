"""
Exécuteur de Micro-Macros Frame-Perfect (60 Hz) pour Super Smash Bros. Ultimate.

Certaines mécaniques SSBU exigent des contraintes d'inputs strictes sur 1 à 3 frames consécutives :
- Short-Hop pur : relâcher impérativement Saut à la frame 3 (fin du jumpsquat de 3 frames).
- Perfect Parry : relâcher Bouclier avec le stick gauche EXACTEMENT au neutre (0.0, 0.0),
  faute de quoi le moteur SSBU déclenche une Roll ou un Spot-Dodge au lieu d'un Parry !
- Tech / Wall-Tech : impulsion propre de 2 frames sur Shield sans spammer pendant le lockout de 40f.
- B-Reverse / Recovery Up-B orienté vers le Ledge : stick orienté vers (dir_ledge, +1.0) + B.
"""

from __future__ import annotations

from collections import deque
from enum import Enum
from typing import Deque

from ..memory.simulator_backend import ControllerCommand


class MacroType(str, Enum):
    SHORT_HOP = "short_hop"
    SHORT_HOP_FASTFALL_NAIR = "short_hop_fastfall_nair"
    PERFECT_PARRY_RELEASE = "perfect_parry_release"
    TECH_PULSE = "tech_pulse"
    UP_B_TOWARD_LEDGE = "up_b_toward_ledge"
    OOS_UP_B = "oos_up_b"
    OOS_UP_SMASH = "oos_up_smash"
    OOS_SHIELD_GRAB = "oos_shield_grab"


class FrameMacroExecutor:
    """File d'exécution déterministe frame-par-frame de séquences d'inputs SSBU."""

    def __init__(self) -> None:
        self._queue: Deque[ControllerCommand] = deque()
        self.active_macro_name: str = ""

    @property
    def is_busy(self) -> bool:
        return len(self._queue) > 0

    def clear(self) -> None:
        self._queue.clear()
        self.active_macro_name = ""

    def trigger(self, macro: MacroType, target_dir_x: float = 1.0) -> None:
        """Empile une micro-séquence frame-perfect (remplace toute macro en cours)."""
        self._queue.clear()
        self.active_macro_name = macro.value
        dx = 1.0 if target_dir_x >= 0.0 else -1.0

        if macro == MacroType.SHORT_HOP:
            # 2 frames d'appui puis relâchement obligatoire à la frame 3 (Jumpsquat = 3f dans SSBU)
            self._queue.append(ControllerCommand(stick_x=dx * 0.6, btn_jump=True))
            self._queue.append(ControllerCommand(stick_x=dx * 0.6, btn_jump=True))
            self._queue.append(ControllerCommand(stick_x=dx * 0.6, btn_jump=False))

        elif macro == MacroType.SHORT_HOP_FASTFALL_NAIR:
            # Macro officielle SSBU Short-Hop Aerial (Jump + A simultanés au neutre)
            self._queue.append(ControllerCommand(btn_jump=True, btn_a=True))
            self._queue.append(ControllerCommand(stick_x=dx * 0.5))
            self._queue.append(ControllerCommand(stick_x=dx * 0.5))

        elif macro == MacroType.PERFECT_PARRY_RELEASE:
            # CRITIQUE : Stick strictement à (0, 0) + btn_shield=False pour éviter Roll/Spot-Dodge !
            self._queue.append(ControllerCommand(stick_x=0.0, stick_y=0.0, btn_shield=False))

        elif macro == MacroType.TECH_PULSE:
            # Impulsion franche de 2 frames de bouclier pour valider le Tech sans re-lockout
            self._queue.append(ControllerCommand(btn_shield=True))
            self._queue.append(ControllerCommand(btn_shield=True))
            self._queue.append(ControllerCommand(btn_shield=False))

        elif macro == MacroType.UP_B_TOWARD_LEDGE:
            # Angle diagonal fort vers le rebord + maintien du drift horizontal vers la snap-box
            self._queue.append(ControllerCommand(stick_x=dx * 0.85, stick_y=0.88, btn_b=True))
            self._queue.append(ControllerCommand(stick_x=dx * 1.0, stick_y=0.60, btn_b=False))
            self._queue.append(ControllerCommand(stick_x=dx * 1.0, stick_y=0.20, btn_b=False))

        elif macro == MacroType.OOS_UP_B:
            # Up-B Out-of-Shield sans relâcher prématurément le bouclier
            self._queue.append(
                ControllerCommand(stick_x=dx * 0.25, stick_y=1.0, btn_b=True, btn_shield=True)
            )

        elif macro == MacroType.OOS_UP_SMASH:
            # Up-Smash Out-of-Shield direct via C-Stick Haut
            self._queue.append(
                ControllerCommand(c_stick_y=1.0, btn_shield=False)
            )

        elif macro == MacroType.OOS_SHIELD_GRAB:
            # Shield-Grab : maintenir Shield + appuyer A (ou Grab)
            self._queue.append(
                ControllerCommand(stick_x=dx * 0.2, btn_shield=True, btn_grab=True, btn_a=True)
            )

    def resolve_frame_command(self, policy_cmd: ControllerCommand) -> ControllerCommand:
        """Retourne la prochaine frame de la macro active, ou la commande directe du réseau PPO."""
        if self._queue:
            cmd = self._queue.popleft()
            if not self._queue:
                self.active_macro_name = ""
            return cmd
        return policy_cmd
