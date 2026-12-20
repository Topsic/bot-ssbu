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

    def _acquire(self, knowledge, capture, target: Sequence[float]):
        """Trouve la main du bot : on pousse son stick et on regarde ce qui bouge à l'écran.

        La main d'un autre joueur, un texte blanc ou son jeton « P2 » ne bougent pas avec SA manette :
        aucune confusion possible. Si sa main n'a jamais été marquée, on apprend sa forme au passage."""
        before = capture()
        if before is None:
            return None
        guess = knowledge.cursor_candidates(before) if knowledge.has_hand() else []
        start = guess[0] if guess else (0.5, 0.4)
        ex, ey = target[0] - start[0], target[1] - start[1]
        if abs(ex) + abs(ey) < 0.02:
            ex, ey = 0.1, 0.0
        norm = max(abs(ex), abs(ey))
        if not self.hold(Pad(lx=0.9 * ex / norm, ly=-0.9 * ey / norm), 0.15):
            return None
        after = capture()
        spot = vision.motion_spot(before, after)
        if spot is not None:
            if knowledge.has_hand():
                if knowledge.hand is None:
                    # repérage par couleur : ce qui n'a pas bougé (son jeton) sera ignoré ensuite
                    now = knowledge.cursor_candidates(after)
                    self._static += [b for b in guess if any(abs(b[0] - a[0]) + abs(b[1] - a[1]) < 0.01
                                                            for a in now)
                                    and abs(b[0] - spot[0]) + abs(b[1] - spot[1]) > 0.06]
                found = self._near(knowledge, after, spot, 0.1)
                if found is not None:
                    return found
            else:
                # jamais marquée : le gant est surtout SOUS le bout du doigt -> on vise un peu au-dessus
                tip = (spot[0], max(0.0, spot[1] - 0.04))
                hand = vision.learn_hand(after, *tip) if vision.Image is not None else None
                if hand is not None:
                    knowledge.hand = hand
                    found = knowledge.cursor_near(after, tip, 0.08)
                    if found is not None:
                        self.log("Menus : main du bot repérée toute seule (elle bouge avec sa manette)")
                        return found
                return tip
        # rien n'a bougé de net (curseur caché, image figée...) : l'ancienne méthode
        if knowledge.has_hand():
            return self._near(knowledge, after, start, 0.2) if guess else None
        return None

    def _near(self, knowledge, img, pos, radius: float):
        """La main près de sa dernière position, sans jamais prendre le jeton immobile pour elle."""
        if img is None:
            return None
        if knowledge.hand is not None or not self._static:
            return knowledge.cursor_near(img, pos, radius)
        cands = [c for c in knowledge.cursor_candidates(img)
                 if all(abs(c[0] - st[0]) + abs(c[1] - st[1]) > 0.02 for st in self._static)]
        near = min(cands, key=lambda c: (c[0] - pos[0]) ** 2 + (c[1] - pos[1]) ** 2, default=None)
        if near is None or abs(near[0] - pos[0]) + abs(near[1] - pos[1]) > 2 * radius:
            return None
        return near

    def go_to(self, knowledge, target: Sequence[float], capture=vision.capture, tries: int = 160) -> bool:
        """Guide le curseur du bot jusqu'à la case (fractions 0..1), en regardant l'écran à chaque pas.

        Le stick reste poussé pendant qu'on regarde (pas d'arrêt entre deux images) : la main file
        droit sur la case et ralentit en approchant. Quelques secondes au lieu de plusieurs dizaines."""
        lost = 0
        pos = None
        self._static = []
        for _ in range(tries):
            if self.should_stop():
                self.pad.send(NEUTRAL)
                return False
            if pos is None:
                self.pad.send(NEUTRAL)
                pos = self._acquire(knowledge, capture, target)
                if pos is None:
                    lost += 1
                    if lost > 5:
                        self.log("Menus : main du bot introuvable. Onglet Menus : « Ce que le bot voit », "
                                 "puis remarque sa main (étape 2)")
                        return False
                    if not self.hold(Pad(lx=0.0, ly=-0.6), 0.12):     # main cachée sous un panneau ?
                        return False
                    continue
                lost = 0
            ex, ey = target[0] - pos[0], target[1] - pos[1]
            if abs(ex) < 0.012 and abs(ey) < 0.018:
                self.pad.send(NEUTRAL)
                self._sleep(0.05)
                # vérifie qu'elle s'est bien arrêtée sur la case (pas d'élan)
                img = capture()
                last = self._near(knowledge, img, pos, 0.06)
                if last is None or (abs(target[0] - last[0]) < 0.015 and abs(target[1] - last[1]) < 0.022):
                    return True
                pos = last
                continue
            gain = 9.0
            def axis(e: float) -> float:
                v = max(-1.0, min(1.0, e * gain))
                return v if abs(v) >= 0.32 or abs(e) < 0.004 else (0.32 if v > 0 else -0.32)
            self.pad.send(Pad(lx=axis(ex) if abs(ex) >= 0.006 else 0.0,
                              ly=-axis(ey) if abs(ey) >= 0.009 else 0.0))   # écran : y vers le bas
            if not self._sleep(0.03):
                self.pad.send(NEUTRAL)
                return False
            img = capture()
            new = self._near(knowledge, img, pos, 0.12)
            if new is None:
                self.pad.send(NEUTRAL)
            pos = new
        self.pad.send(NEUTRAL)
        return False

    def navigate(self, knowledge, choice: str, is_in_match: Callable[[], bool],
                 capture=vision.capture, timeout: float = 120.0, once: bool = False) -> bool:
        """Des résultats jusqu'au combat suivant, en reconnaissant chaque écran.

        choice : nom de la case à prendre ("aleatoire", un perso marqué) ; "" = garder le même perso."""
        end = time.monotonic() + timeout
        picked = not choice or choice not in knowledge.tiles
        if choice and choice not in knowledge.tiles:
            self.log(f"Menus : la case « {choice} » n'est pas marquée (onglet Menus, étape 2) : il garde son perso")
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
                if now - unknown_since > 2.5:
                    self.log("Menus : écran inconnu, j'appuie sur A")
                    if not self.press("A"):
                        return False
                    unknown_since = now
                if not self._sleep(0.4):
                    return False
        return is_in_match()

    def leave_results(self, knowledge, is_in_match: Callable[[], bool], capture=vision.capture,
                      timeout: float = 30.0) -> bool:
        """Fin de match : appuie sur A sur l'écran des résultats jusqu'à la sélection des persos.

        L'écran des résultats change selon le perso gagnant : un écran inconnu qui mène à la sélection
        quand on appuie sur A était un écran de résultats. Il est appris au passage (self.learned)."""
        self.learned = False
        if not knowledge.screens:
            # rien d'appris : quelques A espacés, le temps que l'écran des résultats arrive
            if not self._sleep(3.0):
                return False
            for _ in range(3):
                if is_in_match() or not self.press("A") or not self._sleep(1.2):
                    return is_in_match()
            return True
        end = time.monotonic() + timeout
        unknown_img, unknown_since, pressed_unknown = None, None, None
        while time.monotonic() < end:
            if is_in_match():
                return True
            img = capture()
            if img is None:
                if not self._sleep(0.5):
                    return False
                continue
            name, _ = knowledge.classify(img)
            if name == "selection":
                if pressed_unknown is not None:
                    knowledge.teach_screen("resultats", pressed_unknown)
                    self.learned = True
                return True
            action = vision.SCREEN_ACTIONS.get(name or "")
            if action and action != "PICK":
                unknown_since = None
                self.log(f"Menus : écran « {name} » -> {action}")
                if not self.press(action) or not self._sleep(0.6):
                    return False
                continue
            now = time.monotonic()
            unknown_since = unknown_since or now
            unknown_img = img
            if now - unknown_since > 1.5:
                self.log("Menus : écran inconnu après le match (résultats ?) : A")
                pressed_unknown = unknown_img
                if not self.press("A"):
                    return False
                unknown_since = now
            if not self._sleep(0.3):
                return False
        return False
