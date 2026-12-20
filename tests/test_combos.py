"""Vrais combos : le coup sort avant la fin du hitstun, là où l'adversaire sera."""

from bot import constants as S
from bot import hitcheck as hc
from bot.attackbook import AttackBook
from bot.brain import Brain
from bot.difficulty import get_level
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")


def st(bot, opp, frame):
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def fresh():
    brain = Brain(PERFECT, seed=2)
    for i in range(40):
        x = -70 + 140 * i / 39
        brain.step(st(Fighter(x=x), Fighter(x=0), i))
    brain.action = None
    return brain


def test_knockback_slows_down():
    opp = Fighter(x=0, y=20, vx=3.0, vy=0.0, grounded=False, in_hitstun=True, status=S.DAMAGE_FLY)
    x, _ = hc.predict(opp, 30, 0.0)
    assert x < 3.0 * 30 * 0.8                     # bien moins qu'en ligne droite
    assert x > 30                                  # mais il a quand même avancé


def test_true_combo_needs_the_move_out_before_hitstun_ends():
    book = AttackBook()
    bot = Fighter(x=0)
    assert hc.true_combo(book, bot, Fighter(in_hitstun=True, hitstun_left=12), "utilt")
    assert not hc.true_combo(book, bot, Fighter(in_hitstun=True, hitstun_left=12), "fsmash")
    assert not hc.true_combo(book, bot, Fighter(in_hitstun=False), "jab")


def test_grounded_aerial_accounts_for_the_jump():
    """Un uair en saut court touche un adversaire 18 plus haut ; le même coup au sol non."""
    book = AttackBook()
    bot = Fighter(x=0, facing=1.0)
    opp = Fighter(x=2, y=18, grounded=False, vy=0.0, status=S.FALL)
    assert hc.will_connect(book, bot, opp, "uair", 1.0, 0.0, jump="short")


def test_bot_follows_up_with_a_true_combo():
    brain = fresh()
    bot = Fighter(x=0, facing=1.0)
    opp = Fighter(x=6, y=8, vx=0.2, vy=0.8, grounded=False, in_hitstun=True, hitstun_left=22,
                  status=S.DAMAGE_AIR, percent=20)
    brain.step(st(bot, opp, 200))
    assert brain.doing.startswith("combo"), brain.doing


def test_bot_does_not_swing_at_nothing_when_no_follow_up_reaches():
    brain = fresh()
    bot = Fighter(x=-40, facing=1.0)
    opp = Fighter(x=20, y=40, vx=1.0, vy=2.0, grounded=False, in_hitstun=True, hitstun_left=3,
                  status=S.DAMAGE_FLY, percent=30)
    brain.step(st(bot, opp, 200))
    assert not brain.doing.startswith(("combo", "suite")), brain.doing


def test_whiff_punish_only_when_it_arrives_in_time():
    brain = fresh()
    brain._opp_move_had_hitbox = True
    bot = Fighter(x=0, facing=1.0)
    # coup raté, loin, plus que 4 frames de lag : la course n'arrivera pas à temps
    opp = Fighter(x=45, status=S.ATTACK_S4, action_frame=50, end_frame=54, percent=30)
    pad = brain._attack(bot, opp, punish=True)
    assert pad is None, brain.doing
    # beaucoup de lag : il y va
    opp = Fighter(x=45, status=S.ATTACK_S4, action_frame=20, end_frame=60, percent=30)
    assert brain._attack(bot, opp, punish=True) is not None
