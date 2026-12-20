"""
Physique de chaque perso, mesurée en jouant, et planification de la remontée par simulation.

Pourquoi : une remontée devinée avec une « portée moyenne » tue. Un Ganondorf et un Pit n'ont pas la
même gravité, la même vitesse en l'air ni le même haut+B. Le bot mesure donc SON perso pendant qu'il
joue (gravité, vitesse de chute, vitesse en l'air, hauteur du double saut, ce que son haut+B fait
vraiment) et garde ces mesures d'un match à l'autre. Avant de les avoir, il part d'estimations
prudentes selon la qualité de remontée connue du perso.

Le planificateur simule frame par frame toutes les façons de remonter (dériver, double saut maintenant
ou plus tard, spécial côté, haut+B maintenant ou plus tard) et répond à deux questions :
  - « Est-ce que je peux encore revenir ? » (avant d'aller chercher l'adversaire hors de la scène)
  - « Qu'est-ce que je dois faire MAINTENANT ? » (le dernier moment sûr pour utiliser chaque ressource :
    attendre garde les options et rend la remontée moins prévisible, attendre trop tue).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

from . import constants as S
from .characters import profile
from .telemetry import Fighter

DEATH_DEPTH = 130.0      # sous le sol, on considère que la zone de mort est proche (prudent)
COMFORT_DEPTH = 70.0     # profondeur qu'on s'autorise quand on a le choix
HORIZON = 200            # frames simulées au maximum
GRAB_OUT = 14.0          # le rebord s'attrape jusqu'à cette distance à l'extérieur du bord...
GRAB_IN = 3.0            # ...et un peu au-dessus de la scène
GRAB_LOW = 24.0          # le corps peut être jusqu'à cette hauteur sous le sol pour s'accrocher
GRAB_HIGH = 4.0          # ...et jusqu'à cette hauteur au-dessus

FREE_AIR = frozenset({S.JUMP, S.JUMP_AERIAL, S.FALL, S.FALL_AERIAL})


@dataclass
class CharPhysics:
    """Ce qu'on sait de la physique d'un perso. Les valeurs sont en unités du jeu par frame."""
    gravity: float = 0.09
    max_fall: float = 1.6
    air_speed: float = 1.0
    air_accel: float = 0.06
    dj_speed: float = 2.5        # vitesse verticale au début du double saut
    sh_speed: float = 1.75       # vitesse au début d'un saut court depuis le sol
    fh_speed: float = 2.55       # ...et d'un saut complet
    up_b_rise: float = 50.0      # hauteur gagnée par le haut+B
    up_b_dx: float = 22.0        # distance horizontale du haut+B
    up_b_frames: int = 32        # durée de la montée
    side_b_dx: float = 40.0
    side_b_frames: int = 22
    samples: int = 0             # nombre de mesures déjà intégrées (0 = estimations a priori)
    up_b_n: int = 0              # haut+B complets mesurés (le 1er remplace l'estimation a priori)

    @classmethod
    def prior(cls, kind: int) -> "CharPhysics":
        """Estimation prudente avant toute mesure, d'après la qualité de remontée connue du perso."""
        rec = profile(kind).recovery
        p = cls()
        p.up_b_rise *= rec
        p.up_b_dx *= rec
        return p

    def to_dict(self) -> Dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict) -> "CharPhysics":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def _ema(old: float, new: float, w: float) -> float:
    return old + w * (new - old)


