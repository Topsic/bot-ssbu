"""
Thème de l'appli : les mêmes couleurs et la même police que la page « cerveau du bot ».

On part du thème intégré de CustomTkinter et on remplace ses couleurs : tous les widgets
(boutons, menus, interrupteurs, onglets...) sont ainsi cohérents sans les régler un par un.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import customtkinter as ctk

BG = "#0d0f13"          # fond de la fenêtre
PANEL = "#14171d"       # panneaux
PANEL_2 = "#1a1e25"     # champs, boutons secondaires
LINE = "#262b34"        # bordures
TEXT = "#e9ebee"
TEXT_2 = "#a3aab4"      # texte secondaire (contraste > 7:1 sur PANEL)
ACCENT = "#338ced"      # bleu du bot
ACCENT_HOVER = "#2a76c9"
GOOD = "#2fb36b"
GOOD_HOVER = "#27965a"
BAD = "#eb6263"
BAD_HOVER = "#cf4f50"
WARN = "#f0a23a"

FONT_DIR = Path(__file__).parent / "assets" / "fonts"
DISPLAY = "Chakra Petch"     # police des titres (la même que sur la page du cerveau)
BODY = "Segoe UI"


def _two(c: str) -> list:
    return [c, c]


def install() -> None:
    """À appeler avant de créer la fenêtre."""
    for f in FONT_DIR.glob("*.ttf"):      # Windows ne charge pas le woff2 (réservé à la page web)
        try:
            ctk.FontManager.load_font(str(f))
        except Exception:
            pass
    base = Path(ctk.__file__).parent / "assets" / "themes" / "blue.json"
    theme = json.loads(base.read_text(encoding="utf-8"))
    theme["CTk"]["fg_color"] = _two(BG)
    theme["CTkToplevel"]["fg_color"] = _two(BG)
    theme["CTkFrame"].update(fg_color=_two(PANEL), top_fg_color=_two(PANEL_2), border_color=_two(LINE),
                             corner_radius=10)
    theme["CTkButton"].update(fg_color=_two(ACCENT), hover_color=_two(ACCENT_HOVER), text_color=_two("#ffffff"),
                              border_color=_two(LINE), corner_radius=8)
    theme["CTkLabel"]["text_color"] = _two(TEXT)
    theme["CTkSwitch"].update(fg_color=_two("#3a404a"), progress_color=_two(ACCENT), button_color=_two(TEXT),
                              button_hover_color=_two("#ffffff"), text_color=_two(TEXT))
    theme["CTkOptionMenu"].update(fg_color=_two(PANEL_2), button_color=_two(PANEL_2),
                                  button_hover_color=_two(LINE), text_color=_two(TEXT), corner_radius=8)
    theme["DropdownMenu"].update(fg_color=_two(PANEL_2), hover_color=_two(LINE), text_color=_two(TEXT))
    theme["CTkSegmentedButton"].update(fg_color=_two(PANEL), selected_color=_two(ACCENT),
                                       selected_hover_color=_two(ACCENT_HOVER), unselected_color=_two(PANEL),
                                       unselected_hover_color=_two(PANEL_2), text_color=_two(TEXT),
                                       border_width=3, corner_radius=8)
    theme["CTkTextbox"].update(fg_color=_two(PANEL_2), text_color=_two(TEXT), border_color=_two(LINE))
    theme["CTkEntry"].update(fg_color=_two(PANEL_2), border_color=_two(LINE), text_color=_two(TEXT))
    theme["CTkScrollbar"].update(button_color=_two("#343a44"), button_hover_color=_two("#454c58"))
    theme["CTkFont"]["Windows"] = {"family": BODY, "size": 13, "weight": "normal"}
    out = Path(os.environ.get("TEMP", ".")) / "botssbu_theme.json"
    out.write_text(json.dumps(theme), encoding="utf-8")
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme(str(out))


def display(size: int, weight: str = "bold") -> tuple:
    return (DISPLAY, size, weight)


def body(size: int = 13, weight: str = "normal") -> tuple:
    return (BODY, size, weight)
