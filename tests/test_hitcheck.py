"""Le bot ne lance que des coups qui vont toucher, et retient ceux qui touchent vraiment."""

import random

from bot import constants as S
from bot import hitcheck as hc
from bot.attackbook import AttackBook
from bot.brain import Brain
from bot.difficulty import get_level
from bot.learner import OptionLearner
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")
FLOOR = 0.0


def st(bot, opp, frame=0):
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def brain():
    b = Brain(level=PERFECT, seed=1)
    for i in range(40):        # il apprend la map (sinon il se croit au bord et saute pour s'en sortir)
        b.step(st(Fighter(x=-80 + 160 * i / 39, y=FLOOR), Fighter(x=0, y=FLOOR), i))
    b.reset_match() if hasattr(b, "reset_match") else None
    b.hits.pending = None
    b.action = None
    return b


def test_in_range_connects_out_of_range_does_not():
    bot = Fighter(x=0, facing=1)
    assert hc.will_connect(None, bot, Fighter(x=10), "jab", 1, FLOOR)
    assert not hc.will_connect(None, bot, Fighter(x=30), "jab", 1, FLOOR)
    assert not hc.will_connect(None, bot, Fighter(x=-10), "ftilt", 1, FLOOR)   # derrière lui


def test_prediction_uses_opponent_movement():
    bot = Fighter(x=0, facing=1)
    # à portée maintenant, mais il s'enfuit vite : le smash (lent) le ratera, le jab (rapide) non
    fleeing = Fighter(x=18, vx=2.0)
    assert not hc.will_connect(None, bot, fleeing, "fsmash", 1, FLOOR)
    assert hc.will_connect(None, bot, Fighter(x=14, vx=0.3), "jab", 1, FLOOR)
    # il arrive en courant : le smash le cueillera
    assert hc.will_connect(None, bot, Fighter(x=40, vx=-1.5), "fsmash", 1, FLOOR)


def test_opponent_on_platform_is_not_jabbed():
    bot = Fighter(x=0, facing=1)
    on_platform = Fighter(x=8, y=30, grounded=True)
    assert not hc.will_connect(None, bot, on_platform, "jab", 1, FLOOR)
    assert not hc.will_connect(None, bot, on_platform, "fsmash", 1, FLOOR)


def test_measured_reach_wins_over_default():
    book = AttackBook()
    from bot.attackbook import AttackInfo
    from bot.attackbook import _key
    book.attacks[_key(7, S.ATTACK)] = AttackInfo(3, 25, 0, 12, -2, 3, seen=4)     # perso avec un long jab
    bot = Fighter(x=0, facing=1, kind=7)
    assert hc.will_connect(book, bot, Fighter(x=26), "jab", 1, FLOOR)
    assert not hc.will_connect(None, bot, Fighter(x=26), "jab", 1, FLOOR)


def test_bot_never_starts_a_ground_move_that_cannot_reach():
    """Sur des centaines de positions au hasard : chaque coup au sol lancé atteint sa cible."""
    rng = random.Random(3)
    launched = 0
    for i in range(400):
        b = brain()
        bot = Fighter(x=0, facing=rng.choice((-1, 1)))
        opp = Fighter(x=rng.uniform(-60, 60), vx=rng.uniform(-1.5, 1.5), percent=rng.uniform(0, 160))
        b.step(st(bot, opp, 100))
        hits = b.hits.pending
        if hits is None:
            continue
        move = hits[0]
        if move.startswith("dash"):
            continue            # coup en course : vérifié par l'espacement, pas d'ici
        d = 1 if opp.x >= 0 else -1
        # un aérien d'approche est vérifié depuis le point où le saut l'amène (12 unités plus loin)
        lunge = Fighter(x=d * 12.0, facing=bot.facing)
        assert (hc.will_connect(b.attacks, bot, opp, move, d, FLOOR)
                or (move == "fair" and hc.will_connect(b.attacks, lunge, opp, move, d, FLOOR))), (move, opp)
        launched += 1
    assert launched > 50


def test_aerial_chosen_matches_side():
    b = brain()
    bot = Fighter(x=0, y=20, grounded=False, facing=1)
    behind = Fighter(x=-9, y=20, grounded=False)
    b.step(st(bot, behind, 0))
    assert b.hits.pending is not None and b.hits.pending[0] in ("bair", "nair")


def test_hit_tracker_learns_misses():
    learner = OptionLearner()
    t = hc.HitTracker()
    opp = Fighter(x=10, percent=20, kind=4)
    for k in range(6):
        t.launched("fsmash", k * 100, opp, 15)
        t.update(k * 100 + 40, opp, learner)                         # jamais de dégâts : raté
        t.launched("jab", k * 100 + 50, opp, 3)
        t.update(k * 100 + 54, Fighter(x=10, percent=23, kind=4), learner)   # dégâts : touché
    q = learner.q["touche|k4"]
    assert q["jab"] > 0 > q["fsmash"]


def test_missed_moves_are_used_less():
    b = brain()
    b.learner = OptionLearner()
    b.learner.q["touche|k0"] = {"grab": -1.0, "ftilt": 1.0, "jab": 1.0}
    rates = {m: b._hit_rate(m, Fighter()) for m in ("grab", "ftilt")}
    assert rates["grab"] < 0.1 < rates["ftilt"]
