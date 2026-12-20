"""Remontée testée en mouvement : un petit monde simulé applique les entrées du bot frame par frame.

Le monde a SA physique (parfois pire que ce que le bot croit) : le bot doit remonter quand même,
sans gaspiller ses ressources trop tôt, et sans se jeter hors de la scène quand il ne peut pas revenir.
"""

import random
from dataclasses import replace

import pytest

from bot import constants as S
from bot import physics as PH
from bot.brain import Brain
from bot.difficulty import get_level
from bot.telemetry import Fighter, GameState

PERFECT = get_level("6")
LEFT, RIGHT, FLOOR = -70.0, 70.0, 0.0


def st(bot, opp, frame):
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def learn_stage(brain):
    for i in range(40):
        x = LEFT + (RIGHT - LEFT) * i / 39
        brain.step(st(Fighter(x=x, y=FLOOR), Fighter(x=0, y=FLOOR), i))
    brain.action = None


class World:
    """Juste assez de Smash pour une remontée : dérive, gravité, double saut, haut+B, spécial côté."""

    def __init__(self, p: PH.CharPhysics, f: Fighter, side_b: bool = False):
        self.p, self.f, self.side_b = p, f, side_b
        self.move = None
        self.prev_jump = False
        self.prev_b = False
        self.result = None
        self.used = []

    def step(self, pad) -> None:
        p, f = self.p, self.f
        x, y, vx, vy = f.x, f.y, f.vx, f.vy
        status, helpless = f.status, f.helpless
        jumps, up_b = f.jumps_left, f.up_b_available
        if self.move is None and not helpless:
            if pad.jump and not self.prev_jump and jumps > 0:
                jumps -= 1
                vy, status = p.dj_speed, S.JUMP_AERIAL
                self.used.append("dj")
            elif pad.b and not self.prev_b and pad.ly > 0.5 and up_b:
                up_b = False
                n = p.up_b_frames
                d = 1.0 if pad.lx > 0 else -1.0 if pad.lx < 0 else 0.0
                self.move = ["up_b", n, d * p.up_b_dx / n, p.up_b_rise / n]
                status = S.SPECIAL_HI
                self.used.append("up_b")
            elif pad.b and not self.prev_b and abs(pad.lx) > 0.5 and self.side_b:
                self.side_b = False
                n = p.side_b_frames
                self.move = ["side_b", n, (1 if pad.lx > 0 else -1) * p.side_b_dx / n, 0.0]
                status = S.SPECIAL_S
                self.used.append("side_b")
        self.prev_jump, self.prev_b = pad.jump, pad.b
        during_up_b = False
        if self.move is not None:
            name, n, mdx, mdy = self.move
            x, y = x + mdx, y + mdy
            vx, vy = mdx, mdy
            during_up_b = name == "up_b"
            self.move[1] -= 1
            if self.move[1] <= 0:
                self.move = None
                if name == "up_b":
                    helpless, status = True, S.FALL_SPECIAL
                else:
                    status = S.FALL
                vy = 0.0
        else:
            target = pad.lx * p.air_speed * (0.7 if helpless else 1.0)
            vx = min(target, vx + p.air_accel) if vx < target else max(target, vx - p.air_accel)
            vy = max(-p.max_fall, vy - p.gravity)
            x, y = x + vx, y + vy
            if status == S.JUMP_AERIAL and vy < 0:
                status = S.FALL_AERIAL
        side = 1.0 if x > 0 else -1.0
        edge = RIGHT if side > 0 else LEFT
        out = (x - edge) * side
        if -PH.GRAB_IN <= out <= PH.GRAB_OUT - 2 and FLOOR - PH.GRAB_LOW + 2 <= y <= FLOOR + PH.GRAB_HIGH \
                and (vy <= 0 or during_up_b):
            self.result = "rebord"
        elif out < -PH.GRAB_IN and FLOOR - 4 <= y <= FLOOR + 1 and vy <= 0:
            self.result = "scène"
        elif y < FLOOR - 140:
            self.result = "mort"
        self.f = replace(f, x=x, y=y, vx=vx, vy=vy, status=status, helpless=helpless,
                         jumps_left=jumps, up_b_available=up_b, grounded=False)


def play(brain, world, frames=400):
    for i in range(frames):
        pad = brain.step(st(world.f, Fighter(x=0, y=FLOOR), 100 + i))
        world.step(pad)
        if world.result:
            return world.result
    return "perdu"


def fresh(kind=0, seed=1):
    brain = Brain(PERFECT, seed=seed)
    learn_stage(brain)
    return brain


# ------------------------------------------------------------- le planificateur seul
def test_planner_waits_when_close_and_acts_when_far():
    p = PH.CharPhysics.prior(0)
    near = PH.advise(PH.Body(78, 5, 0, 0, 1, True, False), p, RIGHT, FLOOR, 1.0)
    assert near.safe and near.act is None and near.slack > 0
    far = PH.advise(PH.Body(200, -60, 0, -1.5, 1, True, False), p, RIGHT, FLOOR, 1.0)
    assert far.act is not None


def test_tracker_learns_gravity_and_up_b_from_play():
    tracker = PH.PhysicsTracker()
    truth = PH.CharPhysics(gravity=0.12, max_fall=2.0, up_b_rise=80, up_b_dx=10, up_b_frames=30)
    w = World(truth, Fighter(x=100, y=60, grounded=False, status=S.FALL, kind=5))
    from bot.gamepad import Pad
    for i in range(120):
        w.step(Pad(lx=-1.0, ly=1.0, b=(i == 60)))
        tracker.observe(w.f)
    p = tracker.get(5)
    assert abs(p.gravity - 0.12) < 0.02
    assert abs(p.up_b_rise - 80) < 12
    assert p.samples > 0


