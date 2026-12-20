"""Stages légaux reconnus, plan de matchup, et réponse aux smashs chargés."""
from bot import constants as S
from bot import matchup as MU
from bot.brain import Brain
from bot.difficulty import LEVELS
from bot.stage import StageModel
from bot.telemetry import Fighter

from tests.test_recovery_real import learn_stage, st

PERFECT = LEVELS["parfait"]


def _hang(stage, x, y=-5.0):
    stage.observe(Fighter(x=x, y=y, on_ledge=True, grounded=False))


def test_final_destination_is_recognised_from_one_ledge():
    stage = StageModel()
    stage.observe(Fighter(x=0, y=0))
    _hang(stage, 88.0)                              # pend à 2 du bord droit (86)
    assert stage.name == "Destination Finale"
    assert stage.left < -80                         # l'autre rebord est déduit (stage symétrique)


def test_battlefield_and_small_battlefield_differ_by_platforms():
    big, small = StageModel(), StageModel()
    for stage in (big, small):
        stage.observe(Fighter(x=0, y=0))
        stage.observe(Fighter(x=-30, y=27))
        _hang(stage, 73.0)
    big.observe(Fighter(x=0, y=54))
    assert big.name == "Battlefield"
    assert small.name == "Petit Battlefield"


def test_small_blast_zones_kill_earlier():
    ys, fd = StageModel(), StageModel()
    ys.name, fd.name = "Yoshi's Story", "Destination Finale"
    assert ys.kill_scale() < 1.0 < fd.kill_scale()


def test_matchup_knows_recoveries_and_weights():
    vs_little_mac = MU.plan(0, MU_KIND_LITTLE_MAC)
    assert vs_little_mac.opp_recovery == "faible" and vs_little_mac.chase > 1.0
    vs_pikachu = MU.plan(0, 7)                      # téléportation : inutile de trop le chasser
    assert vs_pikachu.chase < vs_little_mac.chase
    assert MU.plan(0, 57).own_recovery == "vertical" or MU.plan(57, 0).own_recovery == "grappin"
    # un poids lourd meurt plus tard qu'un poids plume
    assert MU.plan(0, 1).kill_factor > MU.plan(0, 19).kill_factor


MU_KIND_LITTLE_MAC = next(k for k, v in MU.RECOVERY.items() if v == "faible")


def test_breaks_a_charging_smash_up_close():
    brain = Brain(PERFECT, seed=1)
    learn_stage(brain, -70, 70, 0)
    opp = Fighter(x=9, status=S.ATTACK_S4_HOLD, facing=-1, action_frame=5)
    brain.step(st(Fighter(x=0), opp, 300))
    assert brain.doing in ("casse la charge du smash", "sort de la portée du smash",
                           "bouclier (smash chargé)"), brain.doing


def test_does_not_stand_inside_a_charging_smash():
    """Hors de portée de ses coups rapides mais dans celle du smash : il sort, il ne reste pas devant."""
    brain = Brain(LEVELS["moyen"] if "moyen" in LEVELS else PERFECT, seed=3)
    learn_stage(brain, -70, 70, 0)
    pads = []
    for i in range(8):
        opp = Fighter(x=24, status=S.ATTACK_S4_HOLD, facing=-1, action_frame=5 + i)
        pads.append(brain.step(st(Fighter(x=0), opp, 300 + i)))
    assert any(p.lx < 0 or p.shield for p in pads) or brain.doing == "casse la charge du smash", \
        (brain.doing, pads)


def test_goes_behind_a_forward_smash_and_hits():
    brain = Brain(PERFECT, seed=1)
    learn_stage(brain, -70, 70, 0)
    opp = Fighter(x=-10, status=S.ATTACK_S4_HOLD, facing=-1, action_frame=5)   # dos tourné au bot
    brain.step(st(Fighter(x=0), opp, 300))
    assert brain.doing in ("casse la charge du smash", "contourne le smash chargé"), brain.doing


def test_waits_at_the_edge_of_the_smash_range():
    brain = Brain(PERFECT, seed=1)
    learn_stage(brain, -70, 70, 0)
    opp = Fighter(x=40, status=S.ATTACK_S4_HOLD, facing=-1, action_frame=50)   # presque à fond
    pad = brain.step(st(Fighter(x=0), opp, 300))
    assert pad.lx <= 0 and brain.doing != "casse la charge du smash", brain.doing
