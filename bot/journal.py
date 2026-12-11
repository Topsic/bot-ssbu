"""
Journal d'un match : tout ce qui s'y passe d'utile pour progresser, enregistré dans la base à la fin.

- chaque vie perdue (par le bot ou par toi) : où, à quel %, comment (remontée ratée, coupé hors
  de la scène, éjecté par un coup) et par quel coup ;
- chaque remontée du bot : son plan, ce qu'il a utilisé (saut, bloc, élytres, haut+B...), réussie ou non ;
- chaque coup lancé par le bot : touché ou raté ;
- chaque choix appris (contexte, option, récompense).

Au match suivant, la base relit tout ça : coups qui tuent, remontées qui ratent, habitudes par perso.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .telemetry import Fighter

RECENT_HIT = 120      # un coup reçu dans les 2 dernières secondes est celui qui a tué
RECOVERY_GRACE = 180  # mort dans les 3 s après une remontée commencée : c'est la remontée qui a raté


@dataclass
class Death:
    who: str            # "bot" ou "toi"
    tick: int
    percent: float
    x: float
    y: float
    cause: str          # "remontee_ratee", "coupe_hors_scene", "ejecte", "autodestruction"
    detail: str = ""    # statut du coup qui a tué, ou ce que faisait le bot


@dataclass
class Recovery:
    tick: int
    plan: str
    tools: List[str] = field(default_factory=list)
    ok: Optional[bool] = None
    char: int = 0


@dataclass
class MatchJournal:
    deaths: List[Death] = field(default_factory=list)
    recoveries: List[Recovery] = field(default_factory=list)
    moves: Dict[str, List[int]] = field(default_factory=dict)       # coup -> [lancés, touchés]
    trials: List[Tuple[str, str, float]] = field(default_factory=list)
    killers: Counter = field(default_factory=Counter)               # coups du bot qui ont pris une vie

    # suivi interne
    _prev_bot: Optional[Fighter] = None
    _prev_opp: Optional[Fighter] = None
    _bot_hit_at: int = -9999
    _bot_hit_by: int = 0
    _opp_hit_at: int = -9999
    _opp_hit_by: str = ""
    _recovering: Optional[Recovery] = None
    _offstage_at: int = -9999

    # -- appelé par le cerveau ----------------------------------------------
    def move_result(self, move: str, hit: bool, tick: int) -> None:
        launched_hit = self.moves.setdefault(move, [0, 0])
        launched_hit[0] += 1
        if hit:
            launched_hit[1] += 1
            self._opp_hit_at, self._opp_hit_by = tick, move

    def recovery_start(self, tick: int, plan: str, char: int) -> None:
        if self._recovering is None:
            self._recovering = Recovery(tick, plan, char=char)
            self.recoveries.append(self._recovering)

    def recovery_tool(self, name: str) -> None:
        r = self._recovering
        if r is not None and (not r.tools or r.tools[-1] != name):
            r.tools.append(name)

    def frame(self, tick: int, bot: Fighter, opp: Fighter, offstage: bool, doing: str) -> None:
        pb, po = self._prev_bot, self._prev_opp
        self._prev_bot, self._prev_opp = bot, opp
        if pb is None or po is None:
            return
        if bot.percent > pb.percent + 0.5:
            self._bot_hit_at, self._bot_hit_by = tick, opp.status
        if opp.percent > po.percent + 0.5 and tick - self._opp_hit_at > 30:
            self._opp_hit_at, self._opp_hit_by = tick, ""     # touché sans coup suivi (projection...)
        # la vie perdue d'abord : à la mort, il réapparaît « au sol », ce n'est pas une remontée réussie
        if bot.stocks < pb.stocks:
            self._bot_died(tick, pb, doing)
        if opp.stocks < po.stocks:
            self._opp_died(tick, po)
        if offstage:
            self._offstage_at = tick
        elif self._recovering is not None and (bot.grounded or bot.on_ledge) and bot.stocks == pb.stocks:
            self._recovering.ok = True
            self._recovering = None

    def _bot_died(self, tick: int, before: Fighter, doing: str) -> None:
        hit_recently = tick - self._bot_hit_at < RECENT_HIT
        r = self._recovering
        if r is not None and not hit_recently:
            cause, detail = "remontee_ratee", "+".join(r.tools) or r.plan
        elif tick - self._offstage_at < RECENT_HIT and hit_recently:
            cause, detail = "coupe_hors_scene", str(self._bot_hit_by)
        elif hit_recently:
            cause, detail = "ejecte", str(self._bot_hit_by)
        else:
            cause, detail = "autodestruction", doing
        if r is not None:
            r.ok = False
            self._recovering = None
        self.deaths.append(Death("bot", tick, before.percent, before.x, before.y, cause, detail))

    def _opp_died(self, tick: int, before: Fighter) -> None:
        by = self._opp_hit_by if tick - self._opp_hit_at < RECENT_HIT else ""
        if by:
            self.killers[by] += 1
        self.deaths.append(Death("toi", tick, before.percent, before.x, before.y,
                                 "ejecte" if by else "autodestruction", by))
