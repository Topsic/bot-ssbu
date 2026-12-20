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


def test_no_ceiling_and_no_stagnation():
    learner = OptionLearner()
    assert learner.adapt([]) == "exploite ce qui marche"
    t0 = learner.temperature
    for _ in range(4000):
        learner._update("approche|k2", "aerial", 1.0)
    learner.adapt(["bot", "bot"])
    assert learner.temperature < t0 / 5          # plus il joue, plus il exploite
    assert learner.adapt(["toi", "toi", "toi"]) == "cherche une nouvelle stratégie"
    assert learner.explore > 1.0                 # il perd : il cherche autre chose


def test_matchup_learning_falls_back_on_general_experience():
    import random
    learner = OptionLearner()
    for _ in range(30):
        learner._update("approche|k7", "aerial", 2.0)    # appris contre Fox
    learner.temperature = 0.1
    picks = [learner.choose("approche|k2", ["aerial", "dash"], [1, 1], random.Random(i)) for i in range(50)]
    assert picks.count("aerial") > 40            # contre un nouveau perso, il part de ce qu'il sait déjà


def test_learning_is_on_in_every_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from bot.runner import BotRunner
    from bot.settings import Settings

    class Pad_:
        active, message = True, ""
        def send(self, p): pass
        def release(self): pass
    for mode in ("god", "humain", "coaching", "entrainement"):
        r = BotRunner(Settings(mode=mode, learning=True), Pad_())
        assert r.brain.learner is not None, mode


def test_brain_page_shows_what_was_learned(tmp_path):
    from bot.attackbook import AttackBook, AttackInfo
    from bot.brainmap import collect, render
    db = BotDatabase(tmp_path / "bot.db")
    learner = OptionLearner()
    learner._update("approche|k21", "aerial", 2.0)
    db.save_learner(learner)
    book = AttackBook()
    book.attacks[f"21:{S.ATTACK_S4}"] = AttackInfo(13, 32, 4, 16, -2, 15, 6)
    db.save_attacks(book)
    data = collect(db)
    marth = data["chars"][0]
    assert marth["name"] == "Marth"
    assert marth["attacks"][0]["move"] == "Smash avant"
    assert "Approche (à distance)" in marth["learned"]
    assert "aérien" in data["general"]["Approche (à distance)"][0]["option"]
    html = render(data)
    assert html.startswith("<!DOCTYPE html>") and "Marth" in html and "__DATA__" not in html


def test_brain_page_with_an_empty_database(tmp_path):
    from bot.brainmap import collect, render
    html = render(collect(BotDatabase(tmp_path / "vide.db")))
    assert "Le cerveau du bot" in html


def test_physics_measures_are_kept_between_sessions(tmp_path):
    from bot.database import BotDatabase
    from bot.physics import PhysicsTracker
    db = BotDatabase(tmp_path / "bot.db")
    t = PhysicsTracker()
    t.get(24).gravity = 0.13
    t.get(24).samples = 9
    db.save_physics(t.export())
    db.close()
    again = PhysicsTracker(BotDatabase(tmp_path / "bot.db").load_physics())
    assert again.get(24).gravity == 0.13
