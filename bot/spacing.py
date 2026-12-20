"""
Espacement au neutre : où se placer par rapport à l'adversaire.

Chaque perso a une « zone de menace » : la distance à laquelle il peut toucher vite, avec un coup
au sol rapide (épée comprise) ou une attaque en course. Rester dedans sans rien faire, c'est se faire
toucher. Le bon endroit, c'est juste à l'extérieur : assez près pour couper son approche ou punir son
coup dans le vide, assez loin pour qu'il ne puisse rien lancer de sûr.

Les portées viennent de ce que le bot a mesuré sur ce perso (AttackBook), sinon de valeurs moyennes.
"""

from __future__ import annotations

from typing import Optional

from . import hitcheck as hc
from .telemetry import Fighter

BODY_HALF = 4.0          # le coup touche le bord du corps du bot, pas son centre
BAND = 12.0              # largeur de la zone où l'on joue « à la limite »
QUICK = ("jab", "ftilt", "dtilt")


def threat_zone(book, kind: int, reaction: int = 0) -> float:
    """Distance (centre à centre) en dessous de laquelle l'adversaire peut toucher le bot très vite.

    reaction : frames de retard du bot. Plus il réagit tard, plus une attaque en course est dangereuse
    de loin (il ne la voit partir qu'après coup)."""
    poke = book.poke_range(kind) if book is not None else None
    quick = max(hc.reach_of(book, kind, m).front for m in QUICK)
    dash = hc.reach_of(book, kind, "dash_attack")
    # une attaque en course n'est un danger que si le bot ne peut pas réagir à temps
    dash_zone = dash.front + dash.forward if reaction >= dash.startup - 2 else 0.0
    return max(poke or 0.0, quick, dash_zone) + BODY_HALF


def own_reach(book, kind: int) -> float:
    """Portée de ses propres coups rapides au sol."""
    return max(hc.reach_of(book, kind, m).front for m in QUICK) + BODY_HALF


def closing_speed(bot: Fighter, opp: Fighter) -> float:
    """À quelle vitesse l'adversaire se rapproche du bot (> 0 : il vient vers lui)."""
    d = 1.0 if opp.x >= bot.x else -1.0
    return -d * (opp.vx - bot.vx)


def frames_until_inside(bot: Fighter, opp: Fighter, zone: float) -> Optional[float]:
    """Dans combien de frames l'adversaire entre dans la zone (None : il ne vient pas)."""
    gap = abs(opp.x - bot.x) - zone
    if gap <= 0:
        return 0.0
    v = closing_speed(bot, opp)
    return gap / v if v > 0.2 else None
