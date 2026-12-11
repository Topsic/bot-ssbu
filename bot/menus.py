"""
Pilote des menus : nouvelle partie automatique et perso aléatoire.

Dans les menus, le plugin n'envoie rien (il ne tourne que pendant un combat) : le bot navigue à l'aveugle.
- Résultats -> sélection des persos : on appuie sur A plusieurs fois.
- Perso aléatoire : le curseur est d'abord ramené dans le coin haut-gauche (stick tenu en diagonale,
  le curseur bute contre le bord de l'écran), puis on rejoue le trajet enregistré une fois par
  l'utilisateur jusqu'à la case « ? » (aléatoire), et on appuie sur A.
- Lancement : on appuie sur + (START) jusqu'à ce que le combat commence.
"""

from __future__ import annotations

import time
from typing import Callable, List, Sequence

from .gamepad import NEUTRAL, Pad

HOME_SECONDS = 2.5      # temps pour que le curseur bute dans le coin haut-gauche


class MenuPilot:
    def __init__(self, gamepad, should_stop: Callable[[], bool], log: Callable[[str], None]) -> None:
        self.pad = gamepad
        self.should_stop = should_stop
        self.log = log

    # ------------------------------------------------------------ briques
    def _sleep(self, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.should_stop():
                return False
            time.sleep(0.02)
        return True

    def hold(self, pad: Pad, seconds: float) -> bool:
        self.pad.send(pad)
        ok = self._sleep(seconds)
        self.pad.send(NEUTRAL)
        return ok and self._sleep(0.08)

    def press(self, *buttons: str) -> bool:
        self.pad.press_raw(*buttons)
        ok = self._sleep(0.1)
        self.pad.release()
        return ok and self._sleep(0.15)

    def home_cursor(self) -> bool:
        return self.hold(Pad(lx=-1.0, ly=1.0), HOME_SECONDS)

    def replay(self, path: Sequence[Sequence[float]]) -> bool:
        for lx, ly, seconds in path:
            if not self.hold(Pad(lx=lx, ly=ly), seconds):
                return False
        return True

    # ------------------------------------------------------------ séquences
    def pick_random(self, path: Sequence[Sequence[float]]) -> bool:
        self.log("Menus : choix du perso au hasard...")
        return self.home_cursor() and self.replay(path) and self.press("A")

    def new_game(self, random_path: List[List[float]], is_in_match: Callable[[], bool]) -> bool:
        """Résultats -> (perso aléatoire) -> lancement. Renvoie True si un combat a démarré."""
        self.log("Menus : passe l'écran des résultats...")
        if not self._sleep(2.0):
            return False
        for _ in range(8):                       # résultats, éventuels écrans de récompense
            if is_in_match() or not self.press("A"):
                return is_in_match()
            if not self._sleep(0.6):
                return False
        if random_path and not self.pick_random(random_path):
            return False
        self.log("Menus : lance la partie...")
        for _ in range(12):
            if is_in_match():
                return True
            if not self.press("START") or not self._sleep(1.0):
                return False
        return is_in_match()
