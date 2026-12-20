"""Remontée dans les conditions réelles du jeu : culbute après éjection, maps décalées/asymétriques."""

import random

import pytest

from bot import constants as S
from bot.brain import Brain
from bot.difficulty import LEVELS, get_level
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
    brain.action = None          # le scénario commence avec un bot libre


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
    # il agit : il remonte (saut, haut+B) ou dérive déjà vers la scène en gardant ses ressources
    assert any(p.jump or (p.b and p.ly > 0.5) or p.lx < -0.5 for p in pads)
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


# --- invincibilité et étourdissements ----------------------------------------
@pytest.mark.parametrize("status", [S.BURY, S.ICE, S.DAMAGE_SLEEP, S.DAMAGE_SONG, S.FURAFURA])
def test_charged_smash_on_long_stun(status):
    brain = Brain(PERFECT, seed=2)
    learn_stage(brain, -70, 70, 0)
    names = []
    for i in range(30):
        brain.step(st(Fighter(x=0), Fighter(x=9, status=status, percent=80), 200 + i))
        if brain.action:
            names.append(brain.action.name)
    assert any("chargé" in n for n in names), names


def test_does_not_attack_an_invincible_opponent():
    brain = Brain(PERFECT, seed=2)
    learn_stage(brain, -70, 70, 0)
    for i in range(40):
        pad = brain.step(st(Fighter(x=0), Fighter(x=8, status=S.WAIT, invincible=True), 200 + i))
        assert not (pad.a or pad.grab or pad.cx or pad.cy), brain.doing


@pytest.mark.parametrize("status", [S.BURY, S.SWALLOWED, S.CATCHED_GANON, S.DAMAGE_SLEEP, S.ICE])
def test_bot_mashes_out_of_every_stun(status):
    brain = Brain(PERFECT, seed=2)
    pads = [brain.step(st(Fighter(x=0, status=status), Fighter(x=10), i)) for i in range(6)]
    assert sum(1 for p in pads if p.a or p.b or p.jump or abs(p.lx) > 0.5) >= 3


# le spécial côté loin du bord : tests/test_physics.py (monde simulé en mouvement)


def test_angled_up_b_points_at_the_ledge():
    from bot import actions as A
    flat = A.up_b(1.0, 0.9).frames[0]
    steep = A.up_b(1.0, 0.1).frames[0]
    assert flat.lx > steep.lx and flat.b and steep.b


def test_no_stick_drift_on_unused_axis():
    brain = Brain(get_level("humain"), seed=9)
    for _ in range(2000):
        pad = brain._noise(A_pad(ly=-1.0))
        assert pad.lx == 0.0
        pad = brain._noise(A_pad(lx=1.0))
        assert pad.ly == 0.0 and pad.lx > 0
        assert brain._noise(A_pad()).lx == 0.0


def A_pad(**kw):
    from bot.gamepad import Pad
    return Pad(**kw)


# --- mémoire des attaques -----------------------------------------------------
def _fsmash_frames(x=10.0, facing=-1.0, kind=2):
    """Smash avant de Link vers la gauche : démarrage 12 frames, hitbox jusqu'à 22 devant lui."""
    from bot.telemetry import Hitbox
    out = []
    for f in range(1, 25):
        hbs = []
        if 12 <= f <= 15:
            hbs = [Hitbox(damage=17, angle=361, radius=5, x1=x + facing * 6, y1=8, x2=x + facing * 17, y2=8)]
        out.append(Fighter(x=x, facing=facing, kind=kind, status=S.ATTACK_S4, action_frame=float(f),
                           end_frame=45, hitboxes=hbs))
    return out


def test_attack_book_learns_reach_and_startup(tmp_path):
    from bot.attackbook import AttackBook
    book = AttackBook()
    for f in _fsmash_frames():
        book.observe(f)
    info = book.get(2, S.ATTACK_S4)
    assert info.startup == 12 and info.front == pytest.approx(22) and info.damage == 17
    assert book.get(2, S.ATTACK_S4_HOLD) is info            # la charge = même attaque
    book.save(tmp_path / "a.json")
    assert len(AttackBook.load(tmp_path / "a.json")) == 1


