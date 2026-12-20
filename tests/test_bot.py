import random

import pytest

from bot import constants as S
from bot.brain import Brain
from bot.difficulty import LEVELS, get_level
from bot.gamepad import Pad
from bot.telemetry import PACKET_SIZE, Fighter, GameState, Hitbox, build_packet, parse_packet

PERFECT = get_level("parfait")


def state(bot: Fighter, opp: Fighter, frame: int = 1) -> GameState:
    return GameState(frame=frame, in_match=True, bot=bot, opp=opp)


def run(brain: Brain, bot: Fighter, opp: Fighter, frames: int = 1) -> Pad:
    pad = Pad()
    for i in range(frames):
        pad = brain.step(state(bot, opp, i))
    return pad


def run_collect(brain: Brain, bot: Fighter, opp: Fighter, frames: int):
    return [brain.step(state(bot, opp, i)) for i in range(frames)]


# --- format binaire partagé avec le plugin ------------------------------------
def test_packet_size_matches_plugin_layout():
    # en-tête 20 + stage 36+6*16 + 2 combattants * (80 + hurtbox 16 + 4 hitboxes * 40)
    v1 = 20 + (36 + 6 * 16) + 2 * (80 + 16 + 4 * 40)
    assert PACKET_SIZE == v1 + 2 * (8 + 8 * 12) + 2 * (4 + 4 * 28)   # + Steve (v2) + projectiles (v3)


def test_packet_roundtrip_and_slot_choice():
    data = build_packet(42, ({"pos_x": -30.0, "percent": 12.0},
                             {"pos_x": 25.0, "status_kind": S.GUARD, "is_shielding": 1}))
    s = parse_packet(data, bot_index=1)
    assert s.frame == 42
    assert s.bot.x == 25.0 and s.bot.shielding
    assert s.opp.x == -30.0 and s.opp.percent == 12.0


def test_bad_magic_is_rejected():
    data = bytearray(build_packet(1, ({}, {})))
    data[0:8] = b"NOPE____"
    assert parse_packet(bytes(data), 0) is None


# --- niveaux ------------------------------------------------------------------
def test_levels_are_ordered_and_perfect_has_no_errors():
    order = ["debutant", "facile", "moyen", "difficile", "expert", "parfait"]
    assert list(LEVELS) == order
    reactions = [LEVELS[k].reaction_min for k in order]
    assert reactions == sorted(reactions, reverse=True)
    p = LEVELS["parfait"]
    assert p.reaction_min == p.reaction_max == 0
    assert p.mistake_rate == 0 and p.stick_noise == 0
    for chance in (p.defend_chance, p.tech_chance, p.di_quality, p.punish_chance,
                   p.edgeguard_chance, p.recovery_skill):
        assert chance == 1.0


def test_get_level_accepts_numbers_and_names():
    assert get_level("6").key == "parfait"
    assert get_level("Moyen").key == "moyen"
    with pytest.raises(KeyError):
        get_level("dieu")


# --- comportements du niveau Parfait -----------------------------------------
def test_perfect_shields_incoming_hitbox():
    brain = Brain(PERFECT, seed=1)
    bot = Fighter(x=0.0)
    opp = Fighter(x=12.0, facing=-1, status=S.ATTACK_S3,
                  hitboxes=[Hitbox(10, 40, 4.0, 8.0, 8.0, 3.0, 8.0)])
    assert run(brain, bot, opp).shield


def test_perfect_parries_when_already_shielding():
    brain = Brain(PERFECT, seed=1)
    bot = Fighter(x=0.0, shielding=True, status=S.GUARD)
    opp = Fighter(x=8.0, facing=-1, status=S.ATTACK_S3,
                  hitboxes=[Hitbox(10, 40, 4.0, 4.0, 8.0, 1.0, 8.0)])
    pad = run(brain, bot, opp)
    assert not pad.shield and brain.doing == "parade parfaite"


