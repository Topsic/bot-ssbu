"""Chaque match est enregistré en détail, et le bot s'en sert au match suivant."""

import sqlite3
from collections import Counter

from bot.brain import Brain
from bot.database import BotDatabase
from bot.difficulty import get_level
from bot.journal import MatchJournal
from bot.learner import OptionLearner
from bot.stats import MatchStats
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")


def F(**kw):
    return Fighter(**kw)


def test_failed_recovery_is_recorded_as_such():
    j = MatchJournal()
    j.frame(1, F(stocks=3), F(), False, "")
    j.recovery_start(2, "rebord", 88)
    j.recovery_tool("pose un bloc")
    j.recovery_tool("remontée (haut+B)")
    j.frame(3, F(stocks=3, x=120, y=-40, grounded=False), F(), True, "")
    j.frame(4, F(stocks=2), F(), False, "")
    d = j.deaths[0]
    assert d.who == "bot" and d.cause == "remontee_ratee" and d.detail == "pose un bloc+remontée (haut+B)"
    assert j.recoveries[0].ok is False


def test_successful_recovery_and_edgeguard_death():
    j = MatchJournal()
    j.frame(1, F(stocks=3), F(), False, "")
    j.recovery_start(2, "haut", 1)
    j.frame(3, F(stocks=3, grounded=True), F(), False, "")
    assert j.recoveries[0].ok is True
    j.frame(10, F(stocks=3, percent=80, grounded=False), F(status=0x34), True, "")
    j.frame(11, F(stocks=3, percent=95, grounded=False), F(status=0x34), True, "")   # frappé hors de la scène
    j.frame(12, F(stocks=2, percent=0), F(), False, "")
    assert j.deaths[0].cause == "coupe_hors_scene" and j.deaths[0].detail == str(0x34)


def test_the_move_that_took_your_stock_is_remembered():
    j = MatchJournal()
    j.frame(1, F(), F(stocks=3, percent=120), False, "")
    j.move_result("fsmash", True, 2)
    j.frame(3, F(), F(stocks=2), False, "")
    assert j.killers["fsmash"] == 1 and j.deaths[0].who == "toi"


def _played_match(db, bot_kind=88, opp_kind=2, killer="fsmash", recov_ok=True):
    stats = MatchStats()
    for i in range(700):
        stats.observe(GameState(i, True, Fighter(stocks=3, kind=bot_kind), Fighter(stocks=3, kind=opp_kind)))
    j = MatchJournal()
    j.moves = {killer: [5, 3], "jab": [4, 1]}
    j.killers = Counter({killer: 2})
    from bot.journal import Recovery, Death
    j.recoveries = [Recovery(k, "rebord", ["pose un bloc"], recov_ok, bot_kind) for k in range(4)]
    j.deaths = [Death("bot", 100, 90, 120, -40, "remontee_ratee", "pose un bloc")]
    j.trials = [("approche|k2", "dash", 1.0)]
    mid = db.add_match(stats, "bilan", "Parfait", bot_kind, opp_kind, "test")
    db.add_journal(mid, j)
    return mid


def test_everything_is_stored_per_match(tmp_path):
    db = BotDatabase(tmp_path / "bot.db")
    mid = _played_match(db)
    q = lambda sql: db._read(sql, (mid,))
    assert q("SELECT COUNT(*) FROM vies WHERE match_id = ?")[0][0] == 1
    assert q("SELECT COUNT(*) FROM remontees WHERE match_id = ?")[0][0] == 4
    assert q("SELECT tues FROM coups WHERE match_id = ? AND coup = 'fsmash'")[0][0] == 2
    assert q("SELECT option FROM essais WHERE match_id = ?")[0][0] == "dash"
    assert q("SELECT perso_bot_id, ton_perso_id, version FROM matchs WHERE id = ?")[0] == (88, 2, "test")


def test_matchup_memory(tmp_path):
    db = BotDatabase(tmp_path / "bot.db")
    _played_match(db, recov_ok=False)
    _played_match(db, recov_ok=False)
    mem = db.matchup_memory(88, 2)
    assert mem["killers"] == {"fsmash": 4}
    assert mem["careful"] is True                       # 8 remontées ratées sur 8
    assert db.matchup_memory(88, 5)["killers"] == {}    # autre perso adverse : rien


def test_habits_per_matchup(tmp_path):
    db = BotDatabase(tmp_path / "bot.db")
    db.add_habits("rebord", Counter({"roulade": 10}), opp_kind=2)     # contre Mario : roulade
    db.add_habits("rebord", Counter({"saut": 10}), opp_kind=5)        # contre un autre : saut
    assert db.load_habits(2)["rebord"].most_common(1)[0][0] == "roulade"
    assert db.load_habits(5)["rebord"].most_common(1)[0][0] == "saut"
    assert set(db.load_habits()["rebord"]) == {"roulade", "saut"}   # l'ensemble reste connu


def test_old_database_gets_new_columns(tmp_path):
    path = tmp_path / "bot.db"
    old = sqlite3.connect(str(path))
    old.execute("CREATE TABLE matchs (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, perso_bot TEXT, "
                "ton_perso TEXT, vainqueur TEXT, duree_s INTEGER, degats_toi REAL, degats_bot REAL, "
                "vies_perdues_toi INTEGER, vies_perdues_bot INTEGER, niveau TEXT, bilan TEXT)")
    old.execute("INSERT INTO matchs (date, vainqueur) VALUES ('2026-01-01', 'bot')")
    old.commit()
    old.close()
    db = BotDatabase(path)
    assert db.summary()["matchs"] == 1                 # rien de perdu
    _played_match(db)
    assert db.summary()["matchs"] == 2


def test_brain_uses_the_memory_of_the_matchup():
    b = Brain(PERFECT, seed=1)
    b.memory_loader = lambda bk, ok: {"killers": {"usmash": 5}, "careful": True,
                                      "habits": {"rebord": Counter({"roulade": 9}), "defense": Counter()}}
    b.step(GameState(1, True, Fighter(kind=88), Fighter(kind=2)))
    assert b.careful_recovery and b._kill_bonus("usmash") > b._kill_bonus("fsmash")
    assert b.profile.ledge["roulade"] == 9


def test_learning_choices_go_into_the_journal():
    learner = OptionLearner()
    b = Brain(PERFECT, seed=1, learner=learner)
    learner._update("approche|k2", "dash", 1.0)
    assert ("approche|k2", "dash", 1.0) in b.journal.trials