def test_known_attack_is_blocked_before_its_hitbox_appears():
    from bot.attackbook import AttackBook
    book = AttackBook()
    for f in _fsmash_frames():
        book.observe(f)
    brain = Brain(PERFECT, seed=1, attacks=book)
    learn_stage(brain, -70, 70, 0)
    frames = _fsmash_frames()
    reacted_at = None
    for i, opp in enumerate(frames[:12]):              # aucune hitbox pendant ces frames
        pad = brain.step(st(Fighter(x=-2.0), replace_hit(opp), 300 + i))
        if pad.shield and reacted_at is None:
            reacted_at = i + 1
    assert reacted_at is not None and reacted_at < 12, reacted_at
    out_of_range = Brain(PERFECT, seed=1, attacks=book)
    learn_stage(out_of_range, -70, 70, 0)
    for i, opp in enumerate(frames[:11]):
        assert not out_of_range.step(st(Fighter(x=-40.0), replace_hit(opp), 300 + i)).shield


def replace_hit(f):
    from dataclasses import replace
    return replace(f, hitboxes=[])


def test_punishes_or_escapes_a_charging_smash():
    brain = Brain(PERFECT, seed=1)
    learn_stage(brain, -70, 70, 0)
    brain.step(st(Fighter(x=0), Fighter(x=9, status=S.ATTACK_S4_HOLD, facing=-1), 300))
    assert brain.doing in ("casse la charge du smash", "sort de la portée du smash", "bouclier (smash chargé)")


# --- bilan de fin de match ---------------------------------------------------
class _EndingReader:
    """Faux Ryujinx : 700 frames de combat, l'adversaire perd ses 3 vies, puis plus rien (résultats).
    Comme le vrai plugin, il ne relit plus les vies après « GAME! » : la dernière mort ne se voit
    que par l'état « mort ». Avec dead=False, rien ne tombe : c'est une pause."""

    def __init__(self, bot_index=1, dead=True):
        self.bot_index, self.address, self.n, self.dead = bot_index, 1, 0, dead

    def wait_next_frame(self, timeout=0.25):
        import time as _t
        from bot import constants as S
        self.n += 1
        if self.n > 700:
            _t.sleep(0.01)
            return None
        stocks = 3 if self.n < 300 or not self.dead else (2 if self.n < 500 else 1)
        status = S.DEAD if self.dead and self.n > 690 else 0
        opp = Fighter(x=20, percent=self.n / 10, stocks=stocks, status=status)
        return st(Fighter(x=-20, stocks=3), opp, self.n)

    def read(self):
        return None

    def set_intangible(self, *a):
        return True

    def close(self):
        pass


def test_report_is_written_when_frames_stop(tmp_path, monkeypatch):
    import time as _t
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from bot.runner import BotRunner
    from bot.settings import Settings

    class Pad_:
        active, message = True, ""
        def send(self, p): pass
        def release(self): pass
        def press_raw(self, *b): pass

    reports = []
    runner = BotRunner(Settings(slot="2", learning=False), Pad_(), reader_factory=lambda i: _EndingReader(i),
                       on_report=reports.append)
    runner.start()
    deadline = _t.monotonic() + 15
    while not reports and _t.monotonic() < deadline:
        _t.sleep(0.05)
    runner.stop()
    assert reports, runner.status.message
    assert "Vainqueur : bot" in reports[0]
    assert "bot 3 - 0 toi" in reports[0]
    assert list((tmp_path / "BotSSBU" / "bilans").glob("match_*.txt"))
    from bot.database import BotDatabase
    summary = BotDatabase(tmp_path / "BotSSBU" / "bot.db").summary()
    assert summary["matchs"] == 1 and summary["victoires_bot"] == 1