def test_spot_dodges_a_grab():
    brain = Brain(PERFECT, seed=1)
    pad = run(brain, Fighter(x=0.0), Fighter(x=10.0, status=S.CATCH, facing=-1))
    assert pad.shield and pad.ly < 0


def test_punishes_landing_lag_with_grab():
    brain = Brain(PERFECT, seed=1)
    pad = run(brain, Fighter(x=0.0, percent=0), Fighter(x=8.0, status=S.LANDING_ATTACK_AIR, percent=20))
    assert pad.grab


def test_kills_with_smash_at_high_percent():
    brain = Brain(PERFECT, seed=1)
    run(brain, Fighter(x=0.0), Fighter(x=8.0, status=S.LANDING_ATTACK_AIR, percent=160))
    assert brain.action and brain.action.name.startswith("smash")
    pads = brain.action.frames
    assert any((p.a and (abs(p.lx) == 1 or p.ly == -1)) or p.cy > 0 for p in pads)   # smash bien tapé


def test_recovers_toward_stage_with_jump_then_up_b():
    """Loin et bas, rien de mesuré : il double saute tout de suite, en dérivant vers la scène."""
    brain = Brain(PERFECT, seed=1)
    bot = Fighter(x=160.0, y=-40.0, vy=-1.5, grounded=False, status=S.FALL, jumps_left=1)
    pads = run_collect(brain, bot, Fighter(x=0.0), 4)
    assert any(p.jump for p in pads), "doit utiliser son double saut"
    assert all(p.lx <= 0 for p in pads), "doit dériver vers la scène"

    brain = Brain(PERFECT, seed=1)
    bot = Fighter(x=130.0, y=-45.0, vy=-1.5, grounded=False, status=S.FALL, jumps_left=0)
    pad = run(brain, bot, Fighter(x=0.0))
    assert pad.b and pad.ly > 0 and pad.lx < 0


def test_techs_before_hitting_the_ground():
    brain = Brain(PERFECT, seed=1)
    for x in (-60.0, 60.0):          # début de match : les persos sont au sol, la map est apprise
        brain.step(state(Fighter(x=x), Fighter(x=-x)))
    bot = Fighter(x=0.0, y=3.0, vy=-2.0, grounded=False, in_hitstun=True, status=S.DAMAGE_FLY,
                  hitstun_left=10)
    assert run(brain, bot, Fighter(x=30.0)).shield


def test_mashes_out_of_grabs():
    brain = Brain(PERFECT, seed=1)
    pads = run_collect(brain, Fighter(status=S.CAPTURE_WAIT), Fighter(x=6, status=S.CATCH_WAIT), 4)
    assert all(p.a or p.b for p in pads)


def test_two_frame_punish_at_ledge():
    brain = Brain(PERFECT, seed=1)
    for _ in range(3):  # apprend où est le rebord
        brain.step(state(Fighter(x=0), Fighter(x=72.0, y=-5, on_ledge=True, grounded=False,
                                                status=S.CLIFF_WAIT)))
    pad = run(brain, Fighter(x=58.0, facing=1),
              Fighter(x=72.0, y=-5, grounded=False, status=S.CLIFF_CATCH_MOVE, two_frame=True))
    assert brain.action and brain.action.name.startswith("smash bas")
    assert any(p.a and p.ly == -1 for p in brain.action.frames)


def test_never_runs_off_stage_in_neutral():
    brain = Brain(PERFECT, seed=3)
    bot = Fighter(x=50.0, facing=1)
    for frame in range(300):
        pad = brain.step(state(bot, Fighter(x=-40.0), frame))
        assert not (pad.lx > 0.9 and not pad.jump), "ne doit pas foncer vers le vide"


