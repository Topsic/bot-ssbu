"""
Le cerveau du bot : à chaque frame, il lit l'état du jeu et choisit quoi appuyer.

Ordre des priorités (de la plus urgente à la moins urgente) :
  1. impossible d'agir      -> DI, tech, mash pour sortir d'une chope
  2. action déjà lancée     -> on la termine (une attaque ne s'annule pas)
  3. accroché au rebord     -> choisir une option de remontée
  4. hors de la scène       -> remonter (double saut, haut+B, esquive)
  5. une attaque arrive     -> bouclier / parade / esquive
  6. bouclier touché        -> punir hors bouclier
  7. ouverture adverse      -> punir (smash si ça tue, sinon chope ou combo)
  8. adversaire hors scène  -> garder le rebord
  9. sinon                  -> jeu neutre (espacement, approches, pression)

La difficulté contrôle le retard de réaction, la fréquence des décisions et la
probabilité de réussir chacune de ces étapes. Le style change les préférences,
un entraînement (drill) force un comportement précis, et l'apprentissage en direct
(learner.py) ajuste les choix selon ce qui marche contre l'adversaire.
"""

from __future__ import annotations

import math
import random
from collections import Counter, deque
from dataclasses import replace
from typing import Callable, Deque, Dict, List, Optional, Tuple

from . import actions as A
from . import constants as S
from .attackbook import AttackBook
from . import hitcheck as hc
from . import spacing as SP
from .journal import MatchJournal
STEVE = 88       # Steve / Alex / Zombie / Enderman
BLOCK_RESERVE = 3   # Steve garde toujours de quoi poser 3 blocs pour remonter
DEFAULT_STARTUP = {m: r.startup + (3 if m in ("nair", "fair", "bair", "uair", "dair") else 0)
                   for m, r in hc.DEFAULT.items()}
from .actions import Action
from .characters import CharacterProfile, profile
from .difficulty import Difficulty
from .gamepad import NEUTRAL, Pad
from .learner import OptionLearner
from . import physics as PH
from .profiler import OpponentProfile
from .stage import StageModel
from . import matchup as MU
from .telemetry import Fighter, GameState

BUSY_STATES = (S.ATTACKS | S.DODGES | S.GRABS
               | {S.LANDING_ATTACK_AIR, S.LANDING_FALL_SPECIAL, S.GUARD_OFF, S.JUMP_SQUAT,
                  S.CATCH_ATTACK, S.THROW, S.PASSIVE, S.PASSIVE_FB, S.DOWN_STAND,
                  S.DOWN_STAND_FB, S.DOWN_STAND_ATTACK, S.CLIFF_CLIMB, S.CLIFF_ATTACK,
                  S.CLIFF_ESCAPE, S.CLIFF_JUMP1, S.CLIFF_JUMP2, S.CLIFF_JUMP3})
HOLDING = {S.CATCH_WAIT, S.CATCH_PULL, S.CATCH_DASH_PULL}

RUN_SPEED = 2.0       # unités par frame, valeur moyenne d'un dash
HURT_RADIUS = 5.5     # demi-largeur approximative d'un perso
SMASH_CHARGE_MAX = 60  # un smash se charge au plus 60 frames, puis part tout seul
SMASH_CANCEL_FRAMES = 7  # devant un smash chargé, seuls les coups plus rapides que ça le cassent

# Styles : (bonus d'agressivité, multiplicateurs de poids des options de neutre)
STYLES: Dict[str, Tuple[float, Dict[str, float]]] = {
    "equilibre": (0.0, {}),
    "agressif": (0.25, {"aerial": 1.8, "dash_grab": 1.5, "wait": 0.3, "dash_back": 0.3,
                        "jab": 1.3, "nair": 1.5}),
    "defensif": (-0.25, {"aerial": 0.6, "dash_grab": 0.6, "wait": 2.0, "dash_back": 2.0,
                         "walk": 1.3, "ftilt": 1.5}),
    "piegeur": (-0.1, {"wait": 1.8, "dash_back": 1.5, "dash_grab": 1.4, "dtilt": 1.6}),
    # techniques spectaculaires : ces options valent 0 dans les autres styles
    "fou": (0.35, {"dash_dance": 1.0, "rar": 1.0, "double_nair": 1.0, "jc_usmash": 1.0, "ff_dair": 1.0,
                   "taunt": 1.0, "wait": 0.2, "walk": 0.4, "aerial": 1.3}),
}
FLASHY = ("dash_dance", "rar", "double_nair", "jc_usmash", "ff_dair", "taunt")
STYLE_LABELS = {"equilibre": "Équilibré", "agressif": "Agressif", "defensif": "Défensif",
                "piegeur": "Piégeur (attend ton erreur)", "fou": "Fou (techniques de malade)"}

# Entraînements ciblés : le bot ne fait qu'une chose pour que tu travailles un point précis
DRILLS = {
    None: "Aucun (vrai combat)",
    "remontee": "Remontée : il t'éjecte et garde le rebord",
    "bouclier": "Bouclier / parade : il attaque sans arrêt",
    "punition": "Punition : il fait des attaques risquées, punis-les",
}


def sign(v: float) -> float:
    return 1.0 if v >= 0 else -1.0


def _seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


Option = Tuple[float, Callable[[], Action]]


