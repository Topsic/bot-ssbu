"""
Est-ce que ce coup va toucher ? On le vérifie AVANT de le lancer.

Un coup ne sort pas tout de suite : un jab touche à la frame 3, un smash avant vers la frame 15.
Pendant ce temps l'adversaire bouge. On prédit donc où il sera quand la hitbox sortira, et on vérifie
que ce point tombe dans la portée du coup (devant, derrière, en haut, en bas).

La portée et le démarrage viennent de ce que le bot a MESURÉ sur son propre perso (AttackBook),
sinon de valeurs moyennes. Ensuite, chaque coup lancé est noté « touché » ou « raté » : le bot
préfère les coups qui touchent vraiment contre toi.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from . import constants as S
from .telemetry import Fighter

# coup -> état du jeu qu'il produit (pour retrouver sa portée mesurée)
MOVE_STATUS: Dict[str, int] = {
    "jab": S.ATTACK, "ftilt": S.ATTACK_S3, "dtilt": S.ATTACK_LW3, "utilt": S.ATTACK_HI3,
    "fsmash": S.ATTACK_S4, "usmash": S.ATTACK_HI4, "dsmash": S.ATTACK_LW4, "dash_attack": S.ATTACK_DASH,
    "grab": S.CATCH, "dash_grab": S.CATCH_DASH,
    "nair": S.ATTACK_AIR, "fair": S.ATTACK_AIR, "bair": S.ATTACK_AIR, "uair": S.ATTACK_AIR, "dair": S.ATTACK_AIR,
}


@dataclass(frozen=True)
class Reach:
    startup: float      # frame où la hitbox sort
    front: float
    back: float
    up: float           # au-dessus des pieds du bot
    down: float         # sous les pieds (négatif = plus bas que lui)
    forward: float = 0.0  # distance parcourue par le bot pendant le démarrage (attaque en course...)


# valeurs moyennes d'un perso de taille moyenne (remplacées par les mesures dès qu'il les a)
DEFAULT: Dict[str, Reach] = {
    "jab": Reach(3, 12, 0, 13, -2),
    "ftilt": Reach(7, 16, 0, 13, -2),
    "dtilt": Reach(6, 17, 0, 6, -3),
    "utilt": Reach(6, 9, 9, 24, 0),
    "fsmash": Reach(15, 21, 0, 14, -2),
    "usmash": Reach(12, 9, 9, 27, 0),
    "dsmash": Reach(6, 16, 16, 7, -3),
    "dash_attack": Reach(8, 15, 0, 12, -2, forward=10),
    "grab": Reach(7, 11, 0, 12, -1),
    "dash_grab": Reach(9, 13, 0, 12, -1, forward=12),
    "nair": Reach(5, 12, 12, 13, -8),
    "fair": Reach(8, 15, 0, 13, -6),
    "bair": Reach(7, 0, 15, 12, -6),
    "uair": Reach(5, 9, 9, 22, 4),
    "dair": Reach(8, 7, 7, 2, -16),
}

BODY_HEIGHT = 13.0      # hauteur moyenne d'un corps
BODY_HALF_WIDTH = 4.0   # demi-largeur : on peut toucher le bord du corps, pas seulement le centre
GRAVITY = 0.09


def reach_of(book, kind: int, move: str) -> Reach:
    """Portée mesurée sur ce perso si on l'a vue, sinon la valeur moyenne."""
    base = DEFAULT[move]
    status = MOVE_STATUS.get(move)
    info = book.get(kind, status) if (book is not None and status is not None) else None
    if info is None or info.seen < 2 or move in ("fair", "bair", "uair", "dair"):
        # les 5 aériens partagent un seul état de jeu : leur mesure mélangée ne dit pas lequel porte où
        return base
    return Reach(info.startup, info.front, info.back if base.back else 0.0, info.up, info.down, base.forward)


def predict(opp: Fighter, frames: float, floor: float) -> Tuple[float, float]:
    """Position de l'adversaire dans `frames` frames (élan + gravité, sans passer sous le sol)."""
    x = opp.x + opp.vx * frames
    if opp.grounded:
        return x, opp.y
    y = opp.y + opp.vy * frames - 0.5 * GRAVITY * frames * frames
    return x, max(floor if opp.y >= floor - 1 else -1e9, y)


def will_connect(book, bot: Fighter, opp: Fighter, move: str, direction: float, floor: float,
                 margin: float = 1.5) -> bool:
    """Le coup `move` lancé maintenant (vers `direction`) touchera-t-il l'adversaire ?"""
    r = reach_of(book, bot.kind, move)
    ox, oy = predict(opp, r.startup, floor)
    bx = bot.x + direction * r.forward
    by = bot.y
    if not bot.grounded:
        by = bot.y + bot.vy * r.startup - 0.5 * GRAVITY * r.startup * r.startup
        bx += bot.vx * r.startup
    rel = (ox - bx) * direction                     # > 0 : devant le bot
    if not (-r.back - BODY_HALF_WIDTH - margin <= rel <= r.front + BODY_HALF_WIDTH + margin):
        return False
    lo, hi = oy - by, oy - by + BODY_HEIGHT         # le corps de l'adversaire, relatif aux pieds du bot
    return hi >= r.down - margin and lo <= r.up + margin


def best_spacing(book, kind: int, move: str) -> float:
    """Distance idéale pour lancer ce coup : au bout de sa portée (plus sûr que collé)."""
    r = reach_of(book, kind, move)
    return max(4.0, r.front + r.forward - 3.0)


class HitTracker:
    """Note chaque coup lancé : a-t-il touché ? (dégâts, ou adversaire saisi / en hitstun)"""

    WINDOW = 14     # frames après la sortie de la hitbox

    def __init__(self) -> None:
        self.pending: Optional[Tuple[str, int, float, int]] = None   # coup, frame limite, %, perso adverse

    def launched(self, move: str, tick: int, opp: Fighter, startup: float) -> None:
        self.pending = (move, tick + int(startup) + self.WINDOW, opp.percent, opp.kind)

    def update(self, tick: int, opp: Fighter, learner) -> Optional[Tuple[str, bool]]:
        if self.pending is None:
            return None
        move, deadline, pct, kind = self.pending
        hit = opp.percent > pct + 0.5 or opp.status in S.CAPTURED
        if hit or tick >= deadline:
            self.pending = None
            if learner is not None:
                learner._update(f"touche|k{kind}", move, 1.0 if hit else -1.0)
            return move, hit
        return None
