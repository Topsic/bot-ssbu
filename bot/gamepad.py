"""
Manette virtuelle Xbox 360 (ViGEmBus via vgamepad) vue par Ryujinx comme "Xbox 360 Controller".

Dans Ryujinx, le profil Pro Controller par défaut d'une manette XInput est *positionnel* :
le bouton A de la Switch (à droite) correspond au bouton B de la Xbox (à droite), etc.
Si l'attaque et le spécial sont inversés en jeu, choisis le profil "xbox".
"""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(slots=True)
class Pad:
    """État de la manette pour UNE frame. Sticks dans [-1, 1], y positif = haut."""

    lx: float = 0.0
    ly: float = 0.0
    cx: float = 0.0
    cy: float = 0.0
    a: bool = False        # attaque
    b: bool = False        # spécial
    jump: bool = False     # X
    shield: bool = False   # ZR
    grab: bool = False     # R
    taunt: bool = False    # croix directionnelle haut

    def copy(self, **changes) -> "Pad":
        return replace(self, **changes)


NEUTRAL = Pad()

LAYOUTS = {
    # Switch A/B/X  ->  bouton Xbox
    "nintendo": {"a": "B", "b": "A", "jump": "Y"},
    "xbox": {"a": "A", "b": "B", "jump": "X"},
}


class VirtualGamepad:
    def __init__(self, layout: str = "nintendo") -> None:
        self.layout = layout
        self.active = False
        self.message = ""
        self._vg = None
        self._pad = None
        self.last = NEUTRAL
        try:
            import vgamepad as vg

            self._vg = vg
            self._pad = vg.VX360Gamepad()
            self._pad.reset()
            self._pad.update()
            self.active = True
            self.message = "Manette virtuelle active (Xbox 360 Controller)"
        except Exception as exc:  # pilote ViGEmBus absent, pas Windows, etc.
            self.message = (f"Manette virtuelle indisponible ({type(exc).__name__}). "
                            "Installe ViGEmBus avec INSTALLER.bat puis redémarre le PC.")

    def _button(self, name: str):
        return getattr(self._vg.XUSB_BUTTON, f"XUSB_GAMEPAD_{name}")

    def send(self, pad: Pad) -> None:
        self.last = pad
        if not self.active:
            return
        p = self._pad
        clamp = lambda v: max(-1.0, min(1.0, float(v)))  # noqa: E731
        p.reset()
        p.left_joystick_float(x_value_float=clamp(pad.lx), y_value_float=clamp(pad.ly))
        p.right_joystick_float(x_value_float=clamp(pad.cx), y_value_float=clamp(pad.cy))
        mapping = LAYOUTS.get(self.layout, LAYOUTS["nintendo"])
        if pad.a:
            p.press_button(button=self._button(mapping["a"]))
        if pad.b:
            p.press_button(button=self._button(mapping["b"]))
        if pad.jump:
            p.press_button(button=self._button(mapping["jump"]))
        if pad.grab:
            p.press_button(button=self._button("RIGHT_SHOULDER"))
        if pad.taunt:
            p.press_button(button=self._button("DPAD_UP"))
        p.right_trigger_float(value_float=1.0 if pad.shield else 0.0)
        p.update()

    # -- aides pour les menus ---------------------------------------------
    def press_raw(self, *buttons: str, lx: float = 0.0, ly: float = 0.0) -> None:
        """Appuie sur des boutons Xbox bruts (ex: 'LEFT_SHOULDER', 'A')."""
        if not self.active:
            return
        self._pad.reset()
        for name in buttons:
            self._pad.press_button(button=self._button(name))
        self._pad.left_joystick_float(x_value_float=lx, y_value_float=ly)
        self._pad.update()

    def release(self) -> None:
        self.last = NEUTRAL
        if self.active:
            try:
                self._pad.reset()
                self._pad.update()
            except Exception:
                pass