class Brain:
    def __init__(self, level: Difficulty, seed: Optional[int] = None, style: str = "equilibre",
                 drill: Optional[str] = None, learner: Optional[OptionLearner] = None,
                 taunt: bool = True, intangible: bool = False, attacks: Optional[AttackBook] = None,
                 physics: Optional[PH.PhysicsTracker] = None) -> None:
        self.level = level
        self.physics = physics if physics is not None else PH.PhysicsTracker()   # physique mesurée de ses persos
        self.attacks = attacks if attacks is not None else AttackBook()   # toutes les attaques déjà vues
        self.habit_seed: dict = {}
        self.memory_loader = None      # (perso du bot, perso adverse) -> ce que la base sait du matchup
        self.kill_memory: Counter = Counter()
        self.careful_recovery = False  # il rate souvent ses remontées avec ce perso : plus prudent
        self.intangible = intangible   # les coups le traversent : inutile de se défendre
        self.rng = random.Random(seed)
        self.style = style if style in STYLES else "equilibre"
        self.drill = drill if drill in DRILLS else None
        self.learner = learner
        self.taunt = taunt
        self.reset()

    # ------------------------------------------------------------------ état
    def reset(self) -> None:
        if getattr(self, "rage", False):
            self._end_rage()
        self.rage = False                # furie : déclenchée quand l'adversaire le t-bag
        self.opp_shots = []              # projectiles adverses (plugin récent, option activée)
        self.punish_tbag = getattr(self, "punish_tbag", True)
        self._squats: Deque[int] = deque(maxlen=8)
        self.hits = hc.HitTracker()      # chaque coup lancé : touché ou raté ?
        self.new_journal()
        self._memory_key: Optional[Tuple[int, int]] = None
        self.last_hit: Optional[Tuple[str, bool]] = None
        self._opp_was_squatting = False
        self._rage_end_stocks = 0
        self.stage = StageModel()
        self.profile = OpponentProfile()
        # habitudes retenues des sessions précédentes (base de données) : le bot te connaît déjà
        for cat, attr in (("rebord", "ledge"), ("defense", "defense")):
            getattr(self.profile, attr).update(self.habit_seed.get(cat, {}))
        self.history: Deque[Fighter] = deque(maxlen=90)
        self.action: Optional[Action] = None
        self.tick = 0
        self.next_decision = 0
        self.delay = self.level.reaction_min
        self.doing = "en attente"
        self.mash_step = 0
        self.wait_until = 0
        self.char: CharacterProfile = profile(0)
        self.opp_char: CharacterProfile = profile(0)
        self._rolls: Dict[str, tuple] = {}
        self._opp_move_status = -1
        self._charge_tick = -10
        self._opp_move_had_hitbox = False
        self._calm_frames = 0
        self._tech_lock = 0
        self._celebrate_until = 0
        self._last_opp_stocks: Optional[int] = None
        self._recovery_plan: Optional[str] = None
        self._side_b_used = False
        self._opp_side_b_used = False
        self._block_used = False          # Steve : un seul bloc par saut, rechargé en touchant le sol
        self._ledge_block_at = -9999      # Steve : dernier bloc posé sur le rebord
        self._last_mine = -9999
        self._trap_gap: Optional[int] = None
        self._tether_used = False
        self.matchup = MU.plan(0, 0)      # plan de jeu de CE perso contre CE perso (remontées, poids...)
        self._mu_key: Optional[Tuple[int, int]] = None

    def set_level(self, level: Difficulty) -> None:
        if getattr(self, "rage", False):
            self._level_before_rage = level     # en furie, il reste parfait ; on reprendra ce niveau après
            return
        self.level = level
        self.delay = min(max(self.delay, level.reaction_min), level.reaction_max)

    @property
    def aggression(self) -> float:
        bonus = STYLES[self.style][0]
        if self.drill == "bouclier":
            return 1.0
        return max(0.0, min(1.0, self.level.aggression + bonus + self.matchup.aggression))

    # ---------------------------------------------------------- utilitaires
    def _roll(self, key: str, chance: float, episode: int) -> bool:
        """Tire au sort UNE fois par épisode (ex : une fois par attaque adverse)."""
        if chance >= 1.0:
            return True
        if chance <= 0.0:
            return False
        cached = self._rolls.get(key)
        if cached and cached[0] == episode:
            return cached[1]
        result = self.rng.random() < chance
        self._rolls[key] = (episode, result)
        return result

    def _do(self, action: Action, label: str) -> Pad:
        """Lance l'action et affiche pourquoi (le nom de l'action seul ne dit pas l'intention)."""
        pad = self._start(action)
        self.doing = label
        return pad

    def _start(self, action: Action) -> Pad:
        self.action = action
        self.doing = action.name
        self.journal.recovery_tool(action.name)
        return action.next_pad()

    # ------------------------------------------------------------------ mémoire des matchs passés
    def new_journal(self) -> None:
        """Nouveau journal de match (l'ancien est enregistré dans la base par le runner)."""
        self.journal = MatchJournal()
        self._last_landed = ""
        if self.learner is not None:
            self.learner.log = self.journal.trials

    def _load_memory(self, bot_kind: int, opp_kind: int) -> None:
        """Au premier frame d'un matchup : ce que la base sait de ces deux persos."""
        key = (bot_kind, opp_kind)
        if key == self._memory_key or self.memory_loader is None:
            return
        self._memory_key = key
        try:
            mem = self.memory_loader(bot_kind, opp_kind) or {}
        except Exception:
            return
        self.kill_memory = Counter(mem.get("killers", {}))
        self.careful_recovery = bool(mem.get("careful", False))
        habits = mem.get("habits")
        if habits:
            self.habit_seed = habits
            for cat, attr in (("rebord", "ledge"), ("defense", "defense")):
                counter = getattr(self.profile, attr)
                counter.clear()
                counter.update(habits.get(cat, {}))

    def _kill_bonus(self, move: str) -> float:
        """Coups qui ont déjà tué dans ce matchup : préférés quand l'adversaire est à % de kill."""
        total = sum(self.kill_memory.values())
        if total == 0:
            return 1.0
        return 1.0 + 1.2 * self.kill_memory.get(move, 0) / total

    def _ctx(self, context: str) -> str:
        """Situation + perso adverse : ce qui marche contre Bowser n'est pas ce qui marche contre Fox."""
        return f"{context}|k{self.opp_char.kind}"

    def _pick(self, context: str, options: Dict[str, Option], bot: Fighter, opp: Fighter) -> Pad:
        """Choisit une option : par l'apprentissage s'il est actif, sinon au hasard pondéré."""
        mult = STYLES[self.style][1]
        if self.style != "fou":
            options = {n: o for n, o in options.items() if n not in FLASHY}
        names = [n for n, (w, _f) in options.items() if w * mult.get(n, 1.0) > 0]
        if not names:
            return NEUTRAL
        weights = [options[n][0] * mult.get(n, 1.0) for n in names]
        if self.learner is not None:
            ctx = self._ctx(context)
            choice = self.learner.choose(ctx, names, weights, self.rng)
            self.learner.record(ctx, choice, self.tick, bot, opp)
        else:
            choice = self.rng.choices(names, weights)[0]
        return self._start(options[choice][1]())

    def _perceive(self) -> Fighter:
        """L'adversaire tel que le bot le 'voit' : avec le retard de réaction du niveau."""
        if self.tick % 20 == 0:
            self.delay = self.rng.randint(self.level.reaction_min, self.level.reaction_max)
        idx = min(self.delay, len(self.history) - 1)
        return self.history[-1 - idx]

    def _noise(self, pad: Pad) -> Pad:
        n = self.level.stick_noise
        if n <= 0 or (pad.lx == 0 and pad.ly == 0):
            return pad
        clamp = lambda v: max(-1.0, min(1.0, v))  # noqa: E731
        # le bruit (imprécision humaine) ne touche QUE les axes déjà utilisés : un axe au repos reste
        # exactement à 0, sinon le perso glisse tout seul (effet « joycon drift »)
        lx = clamp(pad.lx + self.rng.gauss(0, n)) if pad.lx else 0.0
        ly = clamp(pad.ly + self.rng.gauss(0, n)) if pad.ly else 0.0
        if lx and pad.lx and (lx > 0) != (pad.lx > 0):
            lx = 0.0      # le bruit ne doit jamais inverser la direction voulue
        if ly and pad.ly and (ly > 0) != (pad.ly > 0):
            ly = 0.0
        return pad.copy(lx=lx, ly=ly)

    def _kill_percent(self, opp: Fighter) -> float:
        # plus l'adversaire est proche d'un bord, plus il meurt tôt
        # zones de mort proches (Yoshi's Story, Smashville) : il meurt plus tôt ; loin (Destination Finale) : plus tard
        base = 130.0 - 0.45 * min(abs(opp.x - self.stage.center), self.stage.edge + 20)
        return base * self.stage.kill_scale() * self.matchup.kill_factor

    # ------------------------------------------------------------ boucle
    def step(self, state: GameState) -> Pad:
        self.tick += 1
        bot = state.bot
        real_opp = state.opp
        self.opp_shots = list(getattr(state, "opp_projectiles", None) or [])
        self.history.append(real_opp)
        self.stage.set_blocks(bot.blocks + real_opp.blocks,
                              known=bot.materials is not None or real_opp.materials is not None)
        self.stage.steve_present = S.PICKEL_KIND in (bot.kind, real_opp.kind)
        self.stage.observe(bot)
        self.stage.observe(real_opp)
        self.physics.observe(bot)
        self.physics.observe(real_opp, who=1)   # sa physique à lui : pour prévoir sa remontée
        if real_opp.grounded or real_opp.on_ledge:
            self._opp_side_b_used = False
        elif real_opp.status == S.SPECIAL_S:
            self._opp_side_b_used = True
        self.attacks.observe(real_opp)      # apprend les attaques de l'adversaire...
        self.attacks.observe(bot)           # ...et celles de son propre perso
        self.char = profile(bot.kind)
        self.opp_char = profile(real_opp.kind)
        if self._mu_key != (bot.kind, real_opp.kind):
            self._mu_key = (bot.kind, real_opp.kind)
            self.matchup = MU.plan(bot.kind, real_opp.kind)
        opp = self._perceive()
        self._track_opp_move(opp)
        self.profile.observe(opp, abs(opp.x - bot.x))
        if self.learner is not None:
            self.learner.observe(self.tick, bot, real_opp, self.stage)

        self._watch_tbag(bot, real_opp)
        result = self.hits.update(self.tick, real_opp, self.learner)
        if result is not None:
            self.last_hit = result
            self.journal.move_result(result[0], result[1], self.tick)
            if result[1]:
                self._last_landed = result[0]
        self.journal.frame(self.tick, bot, real_opp, self.stage.offstage(bot), self.doing)
        if real_opp.stocks < (self._last_opp_stocks or 0) and self._last_landed:
            self.kill_memory[self._last_landed] += 1        # ce coup vient de prendre une vie
        self._load_memory(bot.kind, real_opp.kind)

        # vie prise à l'adversaire -> moment de chambrer
        if self._last_opp_stocks is not None and real_opp.stocks < self._last_opp_stocks:
            self._celebrate_until = self.tick + 150
        self._last_opp_stocks = real_opp.stocks

        if state.in_match and bot.status == S.REBIRTH:
            # plateforme de réapparition : il est invincible, chaque frame passée dessus est perdue.
            # On descend tout de suite vers l'adversaire (stick bas, relâché, puis on recommence :
            # le jeu ignore l'entrée pendant la descente de la plateforme, donc on insiste).
            self.action = None
            self.doing = "descend de la plateforme (invincible)"
            self._rebirth_tick = getattr(self, "_rebirth_tick", 0) + 1
            if self._rebirth_tick % 6 < 3:
                return Pad(lx=sign(opp.x - bot.x) * 0.4, ly=-1.0)
            return NEUTRAL
        self._rebirth_tick = 0
        if not state.in_match or bot.status in S.NOT_IN_PLAY:
            self.action = None
            self.doing = "hors combat"
            return NEUTRAL
        return self._noise(self._think(bot, opp))

    # ------------------------------------------------------------ t-bag -> furie
    def _watch_tbag(self, bot: Fighter, opp: Fighter) -> None:
        """Tu t'accroupis 3 fois en 1,5 s près de lui (ou pendant qu'il réapparaît) : c'est un t-bag.

        Il passe alors en furie : niveau parfait + intouchable, jusqu'à ce qu'il t'ait pris une vie."""
        if self.rage:
            if opp.stocks <= self._rage_end_stocks:
                self._end_rage()
            return
        squatting = opp.status in (S.SQUAT, S.SQUAT_WAIT) and opp.grounded
        near = abs(opp.x - bot.x) < 45 or bot.status in S.NOT_IN_PLAY
        if squatting and not self._opp_was_squatting and near:
            self._squats.append(self.tick)
        self._opp_was_squatting = squatting
        recent = [t for t in self._squats if self.tick - t <= 90]
        if self.punish_tbag and len(recent) >= 3:
            self._start_rage(opp)

    def _start_rage(self, opp: Fighter) -> None:
        from .difficulty import LEVELS
        self.rage = True
        self._squats.clear()
        self._rage_end_stocks = opp.stocks - 1
        self._level_before_rage = self.level
        self._intangible_before_rage = self.intangible
        self.level = LEVELS["parfait"]
        self.intangible = True
        self.action = None
        self.doing = "T-BAG ! mode furie"

    def _end_rage(self) -> None:
        self.rage = False
        self.level = getattr(self, "_level_before_rage", self.level)
        self.intangible = getattr(self, "_intangible_before_rage", False)

    def _track_opp_move(self, opp: Fighter) -> None:
        if opp.status != self._opp_move_status:
            self._opp_move_status = opp.status
            self._opp_move_had_hitbox = False
        if opp.hitboxes:
            self._opp_move_had_hitbox = True

    def _think(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level

        # 1. le bot subit : DI / tech / mash
        if bot.status in S.CAPTURED or bot.status in S.STUNNED:
            self.action = None
            self.doing = "mash"
            self.mash_step += 1
            return A.mash(self.mash_step) if self.rng.random() < lv.mash_rate else NEUTRAL
        if bot.in_hitstun or bot.status == S.THROWN:
            self.action = None
            return self._hitstun(bot, opp)
        if bot.status in S.TUMBLE and not self.stage.offstage(bot):
            # culbute au-dessus de la scène (hitstun fini) : on prépare le tech à l'atterrissage
            self.action = None
            return self._hitstun(bot, opp)
        if bot.status in S.KNOCKED_DOWN:
            return self._getup(bot, opp)

        # 2. finir une action non annulable... sauf si le jeu ne l'a pas encore engagée
        #    (ex : les frames de relâchement après un coup) et qu'une attaque arrive
        # hors de la scène, seule une action de remontée (ou un aérien d'edgeguard) a le droit de continuer
        if (self.action and not self.action.done and self.stage.offstage(bot)
                and not self.action.name.startswith(("remontée", "double saut", "esquive", "saut",
                                                     "nair", "fair", "bair", "uair", "dair"))):
            self.action = None
        if (self.action and not self.action.done and self.stage.offstage(bot)
                and not self.action.name.startswith(("remontée", "double saut", "esquive"))
                and not bot.helpless and not self._can_return(bot)):
            self.action = None          # plus le temps de finir l'aérien : on rentre, sinon c'est la mort
        if self.action and not self.action.done and not self.action.interruptible:
            committed = (self.action.index < 2 or bot.on_ledge or self.stage.offstage(bot)
                         or (bot.status in BUSY_STATES and bot.frames_left_in_move > 1))
            if not committed and not self.intangible and not bot.invincible:
                pad = self._defend(bot, opp)
                if pad is not None:
                    return pad
            return self.action.next_pad()

        if bot.grounded or bot.on_ledge:
            self._side_b_used = False     # le spécial côté redevient disponible
            self._block_used = False
            self._tether_used = False

        # debout sur un bloc hors de la scène : on rentre sur la scène avant qu'il ne casse
        if (bot.grounded and self.stage.floor_seen and not self.stage.over_stage(bot.x, 2)
                and (bot.y < self.stage.floor - 3
                     or abs(bot.x - self.stage.ledge_x(self.stage.side(bot.x))) > 10)):
            toward = sign(self.stage.center - bot.x)
            self.doing = "repart du bloc vers la scène"
            return self._start(A.jump(toward))

        # 3. rebord
        if bot.on_ledge or bot.status in S.LEDGE:
            return self._ledge(bot, opp)

        # 4. remontée
        if self.stage.offstage(bot):
            return self._recover(bot, opp)
        self._recovery_plan = None

        # le bot tient l'adversaire : projection
        if bot.status in HOLDING:
            return self._throw(bot, opp)

        # chambrer : l'adversaire réapparaît, il est invincible donc c'est sans risque
        if (self.taunt and self.tick < self._celebrate_until and bot.grounded
                and opp.status in S.NOT_IN_PLAY):
            return self._teabag()

        # 5. défense (inutile quand il est intangible : il fonce)
        if self.drill != "punition" and not self.intangible and not bot.invincible:
            pad = self._defend(bot, opp)
            if pad is not None:
                return pad

        # 6. hors bouclier
        if bot.shielding or bot.status in S.SHIELD_STATES:
            return self._out_of_shield(bot, opp)

        # continuer une action annulable (marche, course...)
        if self.action and not self.action.done:
            return self.action.next_pad()

        # le perso est encore dans le lag de sa propre action
        if bot.status in BUSY_STATES and bot.frames_left_in_move > 1:
            return Pad(lx=sign(opp.x - bot.x) * 0.5) if not bot.grounded else NEUTRAL

        # 7. punir
        if self.drill != "punition":
            pad = self._punish(bot, opp)
            if pad is not None:
                return pad

        # 8. garde du rebord
        if self.stage.offstage(opp, margin=4) or opp.on_ledge or opp.status in S.LEDGE:
            pad = self._edgeguard(bot, opp)
            if pad is not None:
                return pad

        # 9. neutre
        if self.tick < self.next_decision:
            return NEUTRAL
        self.next_decision = self.tick + lv.decision_interval
        if self.drill == "punition":
            return self._drill_punish(bot, opp)
        return self._neutral(bot, opp)

    # ------------------------------------------------------- chambrer
    def _teabag(self) -> Pad:
        self.doing = "t-bag"
        phase = self.tick % 16
        if phase == 0 and self.rng.random() < 0.15:
            return Pad(taunt=True)                       # nargue de temps en temps
        return Pad(ly=-1.0) if phase < 8 else NEUTRAL    # accroupi / debout en boucle

    # ------------------------------------------------------- subir des coups
    def _hitstun(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        episode = self.tick // 120
        good_di = self._roll("di", lv.di_quality, episode)
        center = -self.stage.side(bot.x)
        if good_di:
            if bot.percent > 80:
                self.doing = "DI de survie"
                lx, ly = self._survival_di(bot, center)
            else:
                self.doing = "DI anti-combo"
                lx, ly = sign(bot.x - opp.x), 0.0  # s'éloigner de l'adversaire
        else:
            self.doing = "DI ratée"
            lx, ly = self.rng.uniform(-1, 1), self.rng.uniform(-1, 1)

        # tech : appuyer sur bouclier peu avant de toucher le sol
        falling = bot.vy < -0.5 and not bot.grounded
        if falling and self.tick >= self._tech_lock and self.stage.over_stage(bot.x, 2):
            ground = self.stage.ground_below(bot.x, bot.y)
            frames_to_ground = (bot.y - ground) / max(0.5, -bot.vy)
            window = 2 + lv.lookahead
            if frames_to_ground <= window:
                self._tech_lock = self.tick + 40   # le jeu bloque le tech 40 frames après un appui
                if self._roll("tech", lv.tech_chance, self.tick // 60):
                    self.doing = "tech"
                    d = center if self.stage.near_edge(bot.x, 25) else 0.0
                    return Pad(shield=True, lx=d)
        return Pad(lx=lx, ly=ly)

    @staticmethod
    def _survival_di(bot: Fighter, center: float) -> Tuple[float, float]:
        """La DI dévie l'éjection au plus quand le stick est perpendiculaire à la trajectoire.
        Des deux perpendiculaires, on prend celle qui ramène vers la scène (éjection verticale)
        ou vers le haut (éjection horizontale) : c'est ce qui fait vivre le plus longtemps."""
        speed = math.hypot(bot.vx, bot.vy)
        if speed < 0.8:
            return center, 0.7          # éjection pas encore lancée (hitlag) : vers la scène et le haut
        ux, uy = bot.vx / speed, bot.vy / speed
        perps = [(-uy, ux), (uy, -ux)]
        lx, ly = max(perps, key=lambda q: q[0] * center + 0.6 * q[1])
        return lx, ly

    def _getup(self, bot: Fighter, opp: Fighter) -> Pad:
        if self.action and not self.action.done:
            return self.action.next_pad()
        close = abs(opp.x - bot.x) < 18
        if close and self.rng.random() < 0.5 + 0.4 * self.level.punish_chance:
            return self._start(A.getup_attack())
        if self.stage.near_edge(bot.x, 25):
            return self._start(A.getup_roll(-self.stage.side(bot.x)))
        return self._start(self.rng.choice([A.getup(), A.getup_roll(sign(bot.x - opp.x))]))

    # ----------------------------------------------------------- rebord
    def _ledge(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        if bot.status == S.CLIFF_CATCH_MOVE or bot.status == S.CLIFF_CATCH:
            self.wait_until = self.tick + (0 if lv.key == "parfait" else
                                           self.rng.randint(5, 10 + lv.reaction_max))
            return NEUTRAL
        if self.tick < self.wait_until:
            self.doing = "attend au rebord"
            return NEUTRAL

        toward = -self.stage.side(bot.x)
        dist = abs(opp.x - bot.x)
        opp_busy = opp.status in BUSY_STATES and opp.frames_left_in_move > 15
        if opp.hitboxes and dist < 30:
            return NEUTRAL  # on reste accroché le temps que l'attaque passe
        if dist > 40 or opp_busy:
            return self._start(A.ledge_getup(toward))
        if lv.reads_habits and opp.shielding:
            return self._start(A.ledge_roll())
        close = dist < 15
        options: Dict[str, Option] = {
            "remontee": (0.5 if close else 1.0, lambda: A.ledge_getup(toward)),
            "saut": (1.0, A.ledge_jump),
            "roulade": (1.0, A.ledge_roll),
            "attaque": (1.0 if close else 0.4, A.ledge_attack),
            "lacher_aerien": (0.8, lambda: A.ledge_drop_aerial(toward)),
        }
        if not self._can_return(replace(bot, on_ledge=False, grounded=False, vy=-1.0), after=20):
            del options["lacher_aerien"]      # lâcher le rebord sans pouvoir revenir : non
        return self._pick("rebord_bot", options, bot, opp)

    # ----------------------------------------------------------- remontée
    def _recover(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        side = self.stage.side(bot.x)
        toward = -side
        ledge_x = self.stage.ledge_x(side)

        # un plan par sortie de scène : viser le rebord, viser haut (sur la scène) ou bas
        if self._recovery_plan is None:
            plans = {"rebord": 2.0, "haut": 1.0, "bas": 0.7}
            if self.learner is not None:
                ctx = self._ctx("remontee")
                self._recovery_plan = self.learner.choose(ctx, list(plans), list(plans.values()), self.rng)
                self.learner.record(ctx, self._recovery_plan, self.tick, bot, opp)
            elif lv.reads_habits and abs(opp.x - ledge_x) < 25 and opp.grounded:
                self._recovery_plan = "haut"        # l'adversaire garde le rebord : on passe par-dessus
            else:
                self._recovery_plan = "rebord"
            self.journal.recovery_start(self.tick, self._recovery_plan, bot.kind)
        # le rebord s'attrape un peu sous le niveau du sol : on vise là, pas le dessus de la scène
        target_y = self.stage.floor + {"rebord": -6.0, "haut": 25.0, "bas": -14.0}[self._recovery_plan]

        dx = abs(bot.x - ledge_x)
        below = target_y - bot.y                  # > 0 : on est sous la cible
        dist = math.hypot(dx, below)
        clumsy = not self._roll("recovery", lv.recovery_skill, self.tick // 180)

        steve = self._is_steve(bot)
        if steve and bot.status in S.PICKEL_CART:
            # dans le wagonnet hors de la scène : il tombe, on saute dehors tout de suite
            self.doing = "saute du wagonnet"
            return Pad(lx=toward, jump=self.tick % 2 == 0)
        if steve and bot.status in S.PICKEL_UP_B:
            # élytres : on vole vers le rebord, en piquant si on est au-dessus, en remontant sinon
            self.doing = f"remontée en élytres ({self._recovery_plan})"
            return Pad(lx=toward, ly=max(-0.7, min(0.7, below / 25.0)))
        if bot.helpless or bot.status == S.SPECIAL_HI:
            self.doing = f"remontée ({self._recovery_plan})"
            return Pad(lx=toward)
        if self.action and not self.action.done:
            return self.action.next_pad()

        # Steve : un bloc sous ses pieds dès qu'il tombe à hauteur du rebord. Il s'y pose, ce qui lui
        # rend son saut et son haut+B : la remontée la plus sûre du jeu.
        # Le bloc refait tout (saut, élytres) : on le pose dès qu'on redescend, sauf si le rebord est
        # déjà à portée de saut. Sans matériaux, on garde saut et élytres pour plus tard.
        jump_reach = 35.0 * bot.jumps_left * (0.6 if self.careful_recovery else 1.0)
        if (steve and self._can_block(bot) and not self._block_used and bot.vy <= 0 and dx > 8
                and below > -30 and (dx > jump_reach or below > 10)):
            self._block_used = True
            self.doing = "pose un bloc pour remonter"
            return self._start(A.down_b())

        # perso à grappin (Samus, Zero Suit, Herbizarre, Link enfant...) : sous le rebord et à portée,
        # la chope en l'air lance le grappin qui s'accroche tout seul au rebord
        if (self.matchup.own_recovery == "grappin" and not self._tether_used and self._recovery_plan != "haut"
                and dx < 32 and -4 < below < 28 and bot.vy <= 0.5
                and not self.stage.ledge_covered(side) and not self._opp_holds_ledge(opp, side)):
            self._tether_used = True
            self.doing = "grappin vers le rebord"
            return Pad(lx=toward, grab=True)

        # le planificateur simule toutes les remontées et dit quoi faire à CETTE frame :
        # on garde ses ressources jusqu'au dernier moment sûr (moins prévisible, plus d'options)
        adv = self._recovery_advice(bot, side, clumsy)
        if adv.act == "dj":
            self.doing = f"double saut ({self._recovery_plan})"
            return self._start(A.double_jump(toward))
        if adv.act == "side_b":
            self._side_b_used = True
            self.doing = f"spécial côté ({self._recovery_plan})"
            return self._start(A.side_b_recovery(toward))
        if adv.act == "up_b":
            angle = dx / max(1.0, dx + max(0.0, below))
            self.doing = f"haut+B ({self._recovery_plan})"
            return self._start(A.up_b(toward, 0.25 + 0.6 * angle))

        # dernier recours : esquive aérienne vers le rebord
        if bot.jumps_left == 0 and not bot.up_b_available and bot.airdodge_available and dist < 25:
            return self._start(A.air_dodge(toward, 0.6))

        self.doing = (f"dérive vers la scène ({self._recovery_plan}, {adv.slack} f de marge)" if adv.safe
                      else f"dérive vers la scène ({self._recovery_plan})")
        return Pad(lx=toward)

    def _opp_holds_ledge(self, opp: Fighter, side: float) -> bool:
        """L'adversaire est accroché à CE rebord : un grappin n'y trouverait pas de prise."""
        return (opp.on_ledge or opp.status in S.LEDGE) and self.stage.side(opp.x) == side

    def _side_b_ok(self, bot: Fighter) -> bool:
        return bool(self.char.side_b) and not self._side_b_used

    def _phys(self, bot: Fighter) -> PH.CharPhysics:
        return self.physics.get(bot.kind)

    def _recovery_margin(self, bot: Fighter) -> int:
        """Marge d'erreur du modèle : grande tant que la physique du perso n'est pas mesurée."""
        p = self._phys(bot)
        m = 5 if p.samples >= 20 else 12
        if self.careful_recovery:
            m += 6
        return m

    def _recovery_advice(self, bot: Fighter, side: float, clumsy: bool) -> PH.Advice:
        goal = {"rebord": "rebord", "haut": "haut", "bas": "rebord"}.get(self._recovery_plan or "", "any")
        margin = self._recovery_margin(bot)
        if clumsy:
            margin = max(0, margin - self.rng.randint(2, 8))    # les petits niveaux attendent trop
        return PH.advise(PH.body_of(bot, self._side_b_ok(bot)), self._phys(bot),
                         self.stage.ledge_x(side), self.stage.floor, side, goal, margin)

    def _can_return(self, bot: Fighter, after: int = 0, drift: float = 0.0) -> bool:
        """Avant d'aller hors de la scène : le bot pourra-t-il revenir ensuite ?"""
        side = self.stage.side(bot.x + drift * after)
        return PH.can_return(bot, self._phys(bot), self.stage.ledge_x(side), self.stage.floor, side,
                             self._side_b_ok(bot), margin=self._recovery_margin(bot) + 4,
                             after=after, drift=drift)

    def _opp_recovery(self, opp: Fighter) -> Optional[PH.Advice]:
        """Sa remontée simulée avec sa physique mesurée : peut-il revenir, et par où (rebord / scène) ?
        None : il n'est pas hors de la scène en train de revenir."""
        if (opp.grounded or opp.on_ledge or opp.in_hitstun or opp.status in S.LEDGE
                or not self.stage.offstage(opp, margin=4)):
            return None
        side = self.stage.side(opp.x)
        side_b = bool(self.opp_char.side_b) and not self._opp_side_b_used
        body = PH.body_of(opp, side_b)
        if opp.helpless or opp.status == S.SPECIAL_HI:
            body.jumps, body.up_b, body.side_b = 0, False, False
        return PH.advise(body, self.physics.get(opp.kind), self.stage.ledge_x(side), self.stage.floor,
                         side, "any", margin=0)

    # ----------------------------------------------------------- défense
    def _threat(self, bot: Fighter, opp: Fighter, horizon: int) -> Optional[int]:
        """Dans combien de frames une hitbox adverse touche le bot (None = pas de danger).
        Les projectiles comptent aussi : chacun file à sa propre vitesse."""
        rel_vx = opp.vx - bot.vx
        rel_vy = opp.vy - bot.vy
        points = [(bot.x, bot.y + 2), (bot.x, bot.y + 7), (bot.x, bot.y + 12)]
        for t in range(horizon + 1):
            ox, oy = rel_vx * t, rel_vy * t
            for h in opp.hitboxes:
                for px, py in points:
                    if _seg_dist(px, py, h.x1 + ox, h.y1 + oy, h.x2 + ox, h.y2 + oy) <= h.radius + HURT_RADIUS:
                        return t
        return self._projectile_threat(bot, horizon)

    def _projectile_threat(self, bot: Fighter, horizon: int) -> Optional[int]:
        """Dans combien de frames un projectile adverse touche le bot (None = aucun)."""
        best: Optional[int] = None
        for p in self.opp_shots:
            # entre deux frames un projectile rapide fait un bond : on teste le segment parcouru
            vx, vy = p.vx - bot.vx, p.vy - bot.vy
            for t in range(horizon + 1):
                x1, y1 = p.x + vx * t, p.y + vy * t
                x2, y2 = x1 + vx, y1 + vy
                if any(_seg_dist(bot.x, bot.y + h, x1, y1, x2, y2) <= p.radius + HURT_RADIUS for h in (2, 7, 12)):
                    best = t if best is None else min(best, t)
                    break
        return best

    def _startup_threat(self, bot: Fighter, opp: Fighter) -> bool:
        """L'adversaire a lancé une attaque (pas encore de hitbox) et le bot est à portée."""
        if opp.status not in S.ATTACKS or opp.hitboxes or self._opp_move_had_hitbox:
            return False
        dx = bot.x - opp.x
        dy = bot.y - opp.y
        if opp.status == S.SPECIAL_HI and self.stage.offstage(opp, margin=4) and abs(dx) > 12:
            return False        # il remonte de loin : pas de bouclier, la garde du rebord va le punir
        facing_bot = sign(dx) == opp.facing or opp.status == S.ATTACK_AIR or opp.status in S.SPECIALS
        reach = 34 if opp.status in S.SLOW_STARTUP or opp.status == S.ATTACK_DASH else 26
        known = self.attacks.poke_range(opp.kind)
        if known is not None:
            reach = max(reach, known + 6)       # perso à épée : on sait qu'il touche plus loin
        return facing_bot and abs(dx) < reach and -15 < dy < 25

    def _defend(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        lv = self.level
        dist = abs(opp.x - bot.x)
        grab_threat = opp.status in (S.CATCH, S.CATCH_DASH, S.CATCH_TURN) and dist < 20 and bot.grounded
        horizon = 3 + lv.lookahead
        if opp.status in S.SMASH_CHARGE and dist < 70 and abs(opp.y - bot.y) < 45:
            # smash chargé : il faut le traiter PENDANT la charge (le coup part quand il veut)
            pad = self._vs_smash_charge(bot, opp)
            if pad is not None:
                self._calm_frames = 0
                return pad
        t = self._threat(bot, opp, horizon)
        if t is None:
            # attaque déjà vue : on sait dès sa 1re frame si (et quand) elle va toucher
            known = self.attacks.threat(bot, opp)
            if known is not None:
                if known > horizon:
                    esc = self._escape_frames(bot, opp)
                    if (esc is not None and esc > horizon and known <= esc + 2 and known >= esc
                            and not self.stage.near_edge(bot.x + sign(bot.x - opp.x) * 20, 0)
                            and not (bot.status in BUSY_STATES and bot.frames_left_in_move > 1)
                            and self._roll("defend", lv.defend_chance, hash((opp.status, self.tick // 45)))):
                        # juste le temps de sortir de sa portée : on part maintenant
                        self.action = None
                        return self._do(A.dash(sign(bot.x - opp.x), int(esc) + 2), "recule hors du coup")
                    self._calm_frames += 1
                    return None              # pas encore : on se défendra pile au bon moment
                t = known
            elif self.attacks.will_hit(bot, opp) is False and opp.status not in S.SMASH_CHARGE:
                # coup déjà vu, et il sait qu'il ne le touchera pas : ni bouclier ni esquive inutile,
                # il reste libre de punir le coup dans le vide
                self._calm_frames += 1
                self.doing = "sait que ce coup ne le touche pas"
                return None
        startup = t is None and self._startup_threat(bot, opp)
        if t is None and not startup and not grab_threat:
            self._calm_frames += 1
            return None
        self._calm_frames = 0
        episode = hash((self._opp_move_status, self.tick // 45))
        if not self._roll("defend", lv.defend_chance, episode):
            return None

        away = sign(bot.x - opp.x)
        if grab_threat:
            self.action = None
            return self._start(A.spot_dodge())

        if not bot.grounded:
            if bot.status in BUSY_STATES and bot.frames_left_in_move > 1:
                return None
            if t is not None and t <= 2 + lv.lookahead and bot.airdodge_available:
                return self._start(A.air_dodge(away, 0.3))
            self.action = None
            self.doing = "s'écarte"
            return Pad(lx=away)

        if bot.status in BUSY_STATES and bot.frames_left_in_move > 1:
            return None  # rien à faire : le bot est coincé dans son propre lag

        self.action = None
        if bot.shield_hp < 12:
            return self._start(A.roll(away) if not self.stage.near_edge(bot.x + away * 25, 0)
                               else A.spot_dodge())
        if lv.parry and bot.shielding and t is not None and t <= 3:
            return self._start(A.parry())
        escape = self._escape_frames(bot, opp)
        back_ok = not self.stage.near_edge(bot.x + away * 20, 0)
        if (escape is not None and t is not None and t >= escape and back_ok and not bot.shielding
                and self.learner is None):
            # on a le temps de sortir de sa portée : il frappe dans le vide, et on le punit
            return self._do(A.dash(away, int(escape) + 2), "recule hors du coup")
        if (self.learner is not None and not bot.shielding and t is not None
                and opp.status not in S.SMASH_CHARGE):
            # quelle défense marche contre CETTE attaque de CE perso ? (appris au fil des matchs)
            roll_ok = not self.stage.near_edge(bot.x + away * 25, 0)
            options: Dict[str, Option] = {
                "bouclier": (3.0, lambda: A.shield(max(4, t + 4))),
                "esquive": (1.5 if t <= 4 else 0.0, A.spot_dodge),
                "roulade": (1.0 if roll_ok else 0.0, lambda: A.roll(away)),
                "saut": (0.8 if t >= 4 else 0.0, lambda: A.jump(away)),
                "recule": (3.5 if escape is not None and t >= escape and back_ok else 0.0,
                           lambda: A.dash(away, int(escape or 0) + 2)),
            }
            shot = not opp.hitboxes and bool(self.opp_shots)
            if shot:
                # un projectile au ras du sol se saute ; plus haut, le bouclier
                low = any(p.y - bot.y < 8 for p in self.opp_shots)
                options["saut"] = (2.0 if low and t >= 4 else 0.0, lambda: A.jump(0.0))
                options["roulade"] = (0.3 if options["roulade"][0] else 0.0, options["roulade"][1])
            return self._pick("defense:projectile" if shot else f"defense:{opp.status}", options, bot, opp)
        self.doing = "bouclier"
        return Pad(shield=True)

    def _escape_frames(self, bot: Fighter, opp: Fighter) -> Optional[float]:
        """Frames de course pour sortir de la portée de son attaque en cours (attaque déjà vue).
        None : attaque inconnue, ou chargée (elle part quand il veut)."""
        info = self.attacks.get(opp.kind, opp.status)
        if info is None or opp.status in S.SMASH_CHARGE or not bot.grounded:
            return None
        rel = (bot.x - opp.x) * (opp.facing or 1.0)
        if rel < 0:
            return None                               # derrière lui
        need = info.front + HURT_RADIUS + 3 + abs(opp.vx) * 4 - rel
        return 1.0 + max(0.0, need) / RUN_SPEED

    def _smash_reach(self, opp: Fighter) -> Tuple[float, float, float]:
        """Portée (devant, derrière, au-dessus) du smash qu'il charge : mesurée si déjà vue."""
        default = {S.ATTACK_S4_HOLD: (26.0, 6.0, 18.0), S.ATTACK_LW4_HOLD: (22.0, 20.0, 10.0),
                   S.ATTACK_HI4_HOLD: (14.0, 12.0, 34.0)}.get(opp.status, (24.0, 10.0, 20.0))
        info = self.attacks.get(opp.kind, opp.status)
        if info is None:
            return default
        return max(info.front, 8.0), max(info.back, 0.0), max(info.up, 10.0)

    def _vs_smash_charge(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        """L'adversaire charge un smash : immobile, et un coup reçu annule la charge.
        On le frappe si notre coup arrive avant qu'il puisse lâcher le sien (ou s'il nous tourne le dos),
        sinon on se place juste hors de sa portée : il frappe dans le vide, et on punit le lag."""
        lv = self.level
        dx = opp.x - bot.x
        d = sign(dx) or 1.0
        away = -d
        face = opp.facing or 1.0
        rel = -dx * face                                   # > 0 : le bot est devant lui
        front, back, up = self._smash_reach(opp)
        reach = front if rel >= 0 else back
        dy = bot.y - opp.y
        in_reach = abs(rel) <= reach + HURT_RADIUS + 4 and -8 < dy <= up + 4
        left = max(0.0, SMASH_CHARGE_MAX - opp.action_frame)   # frames avant qu'il lâche de force
        behind = rel < 0 and opp.status == S.ATTACK_S4_HOLD     # smash avant : rien derrière lui
        if not bot.grounded:
            if in_reach and not (bot.status in BUSY_STATES and bot.frames_left_in_move > 1):
                self.action = None
                self.doing = "s'écarte du smash chargé"
                return Pad(lx=away)
            return None
        if bot.status in BUSY_STATES and bot.frames_left_in_move > 1:
            return None
        if self.action is not None and not self.action.done and self._charge_tick == self.tick - 1:
            self._charge_tick = self.tick
            return self.action.next_pad()                 # on finit ce qu'on a commencé contre la charge
        self._charge_tick = self.tick
        # 1. le frapper avant qu'il lâche : le coup reçu annule sa charge
        if self._roll("punish", max(lv.punish_chance, lv.defend_chance), hash((opp.status, self.tick // 40))):
            # devant lui il peut lâcher à tout moment : seulement nos coups les plus rapides ;
            # derrière (smash avant), on a toute la charge pour frapper fort
            limit = left if behind else min(left, SMASH_CANCEL_FRAMES + (3 if lv.key in ("parfait", "expert") else 0))
            weights = {"grab": 3.0, "jab": 2.5, "dtilt": 2.0, "ftilt": 2.0, "utilt": 1.0, "nair": 1.0,
                       "dash_grab": 2.0, "dash_attack": 1.5}
            if behind or left > 25:
                weights.update({"fsmash": 2.5 if behind else 0.0, "dsmash": 1.5 if behind else 0.0,
                                "dash_attack": 2.0})
            weights = {m: w for m, w in weights.items()
                       if w > 0 and hc.time_to_hit(self.attacks, bot, m) <= limit}
            if weights:
                pad = self._choose_hit(bot, opp, weights, d, context="contre_smash_charge")
                if pad is not None:
                    self.doing = "casse la charge du smash"
                    return pad
            if behind and abs(dx) < 45:
                run = int(max(1, min(12, (abs(dx) - 10) / RUN_SPEED)))
                self.doing = "contourne le smash chargé"
                return self._start(A.dash(d, run))
        # 2. sinon : juste hors de portée, prêt à punir le coup dans le vide
        if in_reach:
            if not self.stage.near_edge(bot.x + away * 25, 0):
                self.doing = "sort de la portée du smash"
                need = reach + HURT_RADIUS + 6 - abs(rel)
                return self._start(A.dash(away, int(max(2, min(10, 1 + need / RUN_SPEED)))))
            self.doing = "bouclier (smash chargé)"
            return Pad(shield=True)
        if abs(rel) < reach + HURT_RADIUS + 14 and abs(dy) < 20:
            self.action = None
            self.doing = "attend le smash à la limite de sa portée"
            return NEUTRAL
        return None

    def _out_of_shield(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        dx = opp.x - bot.x
        d = sign(dx)
        opp_stuck = (opp.status in S.ATTACKS and not opp.hitboxes and self._opp_move_had_hitbox) \
            or opp.status in S.VULNERABLE
        if opp_stuck and abs(dx) < 30 and self._roll("oos", lv.punish_chance, self._opp_move_status + self.tick // 60):
            if self.learner is not None:
                options: Dict[str, Option] = {
                    "chope": (3.0 if abs(dx) < 14 and opp.grounded else 0.0, A.oos_grab),
                    "haut_b": (2.0 if abs(dx) < 18 else 0.0, A.oos_up_b),
                    "nair": (2.0 if abs(dx) < 20 else 0.5,
                             lambda: A.oos_aerial("nair" if abs(dx) < 16 else "toward", d, bot.facing)),
                    "garder": (0.5, lambda: A.shield(6)),
                }
                return self._pick("hors_bouclier", options, bot, opp)
            if abs(dx) < 14 and opp.grounded:
                return self._start(A.oos_grab())
            if abs(dx) < 18 and opp.y - bot.y > 5:
                return self._start(A.oos_up_b())
            return self._start(A.oos_aerial("nair" if abs(dx) < 16 else "toward", d, bot.facing))
        # on garde le bouclier un peu puis on le lâche
        hold = 2 if lv.key in ("parfait", "expert") else 4 + lv.reaction_min // 3
        if self._calm_frames < hold:
            return Pad(shield=True)
        self.doing = "lâche le bouclier"
        return NEUTRAL

    # ------------------------------------------------------------ attaque
    def _throw(self, bot: Fighter, opp: Fighter) -> Pad:
        if self.action and not self.action.done:
            return self.action.next_pad()
        edge_dir = self.stage.side(bot.x) if abs(bot.x) > 10 else bot.facing
        if self.drill == "remontee":
            return self._start(A.throw(edge_dir, 0.0))   # toujours vers le vide
        kill = opp.percent >= self._kill_percent(opp) - 10
        if self.learner is not None:
            options: Dict[str, Option] = {
                "vers_le_bord": (3.0 if kill else 1.0, lambda: A.throw(edge_dir, 0.0)),
                "arriere": (1.0, lambda: A.throw(-edge_dir, 0.0)),
                "haut": (2.5 if opp.percent < 60 else (1.5 if kill else 0.7), lambda: A.throw(0.0, 1.0)),
                "bas": (1.5 if opp.percent < 90 else 0.5, lambda: A.throw(0.0, -1.0)),
            }
            return self._pick("projection_tue" if kill else "projection", options, bot, opp)
        if kill:
            return self._start(A.throw(edge_dir, 0.0))   # projeter vers le bord le plus proche
        if opp.percent < 60:
            return self._start(A.throw(0.0, 1.0))        # projection haut -> combo
        return self._start(A.throw(0.0, -1.0) if self.rng.random() < 0.5 else A.throw(bot.facing, 0.0))

    def _opp_untouchable(self, opp: Fighter) -> bool:
        """Invincible (réapparition, rebord, esquive, tech...) : frapper maintenant ne sert à rien."""
        return opp.invincible or opp.status in S.INTANGIBLE_PHASES and opp.frames_left_in_move > 2

    def _opp_open(self, opp: Fighter) -> bool:
        if opp.invincible and opp.status not in S.LONG_STUN:
            return False
        if opp.status in S.VULNERABLE:
            return True
        if opp.status in S.ATTACKS and not opp.hitboxes and self._opp_move_had_hitbox:
            return opp.frames_left_in_move > 6       # lag de fin d'attaque
        if opp.status in S.DODGES:
            return 0 < opp.frames_left_in_move < 12  # fin de roulade / d'esquive
        if opp.in_hitstun and opp.hitstun_left > 0:
            return True                              # combo (le moteur de combo vérifie la fenêtre)
        return False

    def _punish(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        lv = self.level
        if self.stage.offstage(opp, margin=4) or not self._opp_open(opp):
            return None
        if not self._roll("punish", lv.punish_chance, hash((opp.status, self.tick // 60))):
            return None
        if opp.status in S.LONG_STUN and bot.grounded and opp.grounded:
            dx = opp.x - bot.x
            if abs(dx) > 13:
                run = int(max(1, min(14, (abs(dx) - 9) / RUN_SPEED)))
                return self._start(A.dash(sign(dx), run))
            self.doing = "smash chargé sur un adversaire étourdi"
            charge = 20 if opp.status in (S.BURY, S.BURY_WAIT, S.ICE, S.LAY_DOWN) else 35
            return self._start(A.fsmash(sign(dx), charge) if abs(opp.y - bot.y) < 6 else A.usmash(charge))
        return self._attack(bot, opp, punish=True)

    # ------------------------------------------------------------ coups qui touchent
    def _connects(self, bot: Fighter, opp: Fighter, move: str, d: float) -> bool:
        direction = bot.facing if not bot.grounded else d     # au sol, il se retourne vers sa cible
        return hc.will_connect(self.attacks, bot, opp, move, direction or d, self.stage.floor)

    def _hit_rate(self, move: str, opp: Fighter) -> float:
        """Taux de réussite appris de ce coup contre ce perso (0..1), 0.6 si jamais essayé."""
        if self.learner is None:
            return 0.6
        q = self.learner.q.get(f"touche|k{opp.kind}", {}).get(move)
        if q is None:
            q = self.learner.q.get("touche", {}).get(move)
        return 0.6 if q is None else (q + 1.0) / 2.0

    def _move_action(self, move: str, d: float, bot: Fighter, run: int = 1, charge: int = 0,
                     jump: Optional[str] = None, drift: float = 0.0) -> Action:
        if move in ("nair", "fair", "bair", "uair", "dair"):
            kind = "toward" if move in ("fair", "bair") else move
            target = d if move != "bair" else -bot.facing
            if move == "fair":
                target = bot.facing
            return (A.air_attack(kind, target, bot.facing) if not bot.grounded
                    else A.aerial(kind, target, bot.facing, short=jump != "full", drift_dir=drift,
                                  fastfall=jump != "full"))
        return {
            "jab": A.jab, "grab": A.grab, "utilt": A.utilt,
            "ftilt": lambda: A.ftilt(d), "dtilt": lambda: A.dtilt(d),
            "fsmash": lambda: A.fsmash(d, charge), "usmash": lambda: A.usmash(charge), "dsmash": lambda: A.dsmash(charge),
            "dash_attack": lambda: A.dash_attack(d, run), "dash_grab": lambda: A.dash_grab(d, run),
        }[move]()

    def _tracked(self, move: str, opp: Fighter, build: Callable[[], Action]) -> Callable[[], Action]:
        """Enveloppe une option : quand elle est choisie, on surveille si le coup touche."""
        def make() -> Action:
            self.hits.launched(move, self.tick, opp, DEFAULT_STARTUP.get(move, 8))
            return build()
        return make

    def _launch(self, move: str, d: float, bot: Fighter, opp: Fighter, run: int = 1) -> Pad:
        startup = hc.reach_of(self.attacks, bot.kind, move).startup + (run if move.startswith("dash") else 0)
        self.hits.launched(move, self.tick, opp, startup)
        return self._start(self._move_action(move, d, bot, run))

    def _lag_window(self, opp: Fighter) -> Optional[int]:
        """Frames pendant lesquelles l'adversaire est encore coincé (fin d'attaque ratée, fin de roulade).
        None : il n'est pas dans un lag connu."""
        if opp.status in S.ATTACKS and not opp.hitboxes and self._opp_move_had_hitbox:
            return int(opp.frames_left_in_move)
        if opp.status in S.DODGES and opp.frames_left_in_move > 0:
            return int(opp.frames_left_in_move)
        return None

    def _choose_hit(self, bot: Fighter, opp: Fighter, weights: Dict[str, float], d: float,
                    context: Optional[str] = None) -> Optional[Pad]:
        """Parmi les coups proposés, garde ceux qui VONT toucher, pondérés par leur taux de réussite.
        Contre un coup raté, seulement ceux qui arrivent avant la fin de son lag : punition garantie."""
        killing = opp.percent >= self._kill_percent(opp)
        window = self._lag_window(opp)
        ok = {m: w * (0.3 + self._hit_rate(m, opp)) * (self._kill_bonus(m) if killing else 1.0)
              for m, w in weights.items() if w > 0 and self._connects(bot, opp, m, d)
              and (window is None or hc.time_to_hit(self.attacks, bot, m) <= window)}
        if not ok:
            return None
        if context and self.learner is not None and self.drill is None:
            def build(m: str) -> Action:
                self.hits.launched(m, self.tick, opp, hc.reach_of(self.attacks, bot.kind, m).startup)
                return self._move_action(m, d, bot)
            options: Dict[str, Option] = {m: (w, (lambda m=m: build(m))) for m, w in ok.items()}
            return self._pick(context, options, bot, opp)
        if self.rng.random() < self.level.combo_quality:
            move = max(ok, key=ok.get)
        else:
            move = self.rng.choices(list(ok), list(ok.values()))[0]
        return self._launch(move, d, bot, opp)

    # ------------------------------------------------------------ combos
    COMBO_BASE = {"utilt": 2.5, "uair": 2.5, "nair": 2.0, "fair": 2.0, "bair": 1.6, "dtilt": 1.5,
                  "ftilt": 1.4, "jab": 0.6, "dash_attack": 1.0, "usmash": 1.0, "fsmash": 0.5,
                  "dsmash": 0.8, "dair": 1.0, "grab": 2.0}
    KILL_BASE = {"fsmash": 3.0, "usmash": 3.0, "bair": 3.0, "uair": 2.5, "fair": 2.0, "dsmash": 2.0,
                 "dair": 2.0, "utilt": 0.8, "ftilt": 0.8, "nair": 0.8, "dtilt": 0.4, "jab": 0.2,
                 "dash_attack": 1.0, "grab": 0.6}

    def _combo_options(self, bot: Fighter, opp: Fighter) -> List[Tuple[float, str, Optional[str], int, bool]]:
        """Toutes les suites qui touchent : (score, coup, saut, course, vrai combo)."""
        d = sign(opp.x - bot.x) or bot.facing or 1.0
        kill = opp.percent >= self._kill_percent(opp)
        base = self.KILL_BASE if kill else self.COMBO_BASE
        phys = self._phys(bot)
        cands: List[Tuple[str, Optional[str], int]] = []
        if bot.grounded:
            for m in ("jab", "ftilt", "dtilt", "utilt", "fsmash", "usmash", "dsmash"):
                cands.append((m, None, 0))
            if opp.grounded:
                cands.append(("grab", None, 0))
            for run in (2, 4, 6, 8):
                cands.append(("dash_attack", None, run))
            for m in ("nair", "fair", "bair", "uair", "dair"):
                for j in ("short", "full"):
                    cands.append((m, j, 0))
        elif bot.can_act:
            for m in ("nair", "fair", "bair", "uair", "dair"):
                cands.append((m, None, 0))
        out = []
        for m, j, run in cands:
            direction = bot.facing if m in hc.AERIALS else d
            if m in ("fair", "bair", "nair", "uair", "dair") and not bot.grounded:
                direction = bot.facing
            drift = d * 0.6 if m in hc.AERIALS else 0.0
            if not hc.will_connect(self.attacks, bot, opp, m, direction or d, self.stage.floor,
                                   jump=j, run=run, phys=phys, drift=drift):
                continue
            if m in hc.AERIALS and bot.grounded:
                # un aérien depuis le sol ne doit pas l'emmener hors de la scène sans retour
                lx, _ = hc.bot_position(bot, 20, phys, j, drift)
                if not self.stage.over_stage(lx, -2):
                    continue
            true = hc.true_combo(self.attacks, bot, opp, m, j, run)
            score = base.get(m, 1.0) * (0.3 + self._hit_rate(m, opp))
            if kill:
                score *= self._kill_bonus(m)
            if true:
                score *= 3.0
            score /= 1.0 + 0.02 * hc.time_to_hit(self.attacks, bot, m, j, run)   # plus tôt = plus sûr
            out.append((score, m, j, run, true))
        return out

    def _combo(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        """L'adversaire est en hitstun : la suite qui sort AVANT qu'il puisse agir, là où il sera."""
        opts = self._combo_options(bot, opp)
        d = sign(opp.x - bot.x) or bot.facing or 1.0
        if not opts:
            if not bot.grounded:
                return None
            # rien ne touche : on se place là où il va retomber (jongle), sans frapper dans le vide
            tx, ty = hc.predict(opp, 18, self.stage.floor)
            tx = self.stage.clamp(tx, 6)
            if abs(tx - bot.x) > 6:
                self.doing = "suit l'adversaire (combo)"
                return self._start(A.dash(sign(tx - bot.x), 2))
            self.doing = "attend sous l'adversaire"
            return NEUTRAL
        trues = [o for o in opts if o[4]]
        pool = opts
        if trues and self._roll("combo", self.level.combo_quality, self.tick // 30):
            pool = trues                        # que des vrais combos : il ne peut rien faire
        best = max(pool) if self.rng.random() < self.level.combo_quality else \
            self.rng.choices(pool, [o[0] for o in pool])[0]
        _, move, jump, run, true = best
        self.hits.launched(move, self.tick, opp, hc.time_to_hit(self.attacks, bot, move, jump, run))
        drift = d * 0.6 if move in hc.AERIALS else 0.0
        pad = self._start(self._move_action(move, d, bot, max(1, run), jump=jump, drift=drift))
        self.doing = f"{'combo' if true else 'suite'} : {move}" + (f" ({'saut court' if jump == 'short' else 'saut'})" if jump else "")
        return pad

    def _attack(self, bot: Fighter, opp: Fighter, punish: bool) -> Optional[Pad]:
        """Choisit un coup qui va VRAIMENT toucher (position prévue de l'adversaire à la sortie du coup)."""
        if opp.in_hitstun and opp.hitstun_left > 0 and not self.stage.offstage(opp, margin=4):
            pad = self._combo(bot, opp)
            if pad is not None:
                return pad
        dx = opp.x - bot.x
        adx = abs(dx)
        dy = opp.y - bot.y
        d = sign(dx) or bot.facing or 1.0
        kill = opp.percent >= self._kill_percent(opp)
        down = opp.status in S.KNOCKED_DOWN
        combo = opp.in_hitstun or opp.status in S.TUMBLE or opp.status in S.CAPTURED

        if not bot.grounded:
            w = {"nair": 2.0, "fair": 2.5 if d * bot.facing > 0 else 0.0, "bair": 3.0 if d * bot.facing < 0 else 0.0,
                 "uair": 2.5 if dy > 6 else 0.5, "dair": (3.0 if kill else 1.5) if dy < -4 else 0.0}
            pad = self._choose_hit(bot, opp, w, d)
            if pad is not None:
                return pad
            return Pad(lx=d)                  # pas encore à portée : on dérive vers lui

        # au sol : coups depuis la position actuelle
        if kill:
            w = {"fsmash": 3.0, "usmash": 2.5, "dsmash": 2.0, "ftilt": 0.8, "grab": 1.0}
        elif down:
            w = {"dtilt": 3.0, "dsmash": 2.0, "ftilt": 1.5, "jab": 1.0}
        elif combo:
            w = {"utilt": 2.5, "ftilt": 2.0, "dtilt": 1.5, "jab": 1.0, "usmash": 1.0}
        else:
            best = self.rng.random() < self.level.combo_quality
            w = {"grab": 3.0 if best else 1.5, "jab": 1.5, "ftilt": 2.0, "dtilt": 1.5, "utilt": 1.0}
        if self.drill == "bouclier":
            w["grab"] = 0.0
        if opp.status in S.CAPTURED:
            w["grab"] = 0.0
        context = ("punition_tue" if kill else "punition") if punish else None
        pad = self._choose_hit(bot, opp, w, d, context)
        if pad is not None:
            return pad
        # depuis le sol, un aérien en saut court s'il est juste au-dessus
        if 4 < dy < 30 and adx < 22:
            pad = self._choose_hit(bot, opp, {"uair": 2.0, "nair": 1.5}, d)
            if pad is not None:
                return pad
            return self._start(A.aerial("uair", d, bot.facing, short=dy < 18, drift_dir=d * 0.4))

        # rien ne touche d'ici : on se rapproche pour que le coup touche à l'arrivée
        opp_low = abs(dy) < 7
        if opp_low and adx < 50:
            move = "dash_attack" if (kill or down or self.drill == "bouclier"
                                     or self.rng.random() > self.level.combo_quality) else "dash_grab"
            gap = hc.best_spacing(self.attacks, bot.kind, move)
            run = int(max(1, min(14, (adx - gap) / RUN_SPEED)))
            window = self._lag_window(opp)
            if punish and window is not None and hc.time_to_hit(self.attacks, bot, move, run=run) > window:
                # il aura fini son lag avant qu'on arrive : courir dedans, c'est se faire punir
                self.doing = "trop loin pour punir à coup sûr"
                return None
            if self.stage.near_edge(bot.x + d * run * RUN_SPEED, 4):
                return self._start(A.walk(d, 4))
            if adx - gap < 6:
                return self._start(A.walk(d, 3))     # presque à portée : on ajuste en marchant
            return self._launch(move, d, bot, opp, run)
        if adx < 30 and -5 < dy < 35:
            return self._start(A.aerial("toward", d, bot.facing, short=dy < 18, drift_dir=d))
        if punish:
            target = self.stage.clamp(opp.x)
            return self._start(A.dash(sign(target - bot.x), 5))
        return None

    # ------------------------------------------------------- garde du rebord
    def _edgeguard(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        lv = self.level
        chance = 1.0 if self.drill == "remontee" else lv.edgeguard_chance
        if self.careful_recovery and self.drill is None:
            chance *= 0.6          # il meurt souvent hors de la scène : il y va moins loin, moins souvent
        if not self._roll("edgeguard", chance, self.tick // 240):
            return None
        side = self.stage.side(opp.x)
        edge_x = self.stage.ledge_x(side)
        dist_edge = abs(bot.x - edge_x)

        # 2-frame : quand il attrape le rebord, il est vulnérable 2 frames. Le smash bas est plus lent
        # que ça : on le lance AVANT, pour que la hitbox sorte pile quand il s'accroche.
        if dist_edge < 18 and bot.grounded and not (bot.status in BUSY_STATES and bot.frames_left_in_move > 1):
            startup = self._own_startup(bot, S.ATTACK_LW4, 6)
            eta = self._frames_to_ledge(opp, edge_x, side)
            if eta is not None and startup - 1 <= eta <= startup + 1:
                self.doing = "2-frame (anticipé)"
                return self._start(A.dsmash())
        if opp.two_frame and dist_edge < 16:
            self.doing = "2-frame"
            return self._start(A.dsmash())

        # Steve : un bloc posé sur le rebord le recouvre ; l'adversaire ne peut plus s'y accrocher
        if (self._is_steve(bot) and self._can_block(bot, BLOCK_RESERVE) and bot.grounded and dist_edge < 12
                and not opp.on_ledge
                and self.tick - self._ledge_block_at > 240 and not self.stage.ledge_covered(side)
                and opp.y < self.stage.floor + 10):
            if bot.facing != side:
                return Pad(lx=0.3 * side)                   # se tourner vers le vide d'abord
            self._ledge_block_at = self.tick
            self.doing = "bloque le rebord"
            return self._start(A.down_b())

        if opp.on_ledge or opp.status in S.LEDGE:
            return self._ledge_trap(bot, opp, edge_x, side)

        # les options de remontée de l'adversaire : punir quand il arrive sur la scène
        if opp.status in (S.CLIFF_CLIMB, S.CLIFF_ESCAPE, S.CLIFF_ATTACK, S.CLIFF_JUMP1):
            return None

        # sa remontée, simulée avec sa physique : où et comment va-t-il revenir ?
        rec = self._opp_recovery(opp)
        spent = not opp.up_b_available and opp.jumps_left == 0
        if rec is not None and not rec.safe and (spent or self.physics.get(opp.kind).up_b_n > 0):
            # il ne peut plus revenir : sortir le chercher, c'est risquer sa vie pour rien
            stand_x = edge_x - side * 10
            if abs(bot.x - stand_x) > 6:
                return self._do(A.walk(sign(stand_x - bot.x), 3), "le laisse tomber (il ne revient pas)")
            self.doing = "le laisse tomber (il ne revient pas)"
            return NEUTRAL
        tactic = self.matchup.edgeguard
        chase = chance * self.matchup.chase
        if (tactic == "frapper_charge" and opp.status == S.SPECIAL_HI and abs(opp.vx) + abs(opp.vy) < 1.2
                and bot.grounded and abs(bot.x - edge_x) < 30):
            # Fox / Falco / Wolf / Ness / Lucas : immobile pendant sa charge. On saute le frapper
            # s'il le coup touche ET qu'on revient ; sinon on garde le rebord (2-frame plus haut)
            chase = max(chase, 0.9)
        if rec is not None and rec.plan is not None and rec.plan.via == "scène" or (
                tactic == "attendre" and rec is not None and abs(opp.x - edge_x) > 25):
            # il revient par le haut, ou il se téléporte / a trop de sauts : on l'attend là où il va
            # se poser, prêt à punir l'atterrissage (au lieu de le poursuivre loin pour rien)
            land_x = edge_x - side * (18 if tactic == "attendre" else 14)
            if abs(bot.x - land_x) > 6:
                return self._do(A.dash(sign(land_x - bot.x), 3), "attend ton atterrissage")

        stand_x = edge_x - side * 8
        if (rec is None or rec.plan is None or rec.plan.via != "scène") and abs(bot.x - stand_x) > 6:
            self.doing = "se place au rebord"
            return self._start(A.dash(sign(stand_x - bot.x), 3))

        kill = opp.percent >= self._kill_percent(opp)
        # sous le rebord ou juste devant : un coup au sol qui VA le toucher (sa chute est prévue)
        pad = self._choose_hit(bot, opp, {"dsmash": 2.5, "dtilt": 2.0, "ftilt": 1.5,
                                          "fsmash": 3.0 if kill else 0.5}, side)
        if pad is not None:
            self.doing = "frappe au rebord"
            return pad
        # sortir le frapper en l'air : seulement si le coup touche ET qu'on peut revenir ensuite
        if chase > 0.5 and self._can_return(replace(bot, grounded=False, vy=0.0), after=20, drift=side):
            for jump in ("short", "full"):
                ok = [m for m in ("fair", "nair", "bair", "dair")
                      if hc.will_connect(self.attacks, bot, opp, m, side, self.stage.floor, jump=jump,
                                         phys=self._phys(bot), drift=side * 0.5)
                      and (m != "bair" or bot.facing == -side) and (m != "fair" or bot.facing == side)]
                if ok:
                    move = max(ok, key=lambda m: self.KILL_BASE.get(m, 1.0))
                    self.hits.launched(move, self.tick, opp, hc.reach_of(self.attacks, bot.kind, move).startup)
                    return self._do(self._move_action(move, side, bot, jump=jump, drift=side * 0.5),
                                    f"sort le frapper ({move})")
        if bot.facing != side:
            return Pad(lx=0.3 * side)                       # se tourner vers le vide
        self.doing = "attend la remontée"
        return NEUTRAL

    def _mine_action(self) -> Action:
        self._last_mine = self.tick
        return A.mine()

    @staticmethod
    def _has(f: Fighter, material: str, n: int = 1) -> bool:
        """Steve a-t-il cette ressource ? Inconnu (ancien plugin) : on suppose que oui."""
        return f.materials is None or f.materials.get(material, 0) >= n

    @staticmethod
    def _block_stock(f: Fighter) -> Optional[int]:
        """De quoi faire des blocs (terre, bois, pierre). None = inconnu (ancien plugin)."""
        m = f.materials
        if m is None:
            return None
        return m.get("terre", 0) + m.get("bois", 0) + m.get("pierre", 0)

    def _can_block(self, f: Fighter, reserve: int = 0) -> bool:
        """Un bloc se fabrique avec de la terre, du bois ou de la pierre. `reserve` : ce qu'on garde
        de côté pour remonter (un bloc au rebord ne doit pas coûter la remontée suivante)."""
        stock = self._block_stock(f)
        return stock is None or stock > reserve

    def _material_need(self, f: Fighter) -> int:
        """0 : rien ne manque ; 1 : à compléter quand c'est calme ; 2 : urgent (la remontée en dépend)."""
        stock = self._block_stock(f)
        if stock is None:
            return 1
        iron = f.materials.get("fer", 0)
        if stock < BLOCK_RESERVE * 2:
            return 2
        if stock < 12 or iron < 3:
            return 1
        return 0

    def _needs_materials(self, f: Fighter) -> bool:
        return self._material_need(f) > 0

    @staticmethod
    def _is_steve(f: Fighter) -> bool:
        return f.kind == STEVE

    def _own_startup(self, bot: Fighter, status: int, default: int) -> int:
        """Frames avant que le coup du bot touche : appris en le regardant jouer, sinon valeur moyenne."""
        info = self.attacks.get(bot.kind, status)
        return int(round(info.startup)) if info is not None else default

    def _frames_to_ledge(self, opp: Fighter, edge_x: float, side: float, horizon: int = 20) -> Optional[int]:
        """Dans combien de frames l'adversaire (hors de la scène) va attraper ce rebord, s'il y va."""
        if opp.grounded or opp.on_ledge or not self.stage.offstage(opp) or opp.invincible:
            return None
        if self.stage.side(opp.x) != side:
            return None
        x, y, vx, vy = opp.x, opp.y, opp.vx, opp.vy
        rising = opp.status == S.SPECIAL_HI or opp.helpless
        for t in range(1, horizon + 1):
            x += vx
            y += vy
            if not rising:
                vy = max(-3.0, vy - 0.09)        # gravité moyenne
            # zone d'accroche : juste à l'extérieur du bord, un peu sous le niveau du sol
            if abs(x - (edge_x + side * 3)) < 7 and self.stage.floor - 22 < y < self.stage.floor + 4:
                return t
        return None

    def _ledge_trap(self, bot: Fighter, opp: Fighter, edge_x: float, side: float) -> Pad:
        lv = self.level
        fav = self.profile.favorite_ledge_option() if lv.reads_habits else None
        if self.learner is not None and self._recovery_plan is None and self.tick % 30 == 0:
            ctx = self._ctx("rebord_adv")
            spot = self.learner.choose(ctx, ["pres", "loin"], [1.0, 1.0], self.rng)
            self._trap_gap = 12 if spot == "pres" else 20
            self.learner.record(ctx, spot, self.tick, bot, opp)
        gap = self._trap_gap or (12 if fav == "remontée" else 20)
        stand_x = edge_x - side * gap
        if abs(bot.x - stand_x) > 5:
            self.doing = "piège au rebord"
            return self._start(A.dash(sign(stand_x - bot.x), 3))
        if bot.facing != side:
            return Pad(lx=0.3 * side)
        self.doing = f"piège au rebord ({fav or 'attente'})"
        return Pad(shield=True) if fav == "attaque" else NEUTRAL

    # ---------------------------------------------------------- neutre
    def _neutral(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        dx = opp.x - bot.x
        adx = abs(dx)
        dy = opp.y - bot.y
        d = sign(dx)
        aggr = self.aggression

        if self.rng.random() < lv.mistake_rate:
            return self._start(self._random_action(bot, d))

        if self._opp_untouchable(opp) and adx < 40:
            # il est invincible : on se place juste hors de portée et on attend la fin
            self.doing = "attend la fin de son invincibilité"
            return self._start(A.dash(-d, 3) if adx < 18 and not self.stage.near_edge(bot.x - d * 15, 0)
                               else A.idle(3))

        # le bot est invincible (réapparition, mode Intouchable) : aucun risque, on fonce
        if (bot.invincible or self.intangible) and not self._opp_untouchable(opp):
            if not bot.grounded and dy < -4 and adx < 30:
                self.doing = "fonce sur toi (invincible)"
                return self._start(A.ff_dair(d))
            if adx > 22:
                self.doing = "fonce sur toi (invincible)"
                return self._start(A.dash_grab(d, int(max(1, min(12, (adx - 10) / RUN_SPEED))))
                                   if opp.grounded and abs(dy) < 7
                                   else A.aerial("toward", d, bot.facing, short=dy < 18, drift_dir=d))
            pad = self._attack(bot, opp, punish=True)
            if pad is not None:
                return pad

        # disjoint : l'adversaire a une épée / un coup long. Rester dans sa portée en marchant, c'est
        # se faire toucher. On reste juste à l'extérieur et on punit quand il frappe dans le vide.
        reach = self.attacks.poke_range(opp.kind) if opp.grounded and bot.grounded else None
        if reach is not None and abs(dy) < 8:
            own = self.attacks.reach(bot.kind, S.ATTACK_S3) or 0.0
            whiffed = (opp.status in S.ATTACKS and not opp.hitboxes and self._opp_move_had_hitbox
                       and opp.frames_left_in_move > adx / RUN_SPEED + 3)
            if whiffed and adx < reach + 30:
                self.doing = "punit le coup dans le vide"
                return self._start(A.dash_grab(d, int(max(1, (adx - 10) / RUN_SPEED))))
            danger = reach + 4 > adx > max(own, 14) and opp.status not in S.ATTACKS
            if danger and not self.stage.near_edge(bot.x - d * 15, 0):
                self.doing = "hors de portée de son épée"
                return self._start(A.dash(-d, 3) if self.rng.random() < 0.7 else A.shield(6))
            if own > reach - 2 and own - 2 < adx < own + 3:
                self.doing = "touche à distance (portée)"
                return self._start(A.ftilt(d))

        # l'adversaire est sur une plateforme au-dessus : on le suit ou on le frappe par en dessous
        if opp.grounded and dy > 8 and self.stage.on_platform(opp) and bot.grounded:
            plat = self.stage.platform_at(opp.x, opp.y)
            if adx < 12 and dy < 28:
                self.doing = "frappe sous la plateforme"
                return self._start(A.aerial("uair", d, bot.facing, short=dy < 18, drift_dir=d * 0.3))
            if plat is not None and adx < 55:
                # viser le milieu de la plateforme (pas le bord, sinon on tombe à côté)
                target = max(plat[0] + 4, min(plat[1] - 4, opp.x))
                td = target - bot.x
                if abs(td) > 40:
                    return self._start(A.dash(sign(td), int(min(10, (abs(td) - 35) / RUN_SPEED) + 1)))
                self.doing = "monte sur ta plateforme"
                return self._start(A.jump_to_platform(sign(td) if abs(td) > 3 else 0.0, dy,
                                                      min(1.0, abs(td) / 30 + 0.2)))

        # sur une plateforme alors que l'adversaire est en bas : on traverse
        if self.stage.on_platform(bot) and dy < -6 and adx < 35:
            return self._start(A.platform_drop())

        # se sortir du coin : l'adversaire nous coince contre le bord
        if self.stage.near_edge(bot.x, 14) and self.stage.side(bot.x) == -d and adx < 30:
            return self._start(A.aerial("toward", d, bot.facing, short=False, drift_dir=d))

        # Steve loin de toi : il mine (bois, pierre, fer, de quoi avoir ses meilleurs coups)
        need = self._material_need(bot) if self._is_steve(bot) else 0
        if (need and bot.grounded and adx > (35 if need == 2 else 55)
                and self.tick - self._last_mine > (90 if need == 2 else 180)
                and not self.stage.near_edge(bot.x, 6) and not (opp.status in S.ATTACKS and adx < 70)
                and not self.stage.offstage(opp)):
            self.doing = "mine"
            return self._start(self._mine_action())

        # un bloc de Steve entre nous, à hauteur du corps : on saute par-dessus au lieu de foncer dedans
        if bot.grounded and adx > 8 and self.stage.block_between(bot.x, opp.x, bot.y):
            self.doing = "saute le bloc"
            return self._start(A.jump(d))

        pad = self._spacing(bot, opp)
        if pad is not None:
            return pad

        if adx > 50:
            target = self.stage.clamp(opp.x)
            if self.rng.random() < 0.15:
                return self._start(A.jump(sign(target - bot.x)))
            self.doing = "approche"
            return self._start(A.dash(sign(target - bot.x), 10))

        shields_a_lot = self.profile.shield_rate() > 0.5 and lv.reads_habits
        if opp.shielding and self.drill != "bouclier" and self._connects(bot, opp, "grab", d):
            return self._launch("grab", d, bot, opp)

        if adx > 24:
            run = int(max(1, min(12, (adx - 10) / RUN_SPEED)))
            back_ok = not self.stage.near_edge(bot.x - d * 20, 0)
            # l'aérien d'approche ne vaut que s'il arrive sur lui (saut + dérive ~12 unités avant la hitbox)
            lunge = replace(bot, x=bot.x + d * 12)
            aerial_hits = self._connects(lunge, opp, "fair", d)
            options: Dict[str, Option] = {
                "aerial": (3 * aggr if aerial_hits else 0.3 * aggr,
                           self._tracked("fair", opp, lambda: A.aerial("toward", d, bot.facing, short=True,
                                                                        drift_dir=d)) if aerial_hits
                           else (lambda: A.aerial("toward", d, bot.facing, short=True, drift_dir=d))),
                "dash_grab": (0 if self.drill == "bouclier" else 2 * aggr + (3 if shields_a_lot else 0),
                              lambda: A.dash_grab(d, run)),
                "wait": (2 * (1 - aggr), lambda: A.idle(6)),
                "walk": (1.5, lambda: A.walk(d, 8)),
                "dash_back": ((1 - aggr) if back_ok else 0, lambda: A.dash(-d, 6)),
                "dash_dance": (2.0 if back_ok else 0, lambda: A.dash_dance(d, 3)),
                "rar": (2.5 if back_ok else 0, lambda: A.rar_bair(d)),
                "jc_usmash": (1.5 if adx < 45 else 0, lambda: A.jc_usmash(d, run)),
                "taunt": (0.6 if adx > 40 else 0, A.taunt),
            }
            if self._is_steve(bot) and bot.grounded:
                # Steve : miner quand il est loin (bois, pierre, fer pour ses coups), wagonnet pour arriver
                options["mine"] = (3.0 if adx > 55 and self.tick - self._last_mine > 120
                                   and self._needs_materials(bot) else 0, self._mine_action)
                options["wagonnet"] = (1.5 if opp.grounded and abs(dy) < 6 and adx < 80
                                       and self._has(bot, "fer") else 0, lambda: A.minecart(d))
            return self._pick("approche", options, bot, opp)

        # proche
        if dy > 15 and adx < 16:
            return self._start(A.aerial("uair", d, bot.facing, short=dy < 25, drift_dir=d * 0.3))
        pad = self._attack(bot, opp, punish=False) if opp.status in BUSY_STATES else None
        if pad is not None:
            return pad
        # chaque option n'est gardée que si le coup qu'elle lance VA toucher (sinon c'est un coup dans le vide
        # qui se fait punir) ; son poids suit aussi son taux de réussite appris contre toi
        candidates = {
            "jab": ("jab", 2.0, A.jab),
            "ftilt": ("ftilt", 2.0, lambda: A.ftilt(d)),
            "dtilt": ("dtilt", 1.5, lambda: A.dtilt(d)),
            "grab": ("grab", 0 if self.drill == "bouclier" else (3.0 if shields_a_lot else 1.5), A.grab),
            "nair": ("nair", 2.0, lambda: A.aerial("nair", d, bot.facing, short=True, drift_dir=-d * 0.5)),
            "double_nair": ("nair", 2.5, lambda: A.double_nair(d * 0.4)),
            "ff_dair": ("dair", 1.5, lambda: A.ff_dair(d)),
            "jc_usmash": ("usmash", 1.5, lambda: A.jc_usmash(d, 1)),
        }
        options = {name: (w * (0.3 + self._hit_rate(move, opp)), self._tracked(move, opp, build))
                   for name, (move, w, build) in candidates.items()
                   if w > 0 and self._connects(bot, opp, move, d)}
        if not options:
            zone = SP.threat_zone(self.attacks, opp.kind, self.level.reaction_max)
            back_ok = not self.stage.near_edge(bot.x - d * 18, 0)
            if adx < zone and back_ok and SP.own_reach(self.attacks, bot.kind) < zone - 2:
                # il touche plus loin que nous : avancer à pied dans sa portée, c'est se faire frapper
                return self._do(A.dash(-d, 4), "sort de ta portée")
            # trop loin pour toucher : on avance jusqu'au bout de la portée, sans frapper dans le vide
            self.doing = "se met à portée"
            return self._start(A.walk(d, 3))
        return self._pick("proche", options, bot, opp)

    # ------------------------------------------------------------ espacement
    def _spacing(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        """Jeu à la limite de sa portée : couper son approche, contrer son saut, reculer hors de sa
        portée, ou attendre juste à l'extérieur qu'il se découvre. None : rien de spécial à faire."""
        lv = self.level
        if not bot.grounded or self.stage.offstage(opp, margin=4) or opp.status in S.NOT_IN_PLAY:
            return None
        if self.rng.random() > lv.punish_chance:
            return None                       # les petits niveaux ne lisent pas l'espacement
        dx = opp.x - bot.x
        adx, dy, d = abs(dx), opp.y - bot.y, sign(dx) or 1.0
        zone = SP.threat_zone(self.attacks, opp.kind, lv.reaction_max)
        mine = SP.own_reach(self.attacks, bot.kind)
        closing = SP.closing_speed(bot, opp)
        back_ok = not self.stage.near_edge(bot.x - d * 18, 0)
        kill = opp.percent >= self._kill_percent(opp)

        # 1. il saute vers nous : on le frappe en l'air (anti-air) ou on recule hors de son aérien
        if not opp.grounded and 0 < dy < 40 and adx < zone + 22 and (closing > 0.3 or adx < 14):
            w = {"utilt": 2.5, "usmash": 3.0 if kill else 1.5, "uair": 2.0, "nair": 1.5}
            pad = self._choose_hit(bot, opp, w, d, "anti_air")
            if pad is not None:
                self.doing = "anti-air"
                return pad
            if back_ok and adx < zone + 8:
                return self._do(A.dash(-d, 5), "recule hors de ton aérien")
            return None

        if not opp.grounded or abs(dy) > 8 or opp.status in BUSY_STATES:
            return None

        # 2. il fonce sur nous : on lance le coup qui le cueille à l'arrivée
        if closing > 0.8 and adx < zone + 25:
            w = {"ftilt": 2.5, "dtilt": 2.0, "jab": 1.5, "grab": 1.0,
                 "fsmash": 2.5 if kill else 0.0, "dsmash": 1.0 if kill else 0.0}
            pad = self._choose_hit(bot, opp, w, d, "coupe_approche")
            if pad is not None:
                self.doing = "coupe ton approche"
                return pad
            soon = SP.frames_until_inside(bot, opp, zone)
            if soon is not None and soon < 8 and back_ok:
                return self._do(A.dash(-d, 4), "recule devant ta course")
            return None

        # 3. dans sa portée sans pouvoir frapper le premier : on en sort
        if adx < zone and mine < zone - 2 and back_ok:
            return self._do(A.dash(-d, 4), "sort de ta portée")

        # 4. juste à l'extérieur de sa portée : on attend qu'il se découvre, on le provoque, ou on y va
        if zone <= adx < zone + SP.BAND and adx > mine - 2:
            aggr = self.aggression
            options: Dict[str, Option] = {
                "attend": (2.0 * (1 - aggr) + 0.5, lambda: A.idle(5)),
                "dash_dance": (1.5 if back_ok else 0.0, lambda: A.dash_dance(d, 2)),
                "recule": (1.0 * (1 - aggr) if back_ok else 0.0, lambda: A.walk(-d, 5)),
                "avance": (1.2 * aggr, lambda: A.walk(d, 4)),
                "bouclier": (0.4, lambda: A.shield(8)),
            }
            pad = self._pick("limite", options, bot, opp)
            self.doing = "à la limite de ta portée"
            return pad
        return None

    def _drill_punish(self, bot: Fighter, opp: Fighter) -> Pad:
        """Entraînement punition : le bot lance des attaques lentes à portée puis reste dans son lag."""
        dx = opp.x - bot.x
        d = sign(dx)
        if abs(dx) > 30:
            return self._start(A.walk(d, 8))
        if abs(dx) < 12:
            return self._start(A.dash(-d, 4))
        self.doing = "attaque risquée (punis-la !)"
        return self._start(self.rng.choice([A.fsmash(d), A.dsmash(), A.usmash(),
                                            A.aerial("toward", d, bot.facing, short=False, fastfall=False)]))

    def _random_action(self, bot: Fighter, d: float) -> Action:
        return self.rng.choice([
            A.fsmash(d), A.roll(self.rng.choice([-1.0, 1.0])), A.jump(d), A.spot_dodge(),
            A.neutral_b(), A.side_b(d), A.idle(15), A.aerial("nair", d, bot.facing),
        ])
