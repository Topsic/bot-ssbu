"""
Modèle du terrain appris en direct : fonctionne sur TOUTES les maps.

Le plugin n'exporte pas la géométrie réelle des stages : on la déduit des positions
observées. Là où un perso pose le pied, il y a du sol ; là où il s'accroche, il y a un rebord.
Le modèle démarre prudent (scène étroite) et se cale sur la vraie map en quelques secondes :
bords de la scène principale, hauteur du sol, plateformes (même mobiles, elles sont ré-apprises).
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from .telemetry import Fighter

# Les stages légaux (choisis par le joueur). Dimensions approximatives d'Ultimate, centrées sur x = 0 :
# demi-largeur au rebord, zones de mort (gauche/droite, haut, bas), hauteurs des plateformes FIXES
# (() : pas de plateforme fixe ; les plateformes mobiles de Smashville / Town and City sont apprises
# en direct). Elles servent à reconnaître la map et à savoir où l'on meurt : la vraie géométrie
# reste apprise en jouant (rebords, sol, plateformes), et elle a toujours le dernier mot.
LEGAL_STAGES = {
    "Battlefield":           {"ledge": 71.0, "blast": (224.0, 200.0, -131.0), "plats": (27.0, 54.0)},
    "Petit Battlefield":     {"ledge": 71.0, "blast": (224.0, 200.0, -131.0), "plats": (27.0,)},
    "Destination Finale":    {"ledge": 86.0, "blast": (240.0, 192.0, -140.0), "plats": ()},
    "Yoshi's Story":         {"ledge": 56.0, "blast": (175.0, 169.0, -91.0), "plats": (23.0, 42.0)},
    "Stade Pokémon 2":       {"ledge": 88.0, "blast": (230.0, 180.0, -135.0), "plats": (25.0,)},
    "Smashville":            {"ledge": 70.0, "blast": (175.0, 167.0, -125.0), "plats": ()},
    "Ligue Pokémon de Kalos": {"ledge": 72.0, "blast": (205.0, 185.0, -135.0), "plats": (30.0,)},
    "Town and City":         {"ledge": 72.0, "blast": (190.0, 170.0, -130.0), "plats": ()},
    "Jardin Radieux":        {"ledge": 79.0, "blast": (210.0, 190.0, -130.0), "plats": (32.0,)},
}
REF_BLAST_GAP = 224.0 - 71.0   # rebord -> zone de mort latérale sur Battlefield (référence des % de kill)

PLATFORM_BIN = 4.0   # précision horizontale des plateformes apprises
BLOCK_LIFE = 60 * 12  # un bloc de Steve vu il y a plus de 12 s est sans doute cassé ou disparu
BLOCK_HALF = 5.0      # demi-largeur d'un bloc de Steve (approximative)


class StageModel:
    """Bords gauche et droit appris séparément : marche aussi sur les maps décalées ou asymétriques."""

    START_HALF_WIDTH = 35.0   # avant d'avoir vu la map : on suppose une petite scène (remonter trop tôt
                              # ne coûte rien, remonter trop tard tue)

    def __init__(self, edge: float = START_HALF_WIDTH, floor: float = 0.0) -> None:
        self.left, self.right = -edge, edge
        self.floor = floor        # hauteur du sol principal
        self.floor_seen = False
        self.ledge_seen = {-1: False, 1: False}
        self._platform_cells: Dict[Tuple[int, int], int] = {}   # (x, y) arrondis -> dernier tick vu
        self._block_cells: Dict[Tuple[int, int], int] = {}      # sol temporaire (blocs de Steve)
        self._real_blocks: List[Tuple[float, float]] = []        # blocs lus par le plugin (x, y)
        self._real_known = False                                 # le plugin lit les blocs (un Steve est là)
        self.block_top = 0.0     # hauteur du dessus d'un bloc par rapport à sa position (apprise)
        self.steve_present = False   # un Steve joue : un sol inattendu est sans doute un de ses blocs
        self._tick = 0
        self.legal = True            # on joue sur les stages légaux (tous centrés et symétriques)
        self.name = ""               # stage reconnu ("" tant que ce n'est pas sûr)

    # -- géométrie déduite -------------------------------------------------
    @property
    def center(self) -> float:
        return (self.left + self.right) / 2

    @property
    def edge(self) -> float:
        """Demi-largeur de la scène principale."""
        return (self.right - self.left) / 2

    def side(self, x: float) -> float:
        """-1 si x est du côté gauche de la scène, +1 du côté droit."""
        return 1.0 if x >= self.center else -1.0

    def _extend(self, x: float) -> None:
        if x < self.left and not self.ledge_seen[-1]:
            self.left = x
        if x > self.right and not self.ledge_seen[1]:
            self.right = x

    def observe(self, f: Fighter) -> None:
        self._tick += 1
        if f.on_ledge:
            # un perso accroché pend juste à l'extérieur du bord : c'est la mesure la plus fiable
            side = self.side(f.x) if (self.right - self.left) > 20 else (1 if f.x >= 0 else -1)
            hang = f.x - 2.0 * side
            if side > 0:
                self.right = hang
            else:
                self.left = hang
            self.ledge_seen[int(side)] = True
            if not self.floor_seen:
                self.floor = f.y + 5.0           # le rebord est à hauteur du sol
            # stages légaux : centrés sur 0 et symétriques -> un rebord donne aussi l'autre
            if self.legal and abs(hang) > 40 and not self.ledge_seen[-int(side)]:
                if side > 0:
                    self.left = min(self.left, -hang)
                else:
                    self.right = max(self.right, -hang)
            self._identify()
            return
        if not f.grounded:
            return
        on_real = self._standing_on_real_block(f)
        if on_real is not None:
            # quelqu'un debout sur un vrai bloc : on apprend où est le dessus d'un bloc
            self.block_top += 0.2 * ((f.y - on_real[1]) - self.block_top)
            return
        if self._is_block(f):
            # debout hors de la scène connue (ou sous son sol) : c'est un bloc posé par Steve, pas la scène.
            # On le retient à part, sans toucher aux bords ni au sol de la map.
            self._block_cells[(round(f.x / PLATFORM_BIN), round(f.y))] = self._tick
            return
        if not self.floor_seen or f.y < self.floor - 1.0:
            # premier sol vu ou sol plus bas : le sol principal est le plus bas où l'on se pose.
            # La scène connue repart de ce pied et s'élargit à mesure que les persos la parcourent.
            self._platform_cells.clear()
            if not self.ledge_seen[-1]:
                self.left = f.x
            if not self.ledge_seen[1]:
                self.right = f.x
            self.floor, self.floor_seen = f.y, True
        if f.y < self.floor + 6:
            self._extend(f.x)
        else:
            key = (round(f.x / PLATFORM_BIN), round(f.y))
            new = key not in self._platform_cells
            self._platform_cells[key] = self._tick
            if new:
                self._identify()

    def _is_block(self, f: Fighter) -> bool:
        if not self.floor_seen:
            return False
        if self.steve_present:
            # Avec Steve, même sans avoir vu les rebords : plus bas que le sol, ou hors de la scène
            # connue à une autre hauteur que le sol, c'est un bloc (la scène principale est plate).
            if f.y < self.floor - 2:
                return True
            if not self.over_stage(f.x, 2) and abs(f.y - self.floor) > 1.5:
                return True
        outside = ((f.x < self.left - 2 and self.ledge_seen[-1]) or (f.x > self.right + 2 and self.ledge_seen[1]))
        under = f.y < self.floor - 3 and self.ledge_seen[-1] and self.ledge_seen[1]
        return outside or under

    def set_blocks(self, blocks: List[Tuple[float, float]], known: bool) -> None:
        """Les blocs lus directement par le plugin (positions exactes, même sans personne dessus)."""
        self._real_blocks = list(blocks)
        self._real_known = known

    def _standing_on_real_block(self, f: Fighter):
        for bx, by in self._real_blocks:
            if abs(f.x - bx) <= BLOCK_HALF and -3 <= f.y - by <= 14 and not (
                    self.over_stage(f.x) and abs(f.y - self.floor) < 1.5):
                return bx, by
        return None

    def blocks(self) -> List[Tuple[float, float, float]]:
        """Blocs (sol temporaire) : (x_min, x_max, y du dessus). Lus par le plugin quand c'est possible,
        sinon devinés là où quelqu'un tient debout hors de la scène."""
        real = [(bx - BLOCK_HALF, bx + BLOCK_HALF, by + self.block_top) for bx, by in self._real_blocks]
        if self._real_known:
            return real
        return real + self._cells_to_spans(self._block_cells, BLOCK_LIFE)

    def block_between(self, x1: float, x2: float, y: float) -> bool:
        """Un bloc posé au sol entre ces deux points, à hauteur du corps (un mur)."""
        lo, hi = min(x1, x2), max(x1, x2)
        return any(x_max > lo + 3 and x_min < hi - 3 and y < top <= y + 20
                   for x_min, x_max, top in self.blocks())

    def ledge_covered(self, side: float) -> bool:
        """Un bloc recouvre ce rebord (on ne peut plus s'y accrocher : il faut remonter par-dessus)."""
        edge = self.ledge_x(side)
        return any(x_min - 3 <= edge <= x_max + 3 and abs(y - self.floor) < 6 for x_min, x_max, y in self.blocks())

    # -- quel stage ? -------------------------------------------------------
    def _identify(self) -> None:
        """Reconnaît le stage légal à sa largeur (rebords vus) et aux hauteurs de ses plateformes."""
        if not self.legal or not (self.ledge_seen[-1] or self.ledge_seen[1]):
            return
        half = self.edge
        heights = sorted({round(p[2] - self.floor) for p in self.platforms()})
        best, cost = "", 99.0
        for name, d in LEGAL_STAGES.items():
            c = abs(d["ledge"] - half)
            if c > 6:
                continue
            # chaque plateforme vue doit exister dans ce stage (une plateforme mobile peut être partout)
            for h in heights:
                if d["plats"] and min(abs(h - ph) for ph in d["plats"]) > 4:
                    c += 4
            seen = sum(1 for ph in d["plats"] if any(abs(h - ph) <= 4 for h in heights))
            # une plateforme jamais vue compte un peu contre (Petit Battlefield vs Battlefield)
            c -= 0.5 * seen - 0.3 * (len(d["plats"]) - seen)
            if c < cost:
                best, cost = name, c
        self.name = best

    def blast(self) -> Tuple[float, float, float]:
        """Zones de mort (distance latérale depuis le centre, haut, bas) relatives au sol."""
        d = LEGAL_STAGES.get(self.name)
        if d is None:
            return self.edge + REF_BLAST_GAP, 200.0, -130.0
        x, top, bottom = d["blast"]
        return x, top, bottom

    def kill_scale(self) -> float:
        """> 1 : zones de mort loin (on tue plus tard), < 1 : proches (Yoshi's Story, Smashville)."""
        if self.name not in LEGAL_STAGES:
            return 1.0
        d = LEGAL_STAGES[self.name]
        return max(0.75, min(1.25, (d["blast"][0] - d["ledge"]) / REF_BLAST_GAP))

    # -- plateformes -------------------------------------------------------
    def platforms(self, max_age: int = 60 * 60) -> List[Tuple[float, float, float]]:
        """Plateformes vues récemment : liste de (x_min, x_max, y)."""
        return self._cells_to_spans(self._platform_cells, max_age)

    def _cells_to_spans(self, store: Dict[Tuple[int, int], int], max_age: int) -> List[Tuple[float, float, float]]:
        cells = sorted((y, x) for (x, y), seen in store.items()
                       if self._tick - seen <= max_age)
        out: List[Tuple[float, float, float]] = []
        for y, x in cells:
            if out and abs(out[-1][2] - y) <= 1 and x * PLATFORM_BIN - out[-1][1] <= PLATFORM_BIN * 1.5:
                out[-1] = (out[-1][0], x * PLATFORM_BIN, out[-1][2])
            else:
                out.append((x * PLATFORM_BIN, x * PLATFORM_BIN, float(y)))
        return [(a - PLATFORM_BIN / 2, b + PLATFORM_BIN / 2, y) for a, b, y in out]

    def ground_below(self, x: float, y: float) -> float:
        """Hauteur du sol sous ce point : la plus haute plateforme en dessous, sinon le sol principal."""
        best = self.floor if self.over_stage(x) else self.floor - 1000.0
        for x_min, x_max, py in self.platforms() + self.blocks():
            if x_min - 2 <= x <= x_max + 2 and py <= y + 1 and py > best:
                best = py
        return best

    def platform_at(self, x: float, y: float):
        """La plateforme (x_min, x_max, y) à cette position, ou None."""
        for p in self.platforms():
            if p[0] - 3 <= x <= p[1] + 3 and abs(p[2] - y) <= 3:
                return p
        return None

    def on_platform(self, f: Fighter) -> bool:
        return f.grounded and f.y >= self.floor + 6

    # -- questions posées par le cerveau -----------------------------------
    def over_stage(self, x: float, margin: float = 0.0) -> bool:
        return self.left - margin <= x <= self.right + margin

    def offstage(self, f: Fighter, margin: float = 0.0) -> bool:
        return (not f.grounded) and (not self.over_stage(f.x, margin) or f.y < self.floor - 8)

    def near_edge(self, x: float, margin: float = 12.0) -> bool:
        return x < self.left + margin or x > self.right - margin

    def clamp(self, x: float, margin: float = 8.0) -> float:
        lo, hi = self.left + margin, self.right - margin
        if lo > hi:
            return self.center
        return max(lo, min(hi, x))

    def ledge_x(self, side: float) -> float:
        return self.right if side >= 0 else self.left
