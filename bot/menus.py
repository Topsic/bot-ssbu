"""
Pilote des menus : nouvelle partie automatique et perso aléatoire.

Dans les menus, le plugin n'envoie rien (il ne tourne que pendant un combat) : le bot navigue à l'aveugle.
- Résultats -> sélection des persos : on appuie sur A plusieurs fois.
- Perso aléatoire : le curseur est d'abord ramené dans le coin haut-gauche (stick tenu en diagonale,
  le curseur bute contre le bord de l'écran), puis on rejoue le trajet enregistré une fois par
  l'utilisateur jusqu'à la case « ? » (aléatoire), et on appuie sur A.
- Lancement : on appuie sur + (START) jusqu'à ce que le combat commence.

Si tu lui as appris les écrans (onglet Menus), il ne navigue plus à l'aveugle : il regarde l'image de
Ryujinx (voir screen.py), sait sur quel écran il est, et guide son curseur jusqu'à la bonne case.
"""

from __future__ import annotations

import time
from typing import Callable, List, Sequence

from .gamepad import NEUTRAL, Pad
from . import screen as vision

HOME_SECONDS = 2.5      # temps pour que le curseur bute dans le coin haut-gauche


class MenuPilot:
    def __init__(self, gamepad, should_stop: Callable[[], bool], log: Callable[[str], None]) -> None:
        self.pad = gamepad
        self.should_stop = should_stop
        self.log = log
        self._static: list = []     # taches de la couleur du curseur qui ne bougent pas (son jeton)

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


    # ------------------------------------------------------------ avec les yeux (screen.py)
    def _find_hand(self, knowledge, capture, toward: Sequence[float]):
        """Repère LA main du bot parmi les taches de sa couleur : c'est celle qui bouge avec le stick.

        Son jeton « P2 », posé sur le perso du match précédent, a la même couleur mais ne bouge pas."""
        before = knowledge.cursor_candidates(capture())
        self._static = []
        if len(before) <= 1:
            return before[0] if before else None
        # petit coup de stick vers la cible, puis on regarde quelle tache s'est déplacée
        ex, ey = toward[0] - before[0][0], toward[1] - before[0][1]
        lx, ly = (0.8 if ex >= 0 else -0.8), (-0.8 if ey >= 0 else 0.8)
        if not self.hold(Pad(lx=lx, ly=ly), 0.12):
            return None
        after = knowledge.cursor_candidates(capture())
        best, moved = None, 0.008
        for a in after:
            nearest = min(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for b in before)
            if nearest > moved:
                best, moved = a, nearest
        if best is not None:
            # ce qui n'a pas bougé (le jeton) sera ignoré ensuite, même quand la main passe à côté
            self._static = [b for b in before if min(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a in after) < 0.01
                            and abs(b[0] - best[0]) + abs(b[1] - best[1]) > 0.03]
            return best
        return after[0] if after else None

    def _track(self, knowledge, capture, pos):
        """La main, là où elle était : la tache la plus proche, en ignorant le jeton immobile."""
        cands = knowledge.cursor_candidates(capture())
        moving = [c for c in cands if all(abs(c[0] - s[0]) + abs(c[1] - s[1]) > 0.02 for s in self._static)]
        pool = moving or cands
        near = min(pool, key=lambda c: (c[0] - pos[0]) ** 2 + (c[1] - pos[1]) ** 2, default=None)
        return near if near is not None and abs(near[0] - pos[0]) + abs(near[1] - pos[1]) < 0.25 else None

    def go_to(self, knowledge, target: Sequence[float], capture=vision.capture, tries: int = 80) -> bool:
        """Guide le curseur du bot jusqu'à la case (fractions 0..1), en regardant l'écran à chaque pas."""
        lost = 0
        pos = None
        for _ in range(tries):
            if pos is None:
                pos = self._find_hand(knowledge, capture, target)
            else:
                pos = self._track(knowledge, capture, pos)
            if pos is None:
                lost += 1
                if lost > 6:
                    self.log("Menus : curseur du bot introuvable (refais l'étape 2 dans l'onglet Menus)")
                    return False
                # curseur caché (sous un panneau, ou pas encore apparu) : on le bouge un peu
                if not self.hold(Pad(lx=0.0, ly=0.6), 0.1):
                    return False
                continue
            lost = 0
            ex, ey = target[0] - pos[0], target[1] - pos[1]
            if abs(ex) < 0.012 and abs(ey) < 0.018:
                return True
            gain = 6.0
            lx = max(-1.0, min(1.0, ex * gain))
            ly = max(-1.0, min(1.0, -ey * gain))        # écran : y vers le bas ; stick : y vers le haut
            # petits pas quand on est proche, pour ne pas dépasser la case
            dur = 0.05 if max(abs(ex), abs(ey)) < 0.05 else 0.12
            if not self.hold(Pad(lx=lx, ly=ly), dur):
                return False
        return False

    def navigate(self, knowledge, choice: str, is_in_match: Callable[[], bool],
                 capture=vision.capture, timeout: float = 120.0, once: bool = False) -> bool:
        """Des résultats jusqu'au combat suivant, en reconnaissant chaque écran.

        choice : nom de la case à prendre ("aleatoire", un perso marqué) ; "" = garder le même perso."""
        end = time.monotonic() + timeout
        picked = not choice or choice not in knowledge.tiles
        if choice and choice not in knowledge.tiles:
            self.log(f"Menus : la case « {choice} » n'est pas marquée (onglet Menus, étape 2) : il garde son perso")
        elif choice and knowledge.cursor_rgb is None:
            picked = True
            self.log("Menus : son curseur n'est pas marqué (onglet Menus, étape 2) : il garde son perso")
        unknown_since = None
        while time.monotonic() < end:
            if is_in_match():
                return True
            img = capture()
            if img is None:
                self.log("Menus : fenêtre Ryujinx introuvable ou cachée")
                if not self._sleep(1.0):
                    return False
                continue
            name, _ = knowledge.classify(img)
            action = vision.SCREEN_ACTIONS.get(name or "")
            if action == "PICK":
                unknown_since = None
                if not picked:
                    self.log(f"Menus : va sur la case « {choice} »...")
                    if self.go_to(knowledge, knowledge.tiles[choice], capture) and self.press("A"):
                        picked = True
                        if not self._sleep(0.6):
                            return False
                        continue
                    picked = True       # raté : on lance quand même avec le perso déjà choisi
                self.log("Menus : lance la partie...")
                if not self.press("START") or not self._sleep(1.0):
                    return False
                if once:
                    return True
            elif action:
                unknown_since = None
                self.log(f"Menus : écran « {name} » -> {action}")
                if not self.press(action) or not self._sleep(0.7):
                    return False
            else:
                # écran inconnu : souvent un chargement. Si ça dure, on tente A.
                now = time.monotonic()
                unknown_since = unknown_since or now
                if now - unknown_since > 5:
                    self.log("Menus : écran inconnu, j'appuie sur A")
                    if not self.press("A"):
                        return False
                    unknown_since = now
                if not self._sleep(0.4):
                    return False
        return is_in_match()