class PhysicsTracker:
    """Mesure la physique des persos à chaque frame (le sien et celui de l'adversaire : who = 0 / 1),
    sans rien demander au joueur."""

    def __init__(self, store: Optional[Dict[int, Dict]] = None) -> None:
        self.chars: Dict[int, CharPhysics] = {}
        for kind, d in (store or {}).items():
            try:
                self.chars[int(kind)] = CharPhysics.from_dict(d)
            except TypeError:
                pass
        self._prevs: Dict[int, Fighter] = {}
        self._up_bs: Dict[int, Dict] = {}       # haut+B en cours de mesure, par joueur

    def get(self, kind: int) -> CharPhysics:
        if kind not in self.chars:
            self.chars[kind] = CharPhysics.prior(kind)
        return self.chars[kind]

    def export(self) -> Dict[int, Dict]:
        return {k: p.to_dict() for k, p in self.chars.items() if p.samples > 0}

    def observe(self, f: Fighter, who: int = 0) -> None:
        prev = self._prevs.get(who)
        self._prevs[who] = f
        p = self.get(f.kind)
        self._watch_up_b(f, prev, p, who)
        # saut depuis le sol : saut court ou complet selon la vitesse de départ
        if prev is not None and f.status == S.JUMP and prev.status != S.JUMP and f.vy > 0.8:
            if f.vy > (p.sh_speed + p.fh_speed) / 2:
                p.fh_speed = _ema(p.fh_speed, f.vy, 0.3)
            else:
                p.sh_speed = _ema(p.sh_speed, f.vy, 0.3)
            p.samples += 1
        if prev is None or prev.kind != f.kind or f.grounded or prev.grounded or f.in_hitstun:
            return
        if f.status not in FREE_AIR or prev.status not in FREE_AIR:
            return
        dvy = prev.vy - f.vy
        # gravité : la vitesse verticale baisse d'autant à chaque frame, tant qu'on n'a pas atteint
        # la vitesse de chute maximale (et hors fast fall, qui fait un saut brutal)
        if 0.02 < dvy < 0.3 and f.vy > -p.max_fall * 0.95 and f.status == prev.status:
            p.gravity = _ema(p.gravity, dvy, 0.1)
            p.samples += 1
        # vitesse de chute max : la vitesse se stabilise (on ignore le fast fall, plus rapide)
        if abs(dvy) < 0.004 and f.vy < -0.6 and -f.vy < p.max_fall * 1.3:
            p.max_fall = _ema(p.max_fall, -f.vy, 0.2)
            p.samples += 1
        # vitesse en l'air : le plateau atteint en dérivant
        if abs(abs(f.vx) - abs(prev.vx)) < 0.004 and 0.4 < abs(f.vx) < 2.5:
            if abs(f.vx) > p.air_speed * 0.9:
                p.air_speed = _ema(p.air_speed, abs(f.vx), 0.15)
                p.samples += 1
        # double saut : la vitesse de départ
        if f.status == S.JUMP_AERIAL and prev.status != S.JUMP_AERIAL and f.vy > 0.8:
            p.dj_speed = _ema(p.dj_speed, f.vy, 0.4)
            p.samples += 1

    def _watch_up_b(self, f: Fighter, prev: Optional[Fighter], p: CharPhysics, who: int = 0) -> None:
        if f.status == S.SPECIAL_HI and (prev is None or prev.status != S.SPECIAL_HI) and not f.grounded:
            self._up_bs[who] = {"x": f.x, "y": f.y, "peak": f.y, "dx": 0.0, "t": 0, "peak_t": 0}
            return
        m = self._up_bs.get(who)
        if m is None:
            return
        m["t"] += 1
        if f.y > m["peak"]:
            m["peak"], m["peak_t"] = f.y, m["t"]
        m["dx"] = max(m["dx"], abs(f.x - m["x"]))
        cut = f.on_ledge or f.grounded or f.in_hitstun or f.status in S.LEDGE
        finished = m["t"] > 8 and (f.vy < -0.3 or f.status == S.FALL_SPECIAL)
        if cut or m["t"] > 150:
            # coupé par le rebord ou le sol : la montée a été au moins celle-là
            rise = m["peak"] - m["y"]
            if rise > p.up_b_rise and not f.in_hitstun:
                p.up_b_rise = _ema(p.up_b_rise, rise, 0.5)
            self._up_bs.pop(who, None)
        elif finished:
            rise = m["peak"] - m["y"]
            if rise > 3:
                w = 1.0 if p.up_b_n == 0 else 0.4
                p.up_b_rise = _ema(p.up_b_rise, rise, w)
                p.up_b_dx = _ema(p.up_b_dx, m["dx"], w)
                p.up_b_frames = int(round(_ema(p.up_b_frames, max(6, m["peak_t"]), w)))
                p.up_b_n += 1
                p.samples += 1
            self._up_bs.pop(who, None)


