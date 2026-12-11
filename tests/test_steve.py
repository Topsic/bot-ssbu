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


# --- données lues par le plugin (version 2 du paquet) ------------------------------------------
from bot.telemetry import PACKET_V1_SIZE, build_packet, parse_packet  # noqa: E402


def test_packet_carries_materials_and_blocks():
    data = build_packet(5, ({"fighter_kind": STEVE}, {}),
                        steve=({"materials": {"fer": 3, "bois": 12}, "blocks": [(80.0, -10.0), (-20.0, 0.0)]},
                               None))
    s = parse_packet(data, bot_index=0)
    assert s.bot.materials["fer"] == 3 and s.bot.materials["bois"] == 12 and s.bot.materials["diamant"] == 0
    assert s.bot.blocks == [(80.0, -10.0), (-20.0, 0.0)]
    assert s.opp.materials is None and s.opp.blocks == []


def test_old_plugin_still_works_without_steve_data():
    data = bytearray(build_packet(5, ({"pos_x": 12.0}, {})))
    data[8:12] = (1).to_bytes(4, "little")                     # version 1 : ancien plugin
    s = parse_packet(bytes(data[:PACKET_V1_SIZE]), bot_index=0)
    assert s is not None and s.bot.x == 12.0 and s.bot.materials is None


def test_no_block_without_materials():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    empty = {"bois": 0, "pierre": 0, "terre": 0, "fer": 0, "or": 0, "redstone": 0, "diamant": 0}
    pads = [b.step(st(Fighter(x=100, y=-12, vy=-1.0, grounded=False, kind=STEVE, jumps_left=0,
                              materials=empty), Fighter(x=0), 100 + i)) for i in range(3)]
    assert not any(p.ly < -0.5 and p.b for p in pads)


def test_does_not_mine_when_rich():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    rich = {"bois": 30, "pierre": 20, "terre": 10, "fer": 6, "or": 1, "redstone": 0, "diamant": 0}
    for i in range(5):
        b.step(st(Fighter(x=-60, kind=STEVE, materials=rich), Fighter(x=60), 300 + i))
    assert b.doing != "mine"


def test_real_blocks_are_seen_without_anyone_on_them():
    m = StageModel()
    for x in range(-70, 71, 10):
        m.observe(Fighter(x=x, y=0))
    m.observe(Fighter(x=-72, y=-5, on_ledge=True, grounded=False))
    m.observe(Fighter(x=72, y=-5, on_ledge=True, grounded=False))
    m.set_blocks([(73.0, 0.0)], known=True)
    assert m.ledge_covered(1)
    m.set_blocks([(20.0, 0.0)], known=True)
    m.observe(Fighter(x=20, y=10))                  # quelqu'un monte dessus : le dessus est à +10
    for _ in range(30):
        m.observe(Fighter(x=20, y=10))
    assert abs(m.block_top - 10) < 1 and m.floor == 0
    assert m.block_between(0, 40, 0)                # un mur entre x=0 et x=40


def test_jumps_over_a_block_wall():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    b.stage.block_top = 10.0
    blocks = [(10.0, 0.0)]
    steve = Fighter(x=30, kind=STEVE, blocks=blocks,
                    materials={"bois": 5, "pierre": 0, "terre": 0, "fer": 0, "or": 0, "redstone": 0, "diamant": 0})
    pads = [b.step(st(Fighter(x=-10), steve, 400 + i)) for i in range(3)]
    assert pads[0].jump and pads[0].lx > 0, b.doing


# --- remontée de Steve ------------------------------------------------------------------------
def test_steve_never_uses_minecart_to_recover():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    for i in range(40):
        p = b.step(st(Fighter(x=130, y=-5, vy=-0.5, grounded=False, kind=STEVE, jumps_left=0, up_b_available=False,
                          materials={"bois": 0, "pierre": 0, "terre": 0, "fer": 5, "or": 0, "redstone": 0,
                                     "diamant": 0}), Fighter(x=0), 100 + i))
        assert not (p.b and abs(p.lx) > 0.5 and abs(p.ly) < 0.3), b.doing


