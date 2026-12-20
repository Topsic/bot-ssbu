"""Garde du rebord et défense : le bot prévoit ta remontée avec ta physique, et sort de ta portée."""

from bot import constants as S
from bot import physics as PH
from bot.attackbook import AttackInfo
from bot.brain import Brain
from bot.difficulty import get_level
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")
LEFT, RIGHT, FLOOR = -70.0, 70.0, 0.0


def st(bot, opp, frame):
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def fresh(seed=1):
    b = Brain(PERFECT, seed=seed)
    for i in range(40):
        b.step(st(Fighter(x=LEFT + (RIGHT - LEFT) * i / 39), Fighter(x=0), i))
    b.action = None
    b.hits.pending = None
    return b


def falling(x, y, **kw):
    base = dict(x=x, y=y, vy=-1.0, grounded=False, status=S.FALL, facing=-1)
    base.update(kw)
    return Fighter(**base)


def test_does_not_chase_an_opponent_who_cannot_come_back():
    b = fresh()
    opp = falling(115, -70, up_b_available=False, jumps_left=0)
    jumped = False
    for k in range(30):
        pad = b.step(st(Fighter(x=40.0, facing=1), opp, 100 + k))
        jumped = jumped or pad.jump
    assert not jumped and "laisse tomber" in b.doing, b.doing


def test_waits_where_a_high_recovery_lands():
    b = fresh()
    b.step(st(Fighter(x=20.0, facing=1), falling(90, 40, vy=0.0, jumps_left=1, up_b_available=True), 100))
    assert b.doing == "attend ton atterrissage" and b.action is not None and b.action.name == "course"


def test_hits_an_opponent_falling_next_to_the_ledge():
    b = fresh()
    b.step(st(Fighter(x=62.0, facing=1), falling(76, -4, jumps_left=0, up_b_available=True), 100))
    assert b.hits.pending is not None or b.doing.startswith("2-frame"), b.doing


def test_tracker_measures_both_players_separately():
    t = PH.PhysicsTracker()
    vy_bot, vy_opp = 1.0, 1.0
    for k in range(30):
        vy_bot -= 0.08
        vy_opp -= 0.12
        t.observe(Fighter(kind=1, grounded=False, status=S.FALL, vy=vy_bot, y=50), who=0)
        t.observe(Fighter(kind=2, grounded=False, status=S.FALL, vy=vy_opp, y=50), who=1)
    assert abs(t.get(1).gravity - 0.08) < 0.01 and abs(t.get(2).gravity - 0.12) < 0.015


def test_steps_out_of_a_known_attack_instead_of_shielding():
    b = fresh()
    b.attacks.attacks[f"21:{S.ATTACK_S3}"] = AttackInfo(12, 20, 0, 13, -2, 12, seen=3)
    shielded = backed = False
    x = 24.0                       # hors de portée de ses propres coups : il ne peut pas frapper le premier
    for f in range(4, 14):
        opp = Fighter(x=0.0, kind=21, facing=1, status=S.ATTACK_S3, action_frame=float(f), end_frame=40.0)
        pad = b.step(st(Fighter(x=x, facing=-1), opp, 100 + f))
        x += 2.0 * pad.lx                      # le bot court vraiment
        shielded = shielded or pad.shield
        backed = backed or pad.lx > 0.5
    assert backed and not shielded and x > 26, (b.doing, x)