# --------------------------------------------------------------------- simulation
@dataclass
class Plan:
    """Une façon de remonter : à quelle frame utiliser chaque ressource (None = pas utilisée)."""
    dj: Optional[int] = None
    side_b: Optional[int] = None
    up_b: Optional[int] = None
    ok: bool = False
    frames: int = 0               # frames avant d'être en sécurité
    via: str = ""                 # "rebord" ou "scène"

    def first(self) -> Optional[Tuple[int, str]]:
        uses = [(t, n) for t, n in ((self.dj, "dj"), (self.side_b, "side_b"), (self.up_b, "up_b")) if t is not None]
        return min(uses) if uses else None


@dataclass
class Body:
    x: float
    y: float
    vx: float
    vy: float
    jumps: int
    up_b: bool
    side_b: bool


def simulate(body: Body, plan: Plan, p: CharPhysics, ledge_x: float, floor: float, side: float,
             goal: str = "any", depth: float = DEATH_DEPTH) -> Plan:
    """Joue le plan frame par frame. side : +1 si le bord visé est à droite (on revient vers la gauche)."""
    toward = -side
    x, y, vx, vy = body.x, body.y, body.vx, body.vy
    helpless = False
    move: Optional[Tuple[str, int, float, float, int]] = None   # (nom, frames restantes, dx/f, dy/f, total)
    used = {"dj": False, "side_b": False, "up_b": False}
    for t in range(HORIZON):
        if move is None:
            if plan.dj == t and body.jumps > 0 and not used["dj"]:
                used["dj"] = True
                vy = p.dj_speed
            if plan.side_b == t and body.side_b and not used["side_b"]:
                used["side_b"] = True
                move = ("side_b", p.side_b_frames, toward * p.side_b_dx / p.side_b_frames, 0.0, p.side_b_frames)
            if plan.up_b == t and body.up_b and not used["up_b"] and move is None:
                used["up_b"] = True
                n = max(1, p.up_b_frames)
                move = ("up_b", n, toward * p.up_b_dx / n, p.up_b_rise / n, n)
        if move is not None:
            name, left, mdx, mdy, total = move
            x += mdx
            y += mdy
            vx, vy = mdx * 0.3, 0.0
            left -= 1
            move = None if left <= 0 else (name, left, mdx, mdy, total)
            if move is None and name == "up_b":
                helpless = True
            if move is None and name == "side_b":
                vy = 0.0
            reach_during = name == "up_b"
        else:
            reach_during = False
            # dérive vers la scène, gravité
            target_vx = toward * p.air_speed * (0.7 if helpless else 1.0)
            if vx < target_vx:
                vx = min(target_vx, vx + p.air_accel)
            elif vx > target_vx:
                vx = max(target_vx, vx - p.air_accel)
            vy = max(-p.max_fall, vy - p.gravity)
            x += vx
            y += vy
        # sur la scène : on se pose
        over = (x - ledge_x) * side < -GRAB_IN
        if over and y <= floor + 1 and y >= floor - 6 and (vy <= 0 or reach_during):
            if goal in ("any", "haut"):
                return Plan(plan.dj, plan.side_b, plan.up_b, True, t, "scène")
        if over and y > floor and goal == "haut" and t > 0 and vy <= 0 and not reach_during:
            pass   # encore au-dessus de la scène : il va se poser
        # au rebord : accroché (en chute, ou pendant la montée du haut+B pour la plupart des persos)
        out = (x - ledge_x) * side
        if goal != "haut" and -GRAB_IN <= out <= GRAB_OUT and floor - GRAB_LOW <= y <= floor + GRAB_HIGH \
                and (vy <= 0 or reach_during):
            return Plan(plan.dj, plan.side_b, plan.up_b, True, t, "rebord")
        if y < floor - depth:
            break
        if move is None and over and y < floor - 6:
            break      # passé sous la scène : il va se cogner dessous (et mourir)
    return Plan(plan.dj, plan.side_b, plan.up_b, False, HORIZON, "")


