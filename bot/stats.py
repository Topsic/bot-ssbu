"""
Statistiques de match et bilan de fin de combat (avec conseils pour progresser).
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import constants as S
from .characters import profile
from .telemetry import GameState

LEDGE = {S.CLIFF_CLIMB: "remontée normale", S.CLIFF_JUMP1: "saut", S.CLIFF_ESCAPE: "roulade",
         S.CLIFF_ATTACK: "attaque"}


@dataclass
class SideStats:
    damage_dealt: float = 0.0
    stocks_lost: int = 0
    techs: int = 0
    missed_techs: int = 0
    rolls: int = 0
    spot_dodges: int = 0
    shields: int = 0
    air_dodges: int = 0
    grabs: int = 0
    ledge: Counter = field(default_factory=Counter)


@dataclass
class MatchStats:
    frames: int = 0
    bot: SideStats = field(default_factory=SideStats)
    you: SideStats = field(default_factory=SideStats)
    bot_char: str = "?"
    your_char: str = "?"
    _prev: Optional[GameState] = None
    finished: bool = False
    winner: str = ""
    start_stocks: int = 0
    _last_death: dict = field(default_factory=dict)

    def _death(self, side: SideStats, key: str) -> None:
        """Une vie perdue. Deux signaux pour la même mort (passage à l'état « mort » puis vies en
        baisse) ne comptent qu'une fois : 2,5 s minimum entre deux morts du même joueur."""
        if self.frames - self._last_death.get(key, -10_000) < 150:
            return
        self._last_death[key] = self.frames
        side.stocks_lost += 1

    def observe(self, s: GameState) -> None:
        if not s.in_match:
            return
        prev = self._prev
        self._prev = s
        self.frames += 1
        self.bot_char = profile(s.bot.kind).name
        self.your_char = profile(s.opp.kind).name
        if self.frames < 120:
            self.start_stocks = max(self.start_stocks, s.bot.stocks, s.opp.stocks)
        if prev is None:
            return
        for key, side, cur, old, other, other_old in (("bot", self.bot, s.bot, prev.bot, s.opp, prev.opp),
                                                      ("toi", self.you, s.opp, prev.opp, s.bot, prev.bot)):
            side.damage_dealt += max(0.0, other.percent - other_old.percent)
            # une mort : ses vies baissent, OU il passe à l'état « mort ». Le plugin ne relit pas les
            # vies après « GAME! » : la dernière vie ne se voit que par l'état.
            if cur.stocks < old.stocks or (cur.status == S.DEAD and old.status != S.DEAD):
                self._death(side, key)
            if cur.status == old.status:
                continue
            st = cur.status
            if st in (S.PASSIVE, S.PASSIVE_FB, S.PASSIVE_WALL):
                side.techs += 1
            elif st == S.DOWN and old.status in S.HIT:
                side.missed_techs += 1
            elif st in (S.ESCAPE_F, S.ESCAPE_B):
                side.rolls += 1
            elif st == S.ESCAPE:
                side.spot_dodges += 1
            elif st == S.GUARD_ON:
                side.shields += 1
            elif st in (S.ESCAPE_AIR, S.ESCAPE_AIR_SLIDE):
                side.air_dodges += 1
            elif st in (S.CATCH, S.CATCH_DASH, S.CATCH_TURN):
                side.grabs += 1
            if st in LEDGE:
                side.ledge[LEDGE[st]] += 1
        if not self.finished:
            out_bot = s.bot.stocks == 0 or (self.start_stocks and self.bot.stocks_lost >= self.start_stocks)
            out_you = s.opp.stocks == 0 or (self.start_stocks and self.you.stocks_lost >= self.start_stocks)
            if out_bot or out_you:
                self.finished = True
                self.winner = "bot" if out_you and not out_bot else ("toi" if out_bot and not out_you
                                                                     else self._likely_winner())

    def looks_over(self) -> bool:
        """Le match a l'air fini : une dernière vie est tombée (même si le jeu n'a plus rien envoyé)."""
        if self.finished:
            return True
        p = self._prev
        if p is None or not self.start_stocks:
            return False
        for side, f in ((self.bot, p.bot), (self.you, p.opp)):
            last_life = self.start_stocks - side.stocks_lost <= 1 or f.stocks <= 1
            if last_life and (f.status == S.DEAD or abs(f.x) > 200 or f.y < -100 or f.y > 185):
                return True
        return False

    def finish(self) -> None:
        """Fin du match vue par le runner (plus de frames) : la dernière mort, si on l'a ratée."""
        if self.finished or self._prev is None:
            return
        p = self._prev
        for key, side, f in (("bot", self.bot, p.bot), ("toi", self.you, p.opp)):
            gone = f.status == S.DEAD or abs(f.x) > 200 or f.y < -100 or f.y > 185
            if gone and self.frames - self._last_death.get(key, -10_000) >= 150:
                self._death(side, key)
        if self.start_stocks:
            out_bot = self.bot.stocks_lost >= self.start_stocks
            out_you = self.you.stocks_lost >= self.start_stocks
            if out_bot != out_you:
                self.finished = True
                self.winner = "bot" if out_you else "toi"

    # ------------------------------------------------------------ bilan
    def tips(self) -> List[str]:
        y = self.you
        out = []
        total_ledge = sum(y.ledge.values())
        if total_ledge >= 3:
            opt, n = y.ledge.most_common(1)[0]
            if n / total_ledge >= 0.5:
                out.append(f"Au rebord, tu choisis « {opt} » {n / total_ledge:.0%} du temps : "
                           "varie (attends, lâche le rebord, saute...) sinon tu te fais lire.")
        if y.missed_techs + y.techs >= 3 and y.missed_techs > y.techs:
            out.append(f"Tu as raté {y.missed_techs} techs sur {y.missed_techs + y.techs} : appuie sur "
                       "bouclier juste AVANT de toucher le sol.")
        minutes = max(1.0, self.frames / 3600)
        if y.rolls / minutes > 6:
            out.append(f"{y.rolls} roulades : c'est très punissable, préfère l'esquive sur place "
                       "ou le saut.")
        if y.shields / minutes > 15:
            out.append("Tu restes beaucoup en bouclier : contre une chope, saute ou esquive.")
        if y.air_dodges / minutes > 8:
            out.append("Beaucoup d'esquives aériennes : l'atterrissage derrière est long et punissable.")
        if not out:
            out.append("Rien de flagrant : continue comme ça, ou monte la difficulté !")
        return out

    def _likely_winner(self) -> str:
        """Le jeu n'a pas montré la dernière vie tomber (fin par le temps, abandon...) : on compare."""
        if self.bot.stocks_lost != self.you.stocks_lost:
            return "bot" if self.you.stocks_lost > self.bot.stocks_lost else "toi"
        if self._prev is not None and abs(self._prev.bot.percent - self._prev.opp.percent) >= 1:
            return "bot" if self._prev.opp.percent > self._prev.bot.percent else "toi"
        return "égalité"

    def score(self) -> str:
        """Vies restantes de chacun, comme à l'écran : « bot 2 - 0 toi »."""
        if not self.start_stocks:
            return f"vies perdues : bot {self.bot.stocks_lost} - {self.you.stocks_lost} toi"
        left = lambda side: max(0, self.start_stocks - side.stocks_lost)   # noqa: E731
        return f"vies restantes : bot {left(self.bot)} - {left(self.you)} toi"

    def report(self) -> str:
        b, y = self.bot, self.you
        minutes, seconds = divmod(int(self.frames / 60), 60)
        lines = [
            f"Bilan du match ({minutes}:{seconds:02d}) - toi : {self.your_char}  vs  bot : {self.bot_char}",
            f"Vainqueur : {self.winner or self._likely_winner()}  ({self.score()})",
            "",
            f"{'':22}{'Toi':>8}{'Bot':>8}",
            f"{'Dégâts infligés':22}{y.damage_dealt:8.0f}{b.damage_dealt:8.0f}",
            f"{'Vies perdues':22}{y.stocks_lost:8d}{b.stocks_lost:8d}",
            f"{'Techs réussis':22}{y.techs:8d}{b.techs:8d}",
            f"{'Techs ratés':22}{y.missed_techs:8d}{b.missed_techs:8d}",
            f"{'Chopes':22}{y.grabs:8d}{b.grabs:8d}",
            f"{'Roulades':22}{y.rolls:8d}{b.rolls:8d}",
            f"{'Boucliers':22}{y.shields:8d}{b.shields:8d}",
            "",
            "Conseils :",
        ]
        lines += [f"  - {t}" for t in self.tips()]
        return "\n".join(lines)

    def save(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / time.strftime("match_%Y-%m-%d_%H-%M-%S.txt")
        path.write_text(self.report(), encoding="utf-8")
        return path
