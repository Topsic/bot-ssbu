"""
Base de données du bot (SQLite, un seul fichier : %APPDATA%\\BotSSBU\\bot.db).

Tout ce que le bot apprend s'y accumule, match après match : plus il joue, plus il est fort.
- options   : valeur apprise de chaque choix stratégique (approche, remontée, piège au rebord...)
- attaques  : démarrage et portée de chaque attaque de chaque perso, vue en combat
- habitudes : tes options au rebord et en défense, gardées d'une session à l'autre
- matchs    : historique complet (persos, vainqueur, dégâts, bilan) pour suivre la progression

SQLite est inclus dans Python : rien à installer. Les anciens fichiers JSON sont importés au 1er lancement.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .attackbook import AttackBook, AttackInfo
from .learner import OptionLearner

SCHEMA = """
CREATE TABLE IF NOT EXISTS options (
    context TEXT NOT NULL, option TEXT NOT NULL, q REAL NOT NULL, n INTEGER NOT NULL,
    PRIMARY KEY (context, option));
CREATE TABLE IF NOT EXISTS attaques (
    cle TEXT PRIMARY KEY, startup REAL, front REAL, back REAL, up REAL, down REAL,
    damage REAL, seen INTEGER);
CREATE TABLE IF NOT EXISTS habitudes (
    categorie TEXT NOT NULL, option TEXT NOT NULL, total INTEGER NOT NULL,
    PRIMARY KEY (categorie, option));
CREATE TABLE IF NOT EXISTS matchs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, perso_bot TEXT, ton_perso TEXT, vainqueur TEXT,
    duree_s INTEGER, degats_toi REAL, degats_bot REAL, vies_perdues_toi INTEGER,
    vies_perdues_bot INTEGER, niveau TEXT, bilan TEXT);
"""

# On garde l'historique des habitudes, mais en pondérant le récent : au chargement, les compteurs
# sont ramenés à ce total au plus, pour que le bot s'adapte si tu changes de façon de jouer.
HABIT_MEMORY = 30


class BotDatabase:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _write(self, sql: str, rows) -> None:
        with self._lock:
            self._db.executemany(sql, rows)
            self._db.commit()

    def _read(self, sql: str, args: Tuple = ()) -> List[Tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # ------------------------------------------------------------ apprentissage
    def load_learner(self) -> OptionLearner:
        learner = OptionLearner()
        for ctx, opt, q, n in self._read("SELECT context, option, q, n FROM options"):
            learner.q.setdefault(ctx, {})[opt] = q
            learner.n.setdefault(ctx, {})[opt] = n
        return learner

    def save_learner(self, learner: OptionLearner) -> None:
        rows = [(ctx, opt, q, learner.n.get(ctx, {}).get(opt, 0))
                for ctx, qs in learner.q.items() for opt, q in qs.items()]
        self._write("INSERT OR REPLACE INTO options VALUES (?, ?, ?, ?)", rows)

    # ------------------------------------------------------------ attaques
    def load_attacks(self) -> AttackBook:
        book = AttackBook()
        for row in self._read("SELECT cle, startup, front, back, up, down, damage, seen FROM attaques"):
            book.attacks[row[0]] = AttackInfo(*row[1:])
        return book

    def save_attacks(self, book: AttackBook) -> None:
        rows = [(k, a.startup, a.front, a.back, a.up, a.down, a.damage, a.seen) for k, a in book.attacks.items()]
        self._write("INSERT OR REPLACE INTO attaques VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)

    # ------------------------------------------------------------ habitudes
    def load_habits(self) -> Dict[str, Counter]:
        out: Dict[str, Counter] = {"rebord": Counter(), "defense": Counter()}
        for cat, opt, total in self._read("SELECT categorie, option, total FROM habitudes"):
            out.setdefault(cat, Counter())[opt] = total
        for cat, counter in out.items():
            s = sum(counter.values())
            if s > HABIT_MEMORY:
                for k in counter:
                    counter[k] = max(1, round(counter[k] * HABIT_MEMORY / s))
        return out

    def add_habits(self, category: str, counts: Counter) -> None:
        rows = [(category, opt, n, n) for opt, n in counts.items() if n > 0]
        self._write("INSERT INTO habitudes VALUES (?, ?, ?) ON CONFLICT(categorie, option) "
                    "DO UPDATE SET total = total + ?", rows)

    # ------------------------------------------------------------ matchs
    def add_match(self, stats, report: str, level: str) -> None:
        winner = stats.winner or stats._likely_winner()
        self._write("INSERT INTO matchs (date, perso_bot, ton_perso, vainqueur, duree_s, degats_toi, degats_bot, "
                    "vies_perdues_toi, vies_perdues_bot, niveau, bilan) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [(time.strftime("%Y-%m-%d %H:%M:%S"), stats.bot_char, stats.your_char, winner,
                      int(stats.frames / 60), stats.you.damage_dealt, stats.bot.damage_dealt,
                      stats.you.stocks_lost, stats.bot.stocks_lost, level, report)])

    def summary(self) -> Dict[str, int]:
        def one(sql: str) -> int:
            return int(self._read(sql)[0][0] or 0)
        return {
            "matchs": one("SELECT COUNT(*) FROM matchs"),
            "victoires_bot": one("SELECT COUNT(*) FROM matchs WHERE vainqueur = 'bot'"),
            "victoires_toi": one("SELECT COUNT(*) FROM matchs WHERE vainqueur = 'toi'"),
            "attaques": one("SELECT COUNT(*) FROM attaques"),
            "essais": one("SELECT SUM(n) FROM options"),
        }

    def recent_matches(self, limit: int = 10) -> List[Tuple]:
        return self._read("SELECT date, ton_perso, perso_bot, vainqueur, niveau FROM matchs "
                          "ORDER BY id DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------ migration
    def import_json(self, learner_file: Path, attacks_file: Path) -> None:
        """Reprend les anciens fichiers JSON une seule fois (si la base est encore vide)."""
        if self._read("SELECT COUNT(*) FROM options")[0][0] == 0 and learner_file.exists():
            self.save_learner(OptionLearner.load(learner_file))
        if self._read("SELECT COUNT(*) FROM attaques")[0][0] == 0 and attacks_file.exists():
            self.save_attacks(AttackBook.load(attacks_file))


def open_database(folder: Path) -> Optional[BotDatabase]:
    try:
        return BotDatabase(folder / "bot.db")
    except sqlite3.Error:
        return None