# --- les niveaux faibles réagissent vraiment plus lentement -----------------
def test_beginner_reacts_later_than_perfect():
    def frames_to_shield(level_key: str) -> int:
        brain = Brain(get_level(level_key), seed=5)
        calm = Fighter(x=12.0, facing=-1)
        hit = Fighter(x=12.0, facing=-1, status=S.ATTACK_S3,
                      hitboxes=[Hitbox(10, 40, 4.0, 8.0, 8.0, 3.0, 8.0)])
        for i in range(60):
            brain.step(state(Fighter(x=0.0), calm, i))
        for i in range(120):
            if brain.step(state(Fighter(x=0.0), hit, 60 + i)).shield:
                return i
        return 999

    assert frames_to_shield("parfait") == 0
    assert frames_to_shield("difficile") >= 11


# --- robustesse : des milliers de frames aléatoires sans planter -------------
@pytest.mark.parametrize("level_key", list(LEVELS))
def test_brain_survives_random_states(level_key):
    rng = random.Random(level_key)
    statuses = [v for k, v in vars(S).items() if k.isupper() and isinstance(v, int)]
    brain = Brain(get_level(level_key), seed=7)

    def rand_fighter() -> Fighter:
        hb = [Hitbox(5, 45, 4, rng.uniform(-90, 90), rng.uniform(-30, 60),
                     rng.uniform(-90, 90), rng.uniform(-30, 60)) for _ in range(rng.randint(0, 2))]
        return Fighter(x=rng.uniform(-120, 120), y=rng.uniform(-80, 80), vx=rng.uniform(-3, 3),
                       vy=rng.uniform(-3, 3), percent=rng.uniform(0, 200),
                       grounded=rng.random() < 0.6, on_ledge=rng.random() < 0.05,
                       in_hitstun=rng.random() < 0.1, shielding=rng.random() < 0.1,
                       jumps_left=rng.randint(0, 2), status=rng.choice(statuses),
                       action_frame=rng.uniform(0, 40), end_frame=rng.uniform(0, 60),
                       facing=rng.choice([-1.0, 1.0]), two_frame=rng.random() < 0.02,
                       hitboxes=hb, shield_hp=rng.uniform(0, 50))

    for frame in range(3000):
        pad = brain.step(state(rand_fighter(), rand_fighter(), frame))
        assert -1.5 <= pad.lx <= 1.5 and -1.5 <= pad.ly <= 1.5


# --- nouveautés : modes, apprentissage, DDA, stats, t-bag, maps, persos ------
from bot.characters import NAMES, profile
from bot.dda import DifficultyController
from bot.difficulty import HUMAN, interpolate
from bot.learner import OptionLearner
from bot.rewards import recovery_potential, recovery_step_reward
from bot.stage import StageModel
from bot.stats import MatchStats


def test_interpolate_spans_all_levels():
    assert interpolate(0.0).reaction_min == LEVELS["debutant"].reaction_min
    assert interpolate(1.0).reaction_min == 0 and interpolate(1.0).parry
    mid = interpolate(0.5)
    assert LEVELS["parfait"].defend_chance >= mid.defend_chance >= LEVELS["debutant"].defend_chance


def test_human_like_mode_matches_spec():
    assert (HUMAN.reaction_min, HUMAN.reaction_max) == (12, 18)
    assert HUMAN.stick_noise > 0 and HUMAN.combo_quality < 1


def test_dda_raises_level_when_player_dominates():
    dda = DifficultyController(skill=0.5)
    for _ in range(600):
        dda.update(Fighter(stocks=1, percent=120), Fighter(stocks=3, percent=10))
    assert dda.skill > 0.8
    dda = DifficultyController(skill=0.5)
    for _ in range(600):
        dda.update(Fighter(stocks=3, percent=0), Fighter(stocks=1, percent=150))
    assert dda.skill < 0.2


def test_learner_prefers_the_option_that_works(tmp_path):
    learner = OptionLearner()
    rng = random.Random(0)
    for _ in range(40):
        for option, reward in (("bon", 2.0), ("mauvais", -2.0)):
            learner._update("approche", option, reward)
    picks = [learner.choose("approche", ["bon", "mauvais"], [1, 1], rng) for _ in range(200)]
    assert picks.count("bon") > 180
    learner.save(tmp_path / "a.json")
    assert OptionLearner.load(tmp_path / "a.json").best("approche") == "bon"


