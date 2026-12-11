"""Steve : blocs repérés sans dérégler la carte, remontée par bloc, bloc au rebord, minage."""

from bot import constants as S
from bot.brain import STEVE, Brain
from bot.difficulty import get_level
from bot.stage import StageModel
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")


def st(bot, opp, frame=0):
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def known_stage(brain, left=-70, right=70, floor=0):
    """Il a parcouru la scène et vu les deux rebords."""
    for i in range(40):
        x = left + (right - left) * i / 39
        brain.step(st(Fighter(x=x, y=floor), Fighter(x=0, y=floor), i))
    for side, x in ((-1, left - 2), (1, right + 2)):
        brain.step(st(Fighter(x=x, y=floor - 5, on_ledge=True, grounded=False), Fighter(x=0), 50))
    brain.action = None


def test_block_below_stage_does_not_change_the_map():
    m = StageModel()
    for x in range(-70, 71, 10):
        m.observe(Fighter(x=x, y=0))
    m.observe(Fighter(x=-72, y=-5, on_ledge=True, grounded=False))
    m.observe(Fighter(x=72, y=-5, on_ledge=True, grounded=False))
    left, right, floor = m.left, m.right, m.floor
    m.observe(Fighter(x=85, y=-20))           # quelqu'un debout sur un bloc, hors de la scène et plus bas
    assert (m.left, m.right, m.floor) == (left, right, floor)
    assert m.blocks() and m.ground_below(85, -10) == -20


def test_ledge_block_is_seen():
    m = StageModel()
    for x in range(-70, 71, 10):
        m.observe(Fighter(x=x, y=0))
    m.observe(Fighter(x=72, y=-5, on_ledge=True, grounded=False))
    m.observe(Fighter(x=-72, y=-5, on_ledge=True, grounded=False))
    m.observe(Fighter(x=74, y=0))               # debout sur un bloc au ras du rebord droit
    assert m.ledge_covered(1) and not m.ledge_covered(-1)


def test_steve_places_a_block_to_recover():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=100, y=-12, vy=-1.0, grounded=False, kind=STEVE, jumps_left=0),
                      Fighter(x=0), 100 + i)) for i in range(3)]
    assert any(p.ly < -0.5 and p.b for p in pads), b.doing


def test_other_characters_do_not_place_blocks():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=100, y=-12, vy=-1.0, grounded=False, kind=1, jumps_left=0),
                      Fighter(x=0), 100 + i)) for i in range(3)]
    assert not any(p.ly < -0.5 and p.b for p in pads)


def test_gets_off_a_block_back_to_the_stage():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=90, y=-15, kind=STEVE), Fighter(x=0), 100 + i)) for i in range(4)]
    assert pads[0].jump and pads[0].lx < 0           # saute vers la scène (à gauche)


def test_steve_covers_the_ledge_when_you_are_offstage():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    opp = Fighter(x=110, y=-30, vy=-0.5, grounded=False)
    t0 = b.tick
    pads = [b.step(st(Fighter(x=66, facing=1, kind=STEVE), opp, 200 + i)) for i in range(4)]
    assert b._ledge_block_at >= t0 and any(p.ly < -0.5 and p.b for p in pads)


def test_steve_mines_when_far():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=-60, kind=STEVE), Fighter(x=60), 300 + i)) for i in range(5)]
    assert b.doing == "mine" and all(p.b for p in pads)
