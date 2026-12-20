"""Neutre : le bot joue à la limite de ta portée, coupe tes approches, contre tes sauts."""

from bot import constants as S
from bot import spacing as SP
from bot.attackbook import AttackBook, AttackInfo
from bot.brain import Brain
from bot.difficulty import get_level
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")
SWORD = 21   # Marth


def st(bot, opp, frame=0):
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def brain(book=None):
    b = Brain(level=PERFECT, seed=1)
    if book is not None:
        b.attacks = book
    for i in range(40):        # il apprend la map
        b.step(st(Fighter(x=-80 + 160 * i / 39), Fighter(x=0), i))
    b.hits.pending = None
    b.action = None
    return b


def sword_book():
    book = AttackBook()
    book.attacks[f"{SWORD}:{S.ATTACK_S3}"] = AttackInfo(8, 30, 0, 13, -2, 10, seen=3)
    return book


def first_pads(b, bot, opp, n=4):
    pads = [b.step(st(bot, opp, 100))]
    for k in range(n - 1):
        pads.append(b.step(st(bot, opp, 101 + k)))
    return pads


def test_threat_zone_follows_measured_reach():
    plain = SP.threat_zone(AttackBook(), SWORD)
    assert SP.threat_zone(sword_book(), SWORD) > plain + 8
    # un bot qui réagit lentement doit aussi craindre l'attaque en course de loin
    assert SP.threat_zone(AttackBook(), SWORD, reaction=15) > plain


def test_bot_cuts_a_dash_in():
    hit = 0
    for x in (24.0, 28.0, 32.0):
        b = brain()
        b.step(st(Fighter(x=0.0, facing=1), Fighter(x=x, vx=-2.0, facing=-1), 100))
        if b.hits.pending is not None and b.hits.pending[0] in ("ftilt", "dtilt", "jab", "grab"):
            hit += 1
    assert hit >= 2


def test_bot_anti_airs_a_jump_in():
    b = brain()
    b.step(st(Fighter(x=0.0, facing=1), Fighter(x=8.0, y=16.0, vx=-1.0, vy=-1.0, grounded=False), 100))
    moved_away = b.action is not None and b.action.name == "course"
    assert moved_away or (b.hits.pending is not None
                          and b.hits.pending[0] in ("utilt", "usmash", "uair", "nair")), b.doing


def test_bot_leaves_a_sword_range_instead_of_walking_in():
    b = brain(sword_book())
    pads = first_pads(b, Fighter(x=0.0, facing=1), Fighter(x=24.0, kind=SWORD, facing=-1))
    assert all(p.lx <= 0 for p in pads) and any(p.lx < 0 or p.shield for p in pads), b.doing


def test_bot_waits_at_the_edge_of_range_without_swinging():
    zone = SP.threat_zone(AttackBook(), 0)
    swung = 0
    for seed in range(12):
        b = brain()
        b.rng.seed(seed)
        b.step(st(Fighter(x=0.0, facing=1), Fighter(x=zone + 4, facing=-1), 100))
        if b.hits.pending is not None and not b.hits.pending[0].startswith("dash"):
            swung += 1
    assert swung == 0
