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

PLATFORM_BIN = 4.0   # précision horizontale des plateformes apprises


class StageModel:
    def __init__(self, edge: float = 55.0, floor: float = 0.0) -> None:
        self.edge = edge          # |x| du bord de la scène principale
        self.floor = floor        # hauteur du sol principal
        self.ledge_seen = False
        self._platform_cells: Dict[Tuple[int, int], int] = {}   # (x, y) arrondis -> dernier tick vu
        self._tick = 0

    def observe(self, f: Fighter) -> None:
        self._tick += 1
        if f.on_ledge and abs(f.x) > 20:
            # un perso accroché pend juste à l'extérieur du bord : c'est la mesure la plus fiable
            hang = abs(f.x) - 2.0
            self.edge = max(self.edge, hang) if self.ledge_seen else hang
            self.ledge_seen = True
        elif f.grounded and -20 < f.y < self.floor + 6:
            self.floor = min(self.floor, f.y)       # les plateformes sont plus hautes
            if abs(f.x) > self.edge:
                self.edge = abs(f.x)
        elif f.grounded and f.y >= self.floor + 6:
            key = (round(f.x / PLATFORM_BIN), round(f.y))
            self._platform_cells[key] = self._tick

    # -- plateformes -------------------------------------------------------
    def platforms(self, max_age: int = 60 * 60) -> List[Tuple[float, float, float]]:
        """Plateformes vues récemment : liste de (x_min, x_max, y)."""
        cells = sorted((y, x) for (x, y), seen in self._platform_cells.items()
                       if self._tick - seen <= max_age)
        out: List[Tuple[float, float, float]] = []
        for y, x in cells:
            if out and abs(out[-1][2] - y) <= 1 and x * PLATFORM_BIN - out[-1][1] <= PLATFORM_BIN * 1.5:
                out[-1] = (out[-1][0], x * PLATFORM_BIN, out[-1][2])
            else:
                out.append((x * PLATFORM_BIN, x * PLATFORM_BIN, float(y)))
        return [(a - PLATFORM_BIN / 2, b + PLATFORM_BIN / 2, y) for a, b, y in out]

    def on_platform(self, f: Fighter) -> bool:
        return f.grounded and f.y >= self.floor + 6

    # -- questions posées par le cerveau -----------------------------------
    def offstage(self, f: Fighter, margin: float = 0.0) -> bool:
        return (not f.grounded) and (abs(f.x) > self.edge + margin or f.y < self.floor - 8)

    def near_edge(self, x: float, margin: float = 12.0) -> bool:
        return abs(x) > self.edge - margin

    def clamp(self, x: float, margin: float = 8.0) -> float:
        limit = max(5.0, self.edge - margin)
        return max(-limit, min(limit, x))

    def ledge_x(self, side: float) -> float:
        return self.edge * (1.0 if side >= 0 else -1.0)
