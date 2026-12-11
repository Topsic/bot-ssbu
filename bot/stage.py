"""
Modèle du terrain appris en direct.

Le plugin n'exporte pas la géométrie réelle des stages : on la déduit des positions
observées (là où les persos se tiennent debout, là où ils s'accrochent au rebord).
Le modèle démarre prudent (scène étroite) et s'élargit tout seul en quelques secondes.
"""

from __future__ import annotations

from .telemetry import Fighter


class StageModel:
    def __init__(self, edge: float = 55.0, floor: float = 0.0) -> None:
        self.edge = edge          # |x| du bord de la scène principale
        self.floor = floor        # hauteur du sol principal
        self.ledge_seen = False

    def observe(self, f: Fighter) -> None:
        if f.on_ledge and abs(f.x) > 20:
            # un perso accroché pend juste à l'extérieur du bord : c'est la mesure la plus fiable
            hang = abs(f.x) - 2.0
            self.edge = max(self.edge, hang) if self.ledge_seen else hang
            self.ledge_seen = True
        elif f.grounded and -20 < f.y < self.floor + 6:
            self.floor = min(self.floor, f.y)       # les plateformes sont plus hautes
            if abs(f.x) > self.edge:
                self.edge = abs(f.x)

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
