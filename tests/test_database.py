"""La base SQLite garde tout ce que le bot apprend d'une session à l'autre."""

from collections import Counter

from bot import constants as S
from bot.attackbook import AttackBook, AttackInfo
from bot.database import HABIT_MEMORY, BotDatabase
from bot.learner import OptionLearner
from bot.stats import MatchStats
from bot.telemetry import Fighter, GameState


def test_learner_and_attacks_survive_a_restart(tmp_path):
    db = BotDatabase(tmp_path / "bot.db")
    learner = OptionLearner()
    for _ in range(10):
        learner._update("approche", "aerial", 2.0)
    book = AttackBook()
    book.attacks["2:47"] = AttackInfo(12, 22, 4, 18, -2, 17, 3)
    db.save_learner(learner)
    db.save_attacks(book)
    db.close()

    db = BotDatabase(tmp_path / "bot.db")
    assert db.load_learner().best("approche") == "aerial"
    assert db.load_attacks().get(2, S.ATTACK_S4).startup == 12


def test_habits_accumulate_but_recent_ones_weigh_more(tmp_path):
    db = BotDatabase(tmp_path / "bot.db")
    db.add_habits("rebord", Counter({"roulade": 40, "saut": 5}))
    db.add_habits("rebord", Counter({"roulade": 10}))
    habits = db.load_habits()["rebord"]
    assert habits.most_common(1)[0][0] == "roulade"
    assert sum(habits.values()) <= HABIT_MEMORY + 2


def test_match_history(tmp_path):
    db = BotDatabase(tmp_path / "bot.db")
    stats = MatchStats()
    for i in range(700):
        stats.observe(GameState(i, True, Fighter(stocks=3, kind=7), Fighter(stocks=3 if i < 600 else 0, kind=2)))
    db.add_match(stats, stats.report(), "Parfait")
    summary = db.summary()
    assert summary["matchs"] == 1 and summary["victoires_bot"] == 1
    assert db.recent_matches()[0][3] == "bot"


def test_old_json_files_are_imported_once(tmp_path):
    learner = OptionLearner()
    learner._update("remontee", "haut", 1.5)
    learner.save(tmp_path / "apprentissage.json")
    db = BotDatabase(tmp_path / "bot.db")
    db.import_json(tmp_path / "apprentissage.json", tmp_path / "attaques.json")
    assert db.load_learner().best("remontee") == "haut"