def test_a_pause_does_not_end_the_match(tmp_path, monkeypatch):
    """Le jeu en pause n'envoie plus de frames : ce n'est PAS la fin du match (sinon bilan faux)."""
    import time as _t
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from bot.runner import BotRunner
    from bot.settings import Settings

    class Pad_:
        active, message = True, ""
        def send(self, p): pass
        def release(self): pass
        def press_raw(self, *b): pass

    reports = []
    runner = BotRunner(Settings(slot="2", learning=False), Pad_(),
                       reader_factory=lambda i: _EndingReader(i, dead=False), on_report=reports.append)
    runner.start()
    _t.sleep(4.5)
    runner.stop()
    assert not reports


# --- plateformes ---------------------------------------------------------------
def _battlefield(brain):
    learn_stage(brain, -70, 70, 0)
    for i, x in enumerate(range(-50, -10, 3)):        # plateforme gauche y=27, de -50 à -14
        brain.step(st(Fighter(x=0), Fighter(x=float(x), y=27.0), 50 + i))


def test_follows_opponent_onto_a_platform():
    brain = Brain(PERFECT, seed=3)
    _battlefield(brain)
    pads = [brain.step(st(Fighter(x=0, y=0), Fighter(x=-32, y=27), 200 + i)) for i in range(30)]
    assert any(p.jump for p in pads), brain.doing
    assert brain.doing in ("monte sur ta plateforme", "frappe sous la plateforme") or \
        (brain.action and brain.action.name == "monte sur la plateforme") or any(p.lx < 0 for p in pads)


def test_no_ground_smash_at_someone_on_a_platform_above():
    brain = Brain(PERFECT, seed=3)
    _battlefield(brain)
    run_names = []
    for i in range(20):
        brain.step(st(Fighter(x=-30, y=0), Fighter(x=-28, y=27, status=S.LANDING_ATTACK_AIR, percent=170),
                      200 + i))
        if brain.action:
            run_names.append(brain.action.name)
    assert not any(n.startswith(("smash avant", "smash bas", "chope", "jab")) for n in run_names), run_names


def test_ground_below_finds_the_platform():
    brain = Brain(PERFECT, seed=3)
    _battlefield(brain)
    assert brain.stage.ground_below(-32, 40) == pytest.approx(27, abs=1)
    assert brain.stage.ground_below(30, 40) == pytest.approx(0, abs=1)


# --- 2-frame ---------------------------------------------------------------------
def test_two_frame_is_launched_before_the_ledge_grab():
    """Il remonte en haut+B vers le rebord droit : le smash bas doit partir ~6 frames avant l'accroche."""
    brain = Brain(PERFECT, seed=1)
    learn_stage(brain, -70, 70, 0)
    launched_at = None
    x, y = 95.0, -40.0
    for i in range(40):
        opp = Fighter(x=x, y=y, vx=-0.9, vy=1.4, grounded=False, status=S.SPECIAL_HI)
        brain.step(st(Fighter(x=60.0, facing=1), opp, 300 + i))
        if brain.action and brain.action.name.startswith("smash bas") and launched_at is None:
            launched_at = i
        x, y = x - 0.9, y + 1.4
    assert launched_at is not None, brain.doing
    # frame d'accroche prévue : quand il entre dans la zone du rebord
    grab = next(t for t in range(40) if abs((95 - 0.9 * t) - 73) < 7 and -22 < (-40 + 1.4 * t) < 4)
    assert 3 <= grab - launched_at <= 8, (grab, launched_at)


# --- réapparition invincible ------------------------------------------------------
def test_drops_off_the_respawn_platform_right_away():
    brain = Brain(PERFECT, seed=1)
    learn_stage(brain, -70, 70, 0)
    pads = [brain.step(st(Fighter(x=0, y=40, status=S.REBIRTH, grounded=True, invincible=True),
                          Fighter(x=30), 100 + i)) for i in range(12)]
    assert any(p.ly < -0.5 for p in pads), brain.doing
    assert any(p.ly == 0 for p in pads)          # relâché entre deux appuis, sinon le jeu l'ignore


def test_invincible_bot_attacks_instead_of_shielding():
    brain = Brain(PERFECT, seed=1)
    learn_stage(brain, -70, 70, 0)
    for i in range(10):
        pad = brain.step(st(Fighter(x=0, invincible=True),
                            Fighter(x=40, status=S.ATTACK_S4_HOLD), 100 + i))
        assert not pad.shield, brain.doing


