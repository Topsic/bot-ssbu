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


KB_DECAY = 0.051        # l'éjection ralentit de 0,051 unité par frame (règle d'Ultimate)
OPP_MAX_FALL = 1.7      # vitesse de chute d'un perso moyen
JUMP_PREP = {"short": 4, "full": 7}   # frames entre l'appui et l'aérien (saut court / complet, cf. actions.aerial)
AERIALS = ("nair", "fair", "bair", "uair", "dair")


def predict(opp: Fighter, frames: float, floor: float) -> Tuple[float, float]:
    """Position de l'adversaire dans `frames` frames.
    Éjecté (hitstun, culbute) : sa vitesse d'éjection ralentit à chaque frame pendant que la gravité
    le rattrape. Sinon : élan + gravité. Jamais sous le sol."""
    n = int(round(frames))
    if opp.grounded:
        return opp.x + opp.vx * frames, opp.y
    ground = floor if opp.y >= floor - 1 else -1e9
    if opp.in_hitstun or opp.status in S.TUMBLE:
        x, y, kx, ky, gy = opp.x, opp.y, opp.vx, opp.vy, 0.0
        for _ in range(n):
            mag = (kx * kx + ky * ky) ** 0.5
            if mag > KB_DECAY:
                k = (mag - KB_DECAY) / mag
                kx, ky = kx * k, ky * k
            else:
                kx = ky = 0.0
            gy = max(-OPP_MAX_FALL, gy - GRAVITY)
            x, y = x + kx, y + ky + gy
            if y <= ground:
                return x, ground
        return x, y
    vy, y = opp.vy, opp.y
    for _ in range(n):
        vy = max(-OPP_MAX_FALL, vy - GRAVITY)
        y += vy
    return opp.x + opp.vx * frames, max(ground, y)


def prep_frames(move: str, bot: Fighter, jump: Optional[str] = None, run: int = 0) -> int:
    """Frames avant que le coup commence vraiment (saut depuis le sol, course)."""
    if move in AERIALS and bot.grounded:
        return JUMP_PREP[jump or "short"]
    if move.startswith("dash"):
        return run
    return 0


def time_to_hit(book, bot: Fighter, move: str, jump: Optional[str] = None, run: int = 0) -> int:
    """Frames entre maintenant et la sortie de la hitbox."""
    return prep_frames(move, bot, jump, run) + int(reach_of(book, bot.kind, move).startup)


def bot_position(bot: Fighter, frames: int, phys=None, jump: Optional[str] = None,
                 drift: float = 0.0) -> Tuple[float, float]:
    """Où sera le bot dans `frames` frames : au sol, en l'air, ou après un saut depuis le sol."""
    g = phys.gravity if phys is not None else GRAVITY
    fall = phys.max_fall if phys is not None else OPP_MAX_FALL
    air = phys.air_speed if phys is not None else 1.0
    x, y, vy = bot.x, bot.y, bot.vy
    vx = bot.vx
    t = 0
    if bot.grounded and jump is None:
        return x, y
    if bot.grounded:
        t = 3                                   # accroupi avant le saut
        vy = (phys.fh_speed if phys is not None else 2.55) if jump == "full" else \
            (phys.sh_speed if phys is not None else 1.75)
    for _ in range(t, frames):
        vx += max(-0.06, min(0.06, drift * air - vx))
        vy = max(-fall, vy - g)
        x, y = x + vx, y + vy
    return x, y


def will_connect(book, bot: Fighter, opp: Fighter, move: str, direction: float, floor: float,
                 margin: float = 1.5, jump: Optional[str] = None, run: int = 0, phys=None,
                 drift: float = 0.0) -> bool:
    """Le coup `move` lancé maintenant (vers `direction`) touchera-t-il l'adversaire ?"""
    r = reach_of(book, bot.kind, move)
    t = time_to_hit(book, bot, move, jump, run)
    ox, oy = predict(opp, t, floor)
    if bot.grounded and move not in AERIALS:
        bx, by = bot.x + direction * r.forward, bot.y
    else:
        bx, by = bot_position(bot, t, phys, jump if bot.grounded else None, drift)
    rel = (ox - bx) * direction                     # > 0 : devant le bot
    if not (-r.back - BODY_HALF_WIDTH - margin <= rel <= r.front + BODY_HALF_WIDTH + margin):
        return False
    lo, hi = oy - by, oy - by + BODY_HEIGHT         # le corps de l'adversaire, relatif aux pieds du bot
    return hi >= r.down - margin and lo <= r.up + margin


def true_combo(book, bot: Fighter, opp: Fighter, move: str, jump: Optional[str] = None, run: int = 0,
               lag: float = 0.0) -> bool:
    """Le coup sort avant que l'adversaire puisse agir : il ne peut ni esquiver ni mettre son bouclier."""
    if not opp.in_hitstun:
        return False
    return lag + time_to_hit(book, bot, move, jump, run) <= opp.hitstun_left + 1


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