def test_physics_survives_a_save_and_reload():
    t = PH.PhysicsTracker()
    t.get(3).gravity = 0.2
    t.get(3).samples = 5
    t2 = PH.PhysicsTracker(t.export())
    assert t2.get(3).gravity == 0.2


# ------------------------------------------------------------- le bot dans le monde simulé
@pytest.mark.parametrize("x,y,vx,vy,jumps", [
    (95, -20, 0.5, -1.5, 1),       # juste dehors, un peu bas
    (110, 10, 1.2, 1.0, 1),        # éjecté vers l'extérieur et vers le haut
    (130, -10, 0.8, 0.0, 1),       # loin
    (80, -25, 0.0, -1.5, 0),       # sans double saut, sous le rebord
    (100, 40, 0.0, 0.0, 1),        # haut au-dessus du vide
])
def test_bot_recovers_in_motion(x, y, vx, vy, jumps):
    brain = fresh()
    f = Fighter(x=x, y=y, vx=vx, vy=vy, grounded=False, status=S.FALL, jumps_left=jumps)
    w = World(PH.CharPhysics.prior(0), f)
    assert play(brain, w) in ("rebord", "scène"), brain.doing


def test_bot_keeps_resources_when_it_can():
    """Juste à côté du bord, au-dessus : il ne gaspille ni double saut ni haut+B."""
    brain = fresh()
    w = World(PH.CharPhysics.prior(0), Fighter(x=76, y=12, grounded=False, status=S.FALL, jumps_left=1))
    assert play(brain, w) in ("rebord", "scène")
    assert "up_b" not in w.used


def test_recovers_even_if_the_real_up_b_is_weaker_than_expected():
    """Avant toute mesure, sa marge couvre un haut+B 15 % plus faible que prévu."""
    truth = PH.CharPhysics.prior(0)
    truth.up_b_rise *= 0.85
    truth.up_b_dx *= 0.85
    for start in [(100, -15, 0.6, -1.0, 1), (115, 0, 1.0, 0.5, 1), (85, -30, 0, -1.6, 0)]:
        brain = fresh()
        x, y, vx, vy, j = start
        w = World(truth, Fighter(x=x, y=y, vx=vx, vy=vy, grounded=False, status=S.FALL, jumps_left=j))
        assert play(brain, w) in ("rebord", "scène"), (start, brain.doing)


@pytest.mark.parametrize("kind", [7, 52, 41])        # Fox, Little Mac, Sonic
def test_far_horizontal_recovery_uses_side_b(kind):
    """Trop loin pour le haut+B seul : il faut le spécial côté."""
    brain = fresh()
    p = PH.CharPhysics.prior(kind)
    w = World(p, Fighter(x=185, y=5, vx=0.0, vy=-0.3, grounded=False, kind=kind, jumps_left=0,
                         status=S.FALL), side_b=True)
    assert play(brain, w) in ("rebord", "scène")
    assert "side_b" in w.used


def test_random_knockbacks_mostly_recover():
    """Des éjections au hasard d'où une remontée est possible : il revient à chaque fois."""
    rng = random.Random(7)
    p = PH.CharPhysics.prior(0)
    tried = saved = 0
    while tried < 25:
        x, y = rng.uniform(75, 140), rng.uniform(-30, 40)
        vx, vy = rng.uniform(0, 1.5), rng.uniform(-1.5, 1.5)
        body = PH.Body(x, y, vx, vy, 1, True, False)
        if not PH.advise(body, p, RIGHT, FLOOR, 1.0, margin=8).safe:
            continue                    # même parfait, on ne revient pas de là
        tried += 1
        brain = fresh(seed=tried)
        w = World(p, Fighter(x=x, y=y, vx=vx, vy=vy, grounded=False, status=S.FALL, jumps_left=1))
        saved += play(brain, w) in ("rebord", "scène")
    assert saved == tried


def test_does_not_drop_from_ledge_into_an_aerial_without_a_way_back():
    brain = fresh()
    brain.char = brain.char.__class__(0, "x", 0.7)
    bot = Fighter(x=72, y=-5, grounded=False, on_ledge=True, status=S.CLIFF_WAIT, jumps_left=0,
                  up_b_available=False)
    assert not brain._can_return(replace(bot, on_ledge=False, vy=-1.0), after=20)


def test_survival_di_is_perpendicular_to_the_launch():
    # éjecté à l'horizontale vers la droite (scène à gauche) : DI vers le haut
    lx, ly = Brain._survival_di(Fighter(vx=4.0, vy=0.0), center=-1.0)
    assert ly > 0.9 and abs(lx) < 0.1
    # éjecté tout droit vers le haut : DI vers la scène
    lx, ly = Brain._survival_di(Fighter(vx=0.0, vy=4.0), center=-1.0)
    assert lx < -0.9


def test_a_recovery_frame_stays_fast():
    import time
    brain = fresh()
    f = Fighter(x=140, y=-35, vx=1.0, vy=-1.0, grounded=False, status=S.FALL, jumps_left=1)
    t = time.perf_counter()
    for i in range(30):
        brain.step(st(f, Fighter(x=0), 500 + i))
    assert (time.perf_counter() - t) / 30 < 0.010       # bien moins qu'une frame (16,7 ms)