def _candidates(body: Body, step: int = 4, span: int = 64) -> List[Plan]:
    """Toutes les remontées envisagées, de celle qui attend le plus à celle qui agit tout de suite."""
    times = list(range(0, span, step))
    plans: List[Plan] = [Plan()]
    for dj in [None] + (times if body.jumps > 0 else []):
        if dj is not None:
            plans.append(Plan(dj=dj))
        if body.up_b:
            after = dj + 8 if dj is not None else 0
            for ub in range(after, span + 40, step):
                plans.append(Plan(dj=dj, up_b=ub))
        if body.side_b:
            for sb in times:
                if dj is not None and sb < dj:
                    continue
                plans.append(Plan(dj=dj, side_b=sb))
                if body.up_b:
                    plans.append(Plan(dj=dj, side_b=sb, up_b=sb + 24))

    def first(pl: Plan) -> int:
        f = pl.first()
        return f[0] if f else HORIZON
    plans.sort(key=first, reverse=True)
    return plans


@dataclass
class Advice:
    """La réponse du planificateur pour cette frame."""
    act: Optional[str]          # "dj", "up_b", "side_b" ou None (dériver vers la scène)
    safe: bool                  # il existe au moins une façon de revenir
    slack: int                  # frames qu'on peut encore attendre avant d'utiliser la 1re ressource
    plan: Optional[Plan] = None


def advise(body: Body, p: CharPhysics, ledge_x: float, floor: float, side: float,
           goal: str = "any", margin: int = 4) -> Advice:
    """Le dernier moment sûr : on garde ses ressources tant que la remontée reste assurée,
    à `margin` frames près (marge d'erreur du modèle)."""
    cands = _candidates(body)
    best: Optional[Plan] = None
    # d'abord sans descendre trop bas (la zone de mort varie selon la map), puis en dernier recours
    tries = [(g, d) for d in (COMFORT_DEPTH, DEATH_DEPTH) for g in ([goal, "any"] if goal != "any" else ["any"])]
    for g, depth in tries:
        for c in cands:               # triées : la 1re qui marche est celle qui attend le plus
            r = simulate(body, c, p, ledge_x, floor, side, g, depth)
            if r.ok:
                best = r
                break
        if best is not None:
            break
    if best is None:
        # aucune remontée simulée ne passe : on donne tout, tout de suite (le modèle peut se tromper)
        if body.jumps > 0:
            return Advice("dj", False, 0)
        if body.side_b and abs(body.x - ledge_x) > 40:
            return Advice("side_b", False, 0)
        if body.up_b:
            return Advice("up_b", False, 0)
        return Advice(None, False, 0)
    first = best.first()
    if first is None:
        return Advice(None, True, HORIZON, best)
    t, name = first
    slack = t - margin
    return Advice(name if slack <= 0 else None, True, slack, best)


def body_of(f: Fighter, side_b_ok: bool) -> Body:
    return Body(f.x, f.y, f.vx, f.vy, f.jumps_left, f.up_b_available, side_b_ok)


def can_return(f: Fighter, p: CharPhysics, ledge_x: float, floor: float, side: float, side_b_ok: bool,
               margin: int = 6, after: int = 0, drift: float = 0.0) -> bool:
    """Le bot pourra-t-il revenir s'il passe encore `after` frames à dériver (drift : -1/0/+1) ?
    Il faut une remontée qui laisse au moins `margin` frames de marge."""
    b = body_of(f, side_b_ok)
    for _ in range(after):
        b.vx = drift * p.air_speed
        b.vy = max(-p.max_fall, b.vy - p.gravity)
        b.x += b.vx
        b.y += b.vy
    adv = advise(b, p, ledge_x, floor, side, margin=margin)
    return adv.safe and adv.slack >= 0
