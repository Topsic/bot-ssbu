"""
Mémorise les habitudes de l'adversaire (bouclier, roulades, options au rebord...).
Les niveaux Difficile, Expert et Parfait s'en servent pour anticiper.
"""

from __future__ import annotations

from collections import Counter

from . import constants as S
from .telemetry import Fighter

LEDGE_OPTIONS = {S.CLIFF_CLIMB: "remontée", S.CLIFF_JUMP1: "saut", S.CLIFF_ESCAPE: "roulade",
                 S.CLIFF_ATTACK: "attaque"}
DEFENSES = {S.GUARD_ON: "bouclier", S.ESCAPE: "esquive", S.ESCAPE_F: "roulade",
            S.ESCAPE_B: "roulade", S.JUMP_SQUAT: "saut"}


class OpponentProfile:
    def __init__(self) -> None:
        self.ledge = Counter()
        self.defense = Counter()
        self.pressured_frames = 0
        self._last_status = -1

    def observe(self, opp: Fighter, distance: float) -> None:
        if opp.status != self._last_status:
            if opp.status in LEDGE_OPTIONS:
                self.ledge[LEDGE_OPTIONS[opp.status]] += 1
            if distance < 30 and opp.status in DEFENSES:
                self.defense[DEFENSES[opp.status]] += 1
            self._last_status = opp.status
        if distance < 30:
            self.pressured_frames += 1

    def favorite_ledge_option(self) -> str | None:
        total = sum(self.ledge.values())
        if total < 3:
            return None
        option, count = self.ledge.most_common(1)[0]
        return option if count / total >= 0.4 else None

    def shield_rate(self) -> float:
        """Nombre de boucliers sortis par seconde passée sous pression."""
        seconds = max(1.0, self.pressured_frames / 60)
        return self.defense["bouclier"] / seconds

    def summary(self) -> str:
        parts = []
        fav = self.favorite_ledge_option()
        if fav:
            parts.append(f"rebord : {fav}")
        if self.shield_rate() > 0.5:
            parts.append("bouclier fréquent")
        return ", ".join(parts) or "rien de notable"
