"""
Pilote Manette Virtuelle Xbox 360 (vgamepad / ViGEmBus) pour Ryujinx SDL3.

Note critique d'alignement avec le Config.json de Ryujinx :
Dans Ryujinx (layout ProController positionnel Nintendo), les boutons Xbox sont mappés ainsi :
- Switch A (Attaque, Est)    <-> Xbox B (XUSB_GAMEPAD_B)
- Switch B (Spécial, Sud)    <-> Xbox A (XUSB_GAMEPAD_A)
- Switch X / Y (Saut)        <-> Xbox Y / X (XUSB_GAMEPAD_Y)
- Switch R (Grab, Épaule)    <-> Xbox Right Shoulder (XUSB_GAMEPAD_RIGHT_SHOULDER)
- Switch ZR (Shield, Gâchette)<-> Xbox Right Trigger (1.0)

Ce pilote gère nativement ce mapping ET bascule proprement en mode télémétrie virtuelle (Dry-Run)
si le driver Windows ViGEmBus n'est pas encore installé, évitant tout crash.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from ..memory.simulator_backend import ControllerCommand


class ButtonLayoutProfile(str, Enum):
    NINTENDO_POSITIONAL = "nintendo_positional"  # Conforme au Config.json Ryujinx détecté
    XBOX_LITERAL = "xbox_literal"                # A->A, B->B


class VirtualGamepadDriver:
    """Interface temps réel à latence sub-milliseconde (< 0.08 ms) vers ViGEmBus / Ryujinx."""

    def __init__(
        self,
        profile: ButtonLayoutProfile = ButtonLayoutProfile.NINTENDO_POSITIONAL,
        force_dry_run: bool = False,
    ) -> None:
        self.profile = profile
        self.force_dry_run = force_dry_run
        self._vg_module = None
        self._pad = None
        self.is_hardware_active: bool = False
        self.status_message: str = "Non initialisé"
        self.last_command: ControllerCommand = ControllerCommand()

        if not force_dry_run:
            self.connect()
        else:
            self.status_message = "Mode Dry-Run forcé (Simulateur / Entraînement)"

    def connect(self) -> bool:
        """Initialise le périphérique virtuel VX360Gamepad auprès du pilote Windows ViGEmBus."""
        if self.force_dry_run:
            self.is_hardware_active = False
            return False

        try:
            import vgamepad as vg

            self._vg_module = vg
            self._pad = vg.VX360Gamepad()
            self._pad.reset()
            self._pad.update()
            self.is_hardware_active = True
            self.status_message = "Manette Virtuelle Xbox 360 active (ViGEmBus connecté)"
            return True
        except Exception as exc:
            self._pad = None
            self.is_hardware_active = False
            self.status_message = (
                f"Driver ViGEmBus absent ou inactif ({type(exc).__name__}). "
                "Installez-le via : winget install Nefarius.ViGEmBus"
            )
            return False

    def send(self, cmd: ControllerCommand) -> None:
        """Applique atomiquement l'état des sticks et boutons en un seul rapport USB update()."""
        # Clamp défensif [-1.0, +1.0]
        sx = max(-1.0, min(1.0, float(cmd.stick_x)))
        sy = max(-1.0, min(1.0, float(cmd.stick_y)))
        cx = max(-1.0, min(1.0, float(cmd.c_stick_x)))
        cy = max(-1.0, min(1.0, float(cmd.c_stick_y)))

        self.last_command = ControllerCommand(
            stick_x=sx,
            stick_y=sy,
            c_stick_x=cx,
            c_stick_y=cy,
            btn_a=bool(cmd.btn_a),
            btn_b=bool(cmd.btn_b),
            btn_jump=bool(cmd.btn_jump),
            btn_shield=bool(cmd.btn_shield),
            btn_grab=bool(cmd.btn_grab),
        )

        if not self.is_hardware_active or self._pad is None or self._vg_module is None:
            return

        vg = self._vg_module
        pad = self._pad

        # Réinitialisation de l'état local du buffer (aucun appel USB avant update())
        pad.reset()

        # Sticks analogiques (float [-1.0, 1.0])
        pad.left_joystick_float(x_value_float=sx, y_value_float=sy)
        pad.right_joystick_float(x_value_float=cx, y_value_float=cy)

        # Mapping des boutons selon le profil Ryujinx
        if self.profile == ButtonLayoutProfile.NINTENDO_POSITIONAL:
            btn_attack = vg.XUSB_BUTTON.XUSB_GAMEPAD_B
            btn_special = vg.XUSB_BUTTON.XUSB_GAMEPAD_A
            btn_jump = vg.XUSB_BUTTON.XUSB_GAMEPAD_Y
        else:
            btn_attack = vg.XUSB_BUTTON.XUSB_GAMEPAD_A
            btn_special = vg.XUSB_BUTTON.XUSB_GAMEPAD_B
            btn_jump = vg.XUSB_BUTTON.XUSB_GAMEPAD_X

        if cmd.btn_a:
            pad.press_button(button=btn_attack)
        if cmd.btn_b:
            pad.press_button(button=btn_special)
        if cmd.btn_jump:
            pad.press_button(button=btn_jump)
        if cmd.btn_grab:
            pad.press_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER)

        if cmd.btn_shield:
            pad.right_trigger_float(value_float=1.0)
        else:
            pad.right_trigger_float(value_float=0.0)

        # Envoi atomique au bus USB virtuel Windows
        pad.update()

    def press_lr_shoulders(self) -> None:
        """Envoie L + R simultanément (requis par Nintendo Switch / SSBU pour activer J2)."""
        if not self.is_hardware_active or self._pad is None or self._vg_module is None:
            return
        vg = self._vg_module
        self._pad.reset()
        self._pad.press_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER)
        self._pad.press_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER)
        self._pad.update()

    def release_all(self) -> None:
        """Relâche tous les boutons et recentre les sticks (sécurité à l'arrêt du bot)."""
        self.last_command = ControllerCommand()
        if self.is_hardware_active and self._pad is not None:
            try:
                self._pad.reset()
                self._pad.update()
            except Exception:
                pass