# --- disjoint ------------------------------------------------------------------------
def _sword_book():
    from bot.attackbook import AttackBook, AttackInfo
    book = AttackBook()
    book.attacks["19:%d" % S.ATTACK_S3] = AttackInfo(7, 30, 2, 15, 0, 10, 5)   # ftilt à épée : 30 de portée
    return book


def test_poke_range_sees_the_sword():
    assert _sword_book().poke_range(19) == pytest.approx(30)
    assert _sword_book().poke_range(2) is None


def test_stays_out_of_sword_range():
    brain = Brain(PERFECT, seed=2, attacks=_sword_book())
    learn_stage(brain, -70, 70, 0)
    pads = [brain.step(st(Fighter(x=0, kind=2), Fighter(x=26, kind=19), 100 + i)) for i in range(3)]
    assert all(p.lx <= 0 for p in pads) and any(p.lx < 0 or p.shield for p in pads), (brain.doing, pads)


# --- prédire ce qui touche et ce qui ne touche pas -------------------------------------
def _book_with_ftilt():
    from bot.attackbook import AttackBook, AttackInfo
    book = AttackBook()
    book.attacks["2:%d" % S.ATTACK_S3] = AttackInfo(8, 18, 2, 15, 0, 9, 4)   # ftilt : 18 devant
    return book


def test_knows_an_attack_will_miss_and_does_not_shield():
    book = _book_with_ftilt()
    brain = Brain(PERFECT, seed=1, attacks=book)
    learn_stage(brain, -70, 70, 0)
    opp = Fighter(x=0, kind=2, status=S.ATTACK_S3, facing=1, action_frame=1)
    bot = Fighter(x=30, kind=7)          # 30 de distance : le ftilt (18) ne l'atteint pas
    assert book.will_hit(bot, opp) is False
    pad = brain.step(st(bot, opp, 100))
    assert not pad.shield


def test_knows_an_attack_will_hit():
    book = _book_with_ftilt()
    opp = Fighter(x=0, kind=2, status=S.ATTACK_S3, facing=1, action_frame=1)
    assert book.will_hit(Fighter(x=14), opp) is True
    assert book.will_hit(Fighter(x=-14), opp) is False      # derrière lui : le coup part de l'autre côté
    assert book.will_hit(Fighter(x=26, vx=-2.0), opp) is True  # il court dedans


# --- t-bag -> furie -------------------------------------------------------------------
def _tbag(brain, start=200, stocks=3):
    i = start
    for _ in range(3):
        for status in (S.SQUAT, S.SQUAT_WAIT, S.SQUAT_WAIT, 0, 0):
            brain.step(st(Fighter(x=0, stocks=3), Fighter(x=15, status=status, stocks=stocks), i))
            i += 1
    return i


def test_tbag_triggers_rage_until_the_bot_takes_a_stock():
    brain = Brain(LEVELS["facile"], seed=1)
    learn_stage(brain, -70, 70, 0)
    _tbag(brain)
    assert brain.rage and brain.intangible and brain.level.label == LEVELS["parfait"].label
    brain.set_level(LEVELS["moyen"])                       # le Coaching ne le calme pas
    assert brain.level.label == LEVELS["parfait"].label
    brain.step(st(Fighter(x=0, stocks=3), Fighter(x=15, stocks=2), 400))   # il te prend une vie
    assert not brain.rage and not brain.intangible
    assert brain.level.label == LEVELS["moyen"].label


def test_crouching_once_is_not_a_tbag():
    brain = Brain(LEVELS["facile"], seed=1)
    learn_stage(brain, -70, 70, 0)
    for i, status in enumerate((S.SQUAT, S.SQUAT_WAIT, 0, 0)):
        brain.step(st(Fighter(x=0), Fighter(x=15, status=status), 200 + i))
    assert not brain.rage


def test_tbag_punishment_can_be_turned_off():
    brain = Brain(LEVELS["facile"], seed=1)
    brain.punish_tbag = False
    learn_stage(brain, -70, 70, 0)
    _tbag(brain)
    assert not brain.rage
