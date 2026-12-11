"""Remontée dans les conditions réelles du jeu : culbute après éjection, maps décalées/asymétriques."""

import random

import pytest

from bot import constants as S
from bot.brain import Brain
from bot.difficulty import get_level
from bot.stage import StageModel
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")


def st(bot, opp, frame=0):
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def learn_stage(brain, left, right, floor, frames=40):
    """Les deux persos marchent d'un bord à l'autre : le bot apprend la map."""
    for i in range(frames):
        x = left + (right - left) * i / (frames - 1)
        brain.step(st(Fighter(x=x, y=floor), Fighter(x=(left + right) / 2, y=floor), i))


@pytest.mark.parametrize("status", [S.DAMAGE_FLY, S.DAMAGE_FLY_ROLL, S.DAMAGE_FALL])
def test_tumble_after_hitstun_is_actionable(status):
    """Après une éjection le jeu reste en culbute tant qu'on n'agit pas : le bot doit remonter."""
    brain = Brain(PERFECT, seed=3)
    learn_stage(brain, -70, 70, 0)
    pads = []
    for i in range(40):
        bot = Fighter(x=110, y=-20, vy=-1.0, grounded=False, status=status, in_hitstun=False,
                      jumps_left=1, up_b_available=True)
        pads.append(brain.step(st(bot, Fighter(x=0), 100 + i)))
    assert any(p.jump for p in pads) or any(p.b and p.ly > 0.5 for p in pads)
    assert all(p.lx <= 0 for p in pads if abs(p.lx) > 0.3)       # vers la scène (à gauche)


def test_real_hitstun_still_does_di_only():
    brain = Brain(PERFECT, seed=3)
    learn_stage(brain, -70, 70, 0)
    bot = Fighter(x=110, y=-20, vy=-1.0, grounded=False, status=S.DAMAGE_FLY, in_hitstun=True,
                  hitstun_left=20, jumps_left=1)
    pad = brain.step(st(bot, Fighter(x=0), 100))
    assert not pad.jump and not pad.b


def test_stage_model_asymmetric_and_offset():
    stage = StageModel()
    for x in range(-30, 121, 3):                    # scène de x=-30 à x=120, sol à y=-35
        stage.observe(Fighter(x=float(x), y=-35.0, grounded=True))
    assert stage.left == pytest.approx(-30, abs=1) and stage.right == pytest.approx(120, abs=1)
    assert stage.floor == -35
    assert stage.offstage(Fighter(x=-45, y=-40, grounded=False))
    assert not stage.offstage(Fighter(x=0, y=-20, grounded=False))    # en l'air au-dessus de la scène
    assert stage.offstage(Fighter(x=135, y=-30, grounded=False))
    assert stage.side(-40) < 0 and stage.side(130) > 0 and stage.side(80) > 0
    assert stage.ledge_x(-1) == pytest.approx(-30, abs=1)


def test_ledge_hang_sets_each_edge_separately():
    stage = StageModel()
    stage.observe(Fighter(x=-62, y=-5, on_ledge=True, grounded=False))
    stage.observe(Fighter(x=92, y=-5, on_ledge=True, grounded=False))
    assert stage.left == pytest.approx(-60, abs=0.5) and stage.right == pytest.approx(90, abs=0.5)


@pytest.mark.parametrize("left,right,floor", [(-70, 70, 0), (-40, 40, 0), (-30, 120, -35),
                                               (-90, 20, 12), (-150, 150, 0)])