def test_jumps_out_of_minecart_offstage():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=100, y=-20, grounded=False, kind=STEVE, status=0x208), Fighter(x=0), 100 + i))
            for i in range(3)]
    assert any(p.jump for p in pads) and all(p.lx < 0 for p in pads)


def test_elytra_flies_toward_the_ledge_without_other_inputs():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=110, y=-30, grounded=False, kind=STEVE, status=0x20C, jumps_left=1),
                      Fighter(x=0), 100 + i)) for i in range(10)]
    assert all(p.lx < 0 and not p.b and not p.jump and not p.shield for p in pads)
    assert all(p.ly > 0 for p in pads)                      # sous le rebord : il remonte


def test_after_elytra_no_more_up_b():
    data = build_packet(1, ({"fighter_kind": STEVE, "status_kind": 0x20F, "up_b_available": 1}, {}))
    s = parse_packet(data, 0)
    assert not s.bot.up_b_available and s.bot.helpless
    other = parse_packet(build_packet(1, ({"fighter_kind": 1, "status_kind": 0x20F, "up_b_available": 1}, {})), 0)
    assert other.bot.up_b_available                        # même numéro chez un autre perso : rien


def test_block_below_stage_before_ledges_seen_keeps_the_map():
    m = StageModel()
    m.steve_present = True
    for x in range(-60, 61, 10):
        m.observe(Fighter(x=x, y=0))
    left, right = m.left, m.right
    m.observe(Fighter(x=90, y=-25))                         # Steve sur un bloc, rebords jamais vus
    m.observe(Fighter(x=95, y=10))                          # un bloc plus haut, hors de la scène
    assert m.floor == 0 and (m.left, m.right) == (left, right)
    m.observe(Fighter(x=70, y=0))                           # au niveau du sol : la scène s'élargit
    assert m.right == 70


# --- ressources et remontée -------------------------------------------------------------------
def mats(blocks=0, fer=0):
    return {"bois": blocks, "pierre": 0, "terre": 0, "fer": fer, "or": 0, "redstone": 0, "diamant": 0}


def test_keeps_blocks_in_reserve_instead_of_covering_the_ledge():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    opp = Fighter(x=110, y=-30, vy=-0.5, grounded=False)
    t0 = b.tick
    for i in range(4):
        b.step(st(Fighter(x=66, facing=1, kind=STEVE, materials=mats(blocks=3)), opp, 200 + i))
    assert b._ledge_block_at < t0                      # 3 blocs : gardés pour remonter


def test_mines_sooner_when_low_on_blocks():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=-20, kind=STEVE, materials=mats(blocks=1, fer=5)), Fighter(x=20), 300 + i))
            for i in range(4)]
    assert b.doing == "mine" and all(p.b for p in pads)  # 40 de distance suffit quand c'est urgent


def test_does_not_mine_while_you_are_offstage():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    for i in range(4):
        b.step(st(Fighter(x=0, kind=STEVE, materials=mats(blocks=1)), Fighter(x=100, y=-20, grounded=False),
                  300 + i))
    assert b.doing != "mine"


def test_places_block_early_when_far():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    # loin (dx 60), encore au-dessus du sol : le bloc maintenant, pas au dernier moment
    pads = [b.step(st(Fighter(x=130, y=15, vy=-0.5, grounded=False, kind=STEVE, jumps_left=1,
                              materials=mats(blocks=10)), Fighter(x=0), 100 + i)) for i in range(3)]
    assert any(p.ly < -0.5 and p.b for p in pads), b.doing


def test_close_to_ledge_no_block_needed():
    b = Brain(PERFECT, seed=1)
    known_stage(b)
    pads = [b.step(st(Fighter(x=85, y=-4, vy=-0.5, grounded=False, kind=STEVE, jumps_left=1,
                              materials=mats(blocks=10)), Fighter(x=0), 100 + i)) for i in range(3)]
    assert not any(p.ly < -0.5 and p.b for p in pads), b.doing


def test_resources_text():
    from bot.runner import resources_text
    assert resources_text(None) == ""
    assert resources_text(mats(blocks=7, fer=2)) == "blocs 7 · fer 2"
