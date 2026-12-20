"""
Base de données du bot (SQLite, un seul fichier : %APPDATA%\\BotSSBU\\bot.db).

Tout ce que le bot apprend s'y accumule, match après match : plus il joue, plus il est fort.
- options   : valeur apprise de chaque choix stratégique (approche, remontée, piège au rebord...)
- attaques  : démarrage et portée de chaque attaque de chaque perso, vue en combat
- habitudes : tes options au rebord et en défense, gardées d'une session à l'autre
- matchs    : historique complet (persos, vainqueur, dégâts, bilan) pour suivre la progression
- vies      : chaque vie perdue, par qui, à quel %, où, comment (remontée ratée, coupé, éjecté) et par quel coup
- remontees : chaque remontée du bot (plan, outils utilisés, réussie ou non)
- coups     : chaque coup du bot dans chaque match (lancés, touchés, vies prises)
- essais    : chaque choix appris pendant le match (contexte, option, récompense)
Au début d'un match, la base ressort ce qu'elle sait du matchup : tes habitudes contre ce perso,
les coups qui t'ont tué, et si ses remontées ratent souvent avec son perso.

SQLite est inclus dans Python : rien à installer. Les anciens fichiers JSON sont importés au 1er lancement.
"""

from __future__ import annotations

import json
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
CREATE TABLE IF NOT EXISTS vies (
    match_id INTEGER, temps_s REAL, qui TEXT, pourcent REAL, x REAL, y REAL, cause TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS remontees (
    match_id INTEGER, perso_id INTEGER, temps_s REAL, plan TEXT, outils TEXT, reussie INTEGER);
CREATE TABLE IF NOT EXISTS coups (
    match_id INTEGER, coup TEXT, lances INTEGER, touches INTEGER, tues INTEGER);
CREATE TABLE IF NOT EXISTS essais (
    match_id INTEGER, contexte TEXT, option TEXT, recompense REAL);
CREATE TABLE IF NOT EXISTS physique (
    perso_id INTEGER PRIMARY KEY, donnees TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS vies_match ON vies(match_id);
CREATE INDEX IF NOT EXISTS remontees_perso ON remontees(perso_id);
"""

# colonnes ajoutées après coup : une ancienne base les reçoit au lancement, sans rien perdre
MATCH_COLUMNS = {"perso_bot_id": "INTEGER", "ton_perso_id": "INTEGER", "version": "TEXT"}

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
        have = {row[1] for row in self._db.execute("PRAGMA table_info(matchs)")}
        for col, kind in MATCH_COLUMNS.items():
            if col not in have:
                self._db.execute(f"ALTER TABLE matchs ADD COLUMN {col} {kind}")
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

    # ------------------------------------------------------------ physique des persos du bot
    def load_physics(self) -> Dict[int, Dict]:
        """Gravité, chute, vitesse en l'air, double saut, haut+B : mesurés en jouant, par perso."""
        out: Dict[int, Dict] = {}
        for kind, data in self._read("SELECT perso_id, donnees FROM physique"):
            try:
                out[int(kind)] = json.loads(data)
            except ValueError:
                pass
        return out

    def save_physics(self, physics: Dict[int, Dict]) -> None:
        self._write("INSERT OR REPLACE INTO physique VALUES (?, ?)",
                    [(k, json.dumps(v)) for k, v in physics.items()])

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
    def load_habits(self, opp_kind: Optional[int] = None) -> Dict[str, Counter]:
        """Tes habitudes. Avec opp_kind : celles avec CE perso comptent double (on ne joue pas
        Bowser comme Fox), complétées par les habitudes générales."""
        def read(suffix: str) -> Dict[str, Counter]:
            out: Dict[str, Counter] = {"rebord": Counter(), "defense": Counter()}
            for cat, opt, total in self._read("SELECT categorie, option, total FROM habitudes"):
                base, _, kind = cat.partition("|k")
                if (kind and f"|k{kind}") == (suffix or False) or (not kind and not suffix):
                    out.setdefault(base, Counter())[opt] = total
            for counter in out.values():
                s = sum(counter.values())
                if s > HABIT_MEMORY:
                    for k in counter:
                        counter[k] = max(1, round(counter[k] * HABIT_MEMORY / s))
            return out
        general = read("")
        if opp_kind is None:
            return general
        matchup = read(f"|k{opp_kind}")
        return {cat: general.get(cat, Counter()) + Counter({k: 2 * v for k, v in matchup.get(cat, {}).items()})
                for cat in set(general) | set(matchup)}

    def add_habits(self, category: str, counts: Counter, opp_kind: Optional[int] = None) -> None:
        cats = [category] + ([f"{category}|k{opp_kind}"] if opp_kind is not None else [])
        rows = [(cat, opt, n, n) for cat in cats for opt, n in counts.items() if n > 0]
        self._write("INSERT INTO habitudes VALUES (?, ?, ?) ON CONFLICT(categorie, option) "
                    "DO UPDATE SET total = total + ?", rows)

    # ------------------------------------------------------------ matchs
    def add_match(self, stats, report: str, level: str, bot_kind: Optional[int] = None,
                  opp_kind: Optional[int] = None, version: str = "") -> int:
        """Enregistre le match ; renvoie son numéro (pour y rattacher le journal)."""
        winner = stats.winner or stats._likely_winner()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO matchs (date, perso_bot, ton_perso, vainqueur, duree_s, degats_toi, degats_bot, "
                "vies_perdues_toi, vies_perdues_bot, niveau, bilan, perso_bot_id, ton_perso_id, version) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.strftime("%Y-%m-%d %H:%M:%S"), stats.bot_char, stats.your_char, winner,
                 int(stats.frames / 60), stats.you.damage_dealt, stats.bot.damage_dealt,
                 stats.you.stocks_lost, stats.bot.stocks_lost, level, report, bot_kind, opp_kind, version))
            self._db.commit()
            return int(cur.lastrowid)

    def add_journal(self, match_id: int, journal) -> None:
        """Tout le détail du match : vies, remontées, coups, choix appris."""
        sec = 1 / 60
        with self._lock:
            self._db.executemany("INSERT INTO vies VALUES (?,?,?,?,?,?,?,?)",
                                 [(match_id, round(d.tick * sec, 2), d.who, d.percent, d.x, d.y, d.cause, d.detail)
                                  for d in journal.deaths])
            self._db.executemany("INSERT INTO remontees VALUES (?,?,?,?,?,?)",
                                 [(match_id, r.char, round(r.tick * sec, 2), r.plan, "+".join(r.tools),
                                   None if r.ok is None else int(r.ok)) for r in journal.recoveries])
            self._db.executemany("INSERT INTO coups VALUES (?,?,?,?,?)",
                                 [(match_id, move, n, hit, journal.killers.get(move, 0))
                                  for move, (n, hit) in journal.moves.items()])
            self._db.executemany("INSERT INTO essais VALUES (?,?,?,?)",
                                 [(match_id, c, o, r) for c, o, r in journal.trials])
            self._db.commit()

    def matchup_memory(self, bot_kind: int, opp_kind: int) -> Dict:
        """Ce que la base sait de ce matchup, relu au début de chaque match."""
        killers = dict(self._read(
            "SELECT c.coup, SUM(c.tues) FROM coups c JOIN matchs m ON m.id = c.match_id "
            "WHERE m.perso_bot_id = ? AND m.ton_perso_id = ? AND c.tues > 0 GROUP BY c.coup",
            (bot_kind, opp_kind)))
        rec = self._read("SELECT reussie FROM remontees WHERE perso_id = ? AND reussie IS NOT NULL "
                         "ORDER BY rowid DESC LIMIT 40", (bot_kind,))
        fails = sum(1 for (ok,) in rec if not ok)
        return {"killers": killers, "habits": self.load_habits(opp_kind),
                "careful": len(rec) >= 6 and fails / len(rec) > 0.3,
                "recoveries": (len(rec) - fails, fails)}

    def death_causes(self, who: str = "bot", limit: int = 200) -> Counter:
        rows = self._read("SELECT cause FROM vies WHERE qui = ? ORDER BY rowid DESC LIMIT ?", (who, limit))
        return Counter(cause for (cause,) in rows)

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

    def recent_matches(self, limit: int = 10, your_char: Optional[str] = None) -> List[Tuple]:
        if your_char:
            return self._read("SELECT date, ton_perso, perso_bot, vainqueur, niveau FROM matchs "
                              "WHERE ton_perso = ? ORDER BY id DESC LIMIT ?", (your_char, limit))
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