@pytest.mark.parametrize("side", [-1, 1])
def test_recovers_back_onstage_on_any_map(left, right, floor, side):
    """Mini-physique : chute, double saut, haut+B. Le bot doit revenir sur la scène sur chaque map."""
    brain = Brain(PERFECT, seed=5)
    learn_stage(brain, left, right, floor)
    edge = right if side > 0 else left
    x, y, vx, vy = edge + side * 45, floor + 10, side * 1.2, 0.0
    jumps, up_b, special_frames = 1, True, 0
    status = S.DAMAGE_FALL
    for i in range(400):
        grounded = left <= x <= right and y <= floor and vy <= 0
        on_ledge = (abs(x - edge) < 6 and floor - 12 < y < floor + 2 and side * (x - edge) >= 0)
        if grounded or on_ledge:
            return
        bot = Fighter(x=x, y=y, vx=vx, vy=vy, grounded=False, status=status, jumps_left=jumps,
                      up_b_available=up_b, helpless=not up_b and special_frames == 0)
        pad = brain.step(st(bot, Fighter(x=(left + right) / 2, y=floor), 100 + i))
        if pad.jump and jumps > 0 and special_frames == 0:
            jumps -= 1
            vy = 3.0
            status = S.JUMP_AERIAL
        if pad.b and pad.ly > 0.5 and up_b and special_frames == 0:
            up_b, special_frames, vy = False, 30, 3.2
            status = S.SPECIAL_HI
        if special_frames:
            special_frames -= 1
            if special_frames == 0:
                status = S.FALL_SPECIAL
        vx = max(-1.3, min(1.3, vx * 0.95 + pad.lx * 0.08))
        vy = max(-2.2, vy - 0.1)
        x, y = x + vx, y + vy
        assert y > floor - 160, f"mort sous la scène à x={x:.0f}"
    pytest.fail(f"jamais revenu : x={x:.0f} y={y:.0f}")


# --- Intouchable et style Fou ------------------------------------------------
class _Reader:
    def __init__(self):
        self.calls = []

    def set_intangible(self, player, on):
        self.calls.append((player, on))
        return True


def test_runner_sends_intangible_only_for_the_bot(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from bot.runner import BotRunner
    from bot.settings import Settings

    class Pad_:
        active, message = True, ""
        def send(self, p): pass
        def release(self): pass

    runner = BotRunner(Settings(slot="2", intangible=True, learning=False), Pad_())
    reader = _Reader()
    runner._sync_commands(reader, 1)
    assert (1, True) in reader.calls and (0, False) in reader.calls and (0, True) not in reader.calls
    reader.calls.clear()
    runner._sync_commands(reader, 2)          # rien n'a changé : pas de réécriture
    assert reader.calls == []
    runner.settings.intangible = False
    runner._sync_commands(reader, 3)
    assert (1, False) in reader.calls


def test_intangible_bot_does_not_waste_time_defending():
    from bot.telemetry import Hitbox
    brain = Brain(PERFECT, seed=1, intangible=True)
    learn_stage(brain, -70, 70, 0)
    hb = Hitbox(x1=-4, y1=6, x2=4, y2=6, radius=5, damage=10, angle=45)
    pad = brain.step(st(Fighter(x=0), Fighter(x=6, status=S.ATTACK_S3, hitboxes=[hb]), 100))
    assert not pad.shield


def test_fou_style_uses_flashy_moves():
    brain = Brain(get_level("5"), seed=7, style="fou")
    learn_stage(brain, -80, 80, 0)
    names = set()
    rng = random.Random(1)
    for i in range(3000):
        brain.step(st(Fighter(x=rng.uniform(-40, 40)), Fighter(x=rng.uniform(-60, 60)), 200 + i))
        if brain.action:
            names.add(brain.action.name)
    flashy = {"dash dance", "RAR bair", "double nair", "JC smash haut", "dair fast fall", "nargue"}
    assert len(names & flashy) >= 4, names
    calm = Brain(get_level("5"), seed=7, style="equilibre")
    learn_stage(calm, -80, 80, 0)
    for i in range(1500):
        calm.step(st(Fighter(x=rng.uniform(-40, 40)), Fighter(x=rng.uniform(-60, 60)), 200 + i))
        assert not (calm.action and calm.action.name in flashy - {"nargue"})