def test_recovery_reward_shaping():
    stage = StageModel(edge=70)
    far = Fighter(x=130, y=-40, grounded=False)
    near = Fighter(x=80, y=-5, grounded=False)
    assert recovery_potential(near, stage) > recovery_potential(far, stage)
    assert recovery_step_reward(far, near, stage) > 0
    grabbed = Fighter(x=72, y=-5, on_ledge=True, grounded=False)
    assert recovery_step_reward(near, grabbed, stage) > 0.9
    dead = Fighter(x=150, y=-150, grounded=False, stocks=2)
    assert recovery_step_reward(Fighter(x=140, y=-100, grounded=False, stocks=3), dead, stage) < -2


def test_teabag_after_taking_a_stock():
    brain = Brain(PERFECT, seed=1, taunt=True)
    brain.step(state(Fighter(x=0), Fighter(x=200, y=-200, stocks=3, grounded=False)))
    pads = run_collect(brain, Fighter(x=0), Fighter(x=0, y=60, stocks=2, status=S.REBIRTH), 16)
    assert brain.doing in ("t-bag",) or any(p.taunt for p in pads)
    assert sum(1 for p in pads if p.ly < 0) >= 6

    calm = Brain(PERFECT, seed=1, taunt=False)
    calm.step(state(Fighter(x=0), Fighter(stocks=3)))
    pads = run_collect(calm, Fighter(x=0), Fighter(x=0, y=60, stocks=2, status=S.REBIRTH), 16)
    assert calm.doing != "t-bag"


def test_every_fighter_has_a_name():
    for kind in list(range(0, 76)) + list(range(81, 94)):
        assert not profile(kind).name.startswith("Perso #"), kind
    assert len(NAMES) >= 89


def test_stage_learns_edges_and_platforms():
    stage = StageModel()
    for x in range(-80, 81, 2):
        stage.observe(Fighter(x=float(x), y=0.0, grounded=True))
    for x in range(-30, 31, 2):
        stage.observe(Fighter(x=float(x), y=27.0, grounded=True))
    assert stage.edge == 80
    plats = stage.platforms()
    assert len(plats) == 1 and plats[0][0] <= -28 and plats[0][1] >= 28 and plats[0][2] == 27


def test_match_report_spots_habits():
    stats = MatchStats()
    you = Fighter(stocks=3)
    for i in range(700):
        status = S.CLIFF_ESCAPE if i % 50 == 0 else S.WAIT
        stats.observe(state(Fighter(stocks=3), Fighter(stocks=3, status=status), i))
    report = stats.report()
    assert "roulade" in report and "Conseils" in report


@pytest.mark.parametrize("drill", ["remontee", "bouclier", "punition"])
@pytest.mark.parametrize("style", ["equilibre", "agressif", "defensif", "piegeur"])
def test_drills_and_styles_run(drill, style):
    brain = Brain(PERFECT, seed=2, style=style, drill=drill, learner=OptionLearner())
    rng = random.Random(drill + style)
    for i in range(400):
        bot = Fighter(x=rng.uniform(-60, 60), grounded=True)
        opp = Fighter(x=rng.uniform(-60, 60), percent=rng.uniform(0, 150),
                      status=rng.choice([S.WAIT, S.ATTACK_S3, S.LANDING_ATTACK_AIR, S.GUARD]))
        brain.step(state(bot, opp, i))


# --- détection automatique du joueur du bot ---------------------------------
class _FakePad:
    active, message = True, "faux"

    def __init__(self) -> None:
        self.lx = 0.0

    def send(self, pad) -> None:
        self.lx = pad.lx

    def release(self) -> None:
        self.lx = 0.0


class _FakeReader:
    """Faux Ryujinx : c'est le joueur `controlled` (0 ou 1) qui obéit à la manette virtuelle."""

    def __init__(self, pad: _FakePad, controlled: int, bot_index: int) -> None:
        self.pad, self.controlled, self.bot_index = pad, controlled, bot_index
        self.xs = [-30.0, 30.0]
        self.frame = 0

    def wait_next_frame(self, timeout: float = 0.1):
        self.frame += 1
        self.xs[self.controlled] += self.pad.lx * 1.5
        me, other = self.xs[self.bot_index], self.xs[1 - self.bot_index]
        return state(Fighter(x=me), Fighter(x=other), self.frame)


@pytest.mark.parametrize("controlled", [0, 1])
def test_runner_finds_which_player_is_the_bot(controlled, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from bot.runner import BotRunner
    from bot.settings import Settings

    pad = _FakePad()
    runner = BotRunner(Settings(slot="auto", learning=False), pad)
    reader = _FakeReader(pad, controlled, runner.bot_index)
    runner._detect_slot(reader)
    assert runner._slot_known
    assert runner.bot_index == controlled and reader.bot_index == controlled
    assert runner.status.bot_player == controlled + 1


def test_runner_waits_when_nobody_moves(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from bot.runner import BotRunner
    from bot.settings import Settings

    pad = _FakePad()
    runner = BotRunner(Settings(slot="auto", learning=False), pad)
    reader = _FakeReader(pad, 0, runner.bot_index)
    reader.pad = _FakePad()          # la manette n'est reliée à personne (menu, pause...)
    runner._detect_slot(reader)
    assert not runner._slot_known


def test_black_box_trace_is_written(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from bot.runner import BotRunner
    from bot.settings import Settings

    runner = BotRunner(Settings(slot="2", learning=False), _FakePad())
    for i in range(5):
        st = state(Fighter(x=90, y=-30, grounded=False), Fighter(), i)
        runner._record(st, runner.brain.step(st))
    path = runner.save_trace()
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("frame;") and len(lines) == 6
    assert lines[-1].split(";")[18] == "1"      # hors_scene détecté


# --- projectiles (paquet version 3) -------------------------------------------
def test_projectiles_are_read_from_the_packet():
    data = build_packet(7, ({"pos_x": 0.0}, {"pos_x": 50.0}),
                        projectiles=([], [{"x": 30.0, "y": 5.0, "vx": -2.0, "radius": 3.0, "damage": 6.0}]))
    s = parse_packet(data, bot_index=0)
    assert len(s.opp_projectiles) == 1 and s.opp_projectiles[0].vx == -2.0
    assert s.bot_projectiles == []


def test_older_plugin_packets_still_parse():
    from bot.telemetry import PACKET_V2_SIZE
    data = bytearray(build_packet(3, ({"pos_x": 4.0}, {})))
    data[8:12] = (2).to_bytes(4, "little")              # version 2 : Steve, sans projectiles
    s = parse_packet(bytes(data[:PACKET_V2_SIZE]), 0)
    assert s is not None and s.bot.x == 4.0 and s.opp_projectiles == []


def test_bot_shields_or_jumps_an_incoming_projectile():
    from bot.telemetry import Projectile
    brain = Brain(PERFECT, seed=1)
    for x in (-60.0, 60.0):
        brain.step(state(Fighter(x=x), Fighter(x=-x)))
    brain.action = None
    st = GameState(frame=50, in_match=True, bot=Fighter(x=0.0), opp=Fighter(x=80.0),
                   opp_projectiles=[Projectile(x=10.0, y=6.0, vx=-3.0, radius=3.0, damage=8.0)])
    pad = brain.step(st)
    assert pad.shield or pad.jump or brain.doing in ("bouclier", "parade parfaite", "saut"), brain.doing


def test_projectile_flying_away_is_ignored():
    from bot.telemetry import Projectile
    brain = Brain(PERFECT, seed=1)
    brain.opp_shots = [Projectile(x=10.0, y=6.0, vx=3.0)]
    assert brain._projectile_threat(Fighter(x=0.0), 10) is None
    brain.opp_shots = [Projectile(x=10.0, y=6.0, vx=-3.0)]
    assert brain._projectile_threat(Fighter(x=0.0), 10) is not None
