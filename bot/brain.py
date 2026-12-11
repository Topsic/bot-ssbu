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
probabilité de réussir chacune de ces étapes.
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import replace
from typing import Deque, Dict, Optional

from . import actions as A
from . import constants as S
from .actions import Action
from .difficulty import Difficulty
from .gamepad import NEUTRAL, Pad
from .profiler import OpponentProfile
from .stage import StageModel
from .telemetry import Fighter, GameState

BUSY_STATES = (S.ATTACKS | S.DODGES | S.GRABS
               | {S.LANDING_ATTACK_AIR, S.LANDING_FALL_SPECIAL, S.GUARD_OFF, S.JUMP_SQUAT,
                  S.CATCH_ATTACK, S.THROW, S.PASSIVE, S.PASSIVE_FB, S.DOWN_STAND,
                  S.DOWN_STAND_FB, S.DOWN_STAND_ATTACK, S.CLIFF_CLIMB, S.CLIFF_ATTACK,
                  S.CLIFF_ESCAPE, S.CLIFF_JUMP1, S.CLIFF_JUMP2, S.CLIFF_JUMP3})
HOLDING = {S.CATCH_WAIT, S.CATCH_PULL, S.CATCH_DASH_PULL}

RUN_SPEED = 2.0       # unités par frame, valeur moyenne d'un dash
HURT_RADIUS = 5.5     # demi-largeur approximative d'un perso
UP_B_RANGE = 45.0     # distance où un haut+B moyen rattrape le rebord


def sign(v: float) -> float:
    return 1.0 if v >= 0 else -1.0


def _seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


class Brain:
    def __init__(self, level: Difficulty, seed: Optional[int] = None) -> None:
        self.level = level
        self.rng = random.Random(seed)
        self.reset()

    # ------------------------------------------------------------------ état
    def reset(self) -> None:
        self.stage = StageModel()
        self.profile = OpponentProfile()
        self.history: Deque[Fighter] = deque(maxlen=90)
        self.action: Optional[Action] = None
        self.tick = 0
        self.next_decision = 0
        self.delay = self.level.reaction_min
        self.doing = "en attente"
        self.mash_step = 0
        self.wait_until = 0
        self._rolls: Dict[str, tuple] = {}
        self._opp_move_status = -1
        self._opp_move_had_hitbox = False
        self._calm_frames = 0
        self._tech_lock = 0
        self._last_kill_pct = 0.0

    def set_level(self, level: Difficulty) -> None:
        self.level = level
        self.delay = level.reaction_min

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

    def _start(self, action: Action) -> Pad:
        self.action = action
        self.doing = action.name
        return action.next_pad()

    def _perceive(self) -> Fighter:
        """L'adversaire tel que le bot le 'voit' : avec le retard de réaction du niveau."""
        if self.tick % 20 == 0:
            self.delay = self.rng.randint(self.level.reaction_min, self.level.reaction_max)
        idx = min(self.delay, len(self.history) - 1)
        return self.history[-1 - idx]

    def _predict(self, f: Fighter, frames: int) -> Fighter:
        if frames <= 0:
            return f
        return replace(f, x=f.x + f.vx * frames, y=f.y + f.vy * frames, hitboxes=[
            replace(h, x1=h.x1 + f.vx * frames, x2=h.x2 + f.vx * frames,
                    y1=h.y1 + f.vy * frames, y2=h.y2 + f.vy * frames) for h in f.hitboxes])

    def _noise(self, pad: Pad) -> Pad:
        n = self.level.stick_noise
        if n <= 0 or (pad.lx == 0 and pad.ly == 0):
            return pad
        clamp = lambda v: max(-1.0, min(1.0, v))  # noqa: E731
        return pad.copy(lx=clamp(pad.lx + self.rng.gauss(0, n)), ly=clamp(pad.ly + self.rng.gauss(0, n)))

    def _kill_percent(self, opp: Fighter) -> float:
        # plus l'adversaire est proche d'un bord, plus il meurt tôt
        return 130.0 - 0.45 * min(abs(opp.x), self.stage.edge + 20)

    # ------------------------------------------------------------ boucle
    def step(self, state: GameState) -> Pad:
        self.tick += 1
        bot = state.bot
        self.history.append(state.opp)
        self.stage.observe(bot)
        self.stage.observe(state.opp)
        opp = self._perceive()
        self._track_opp_move(opp)
        self.profile.observe(opp, abs(opp.x - bot.x))

        if not state.in_match or bot.status in S.NOT_IN_PLAY:
            self.action = None
            self.doing = "hors combat"
            return NEUTRAL
        return self._noise(self._think(bot, opp))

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
        if bot.in_hitstun or bot.status in S.HIT:
            self.action = None
            return self._hitstun(bot, opp)
        if bot.status in S.KNOCKED_DOWN:
            return self._getup(bot, opp)

        # 2. finir une action non annulable... sauf si le jeu ne l'a pas encore engagée
        #    (ex : les frames de relâchement après un coup) et qu'une attaque arrive
        if self.action and not self.action.done and not self.action.interruptible:
            committed = (self.action.index < 2 or bot.on_ledge or self.stage.offstage(bot)
                         or (bot.status in BUSY_STATES and bot.frames_left_in_move > 1))
            if not committed:
                pad = self._defend(bot, opp)
                if pad is not None:
                    return pad
            return self.action.next_pad()

        # 3. rebord
        if bot.on_ledge or bot.status in S.LEDGE:
            return self._ledge(bot, opp)

        # 4. remontée
        if self.stage.offstage(bot):
            return self._recover(bot, opp)

        # le bot tient l'adversaire : projection
        if bot.status in HOLDING:
            return self._throw(bot, opp)

        # 5. défense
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
        return self._neutral(bot, opp)

    # ------------------------------------------------------- subir des coups
    def _hitstun(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        episode = self.tick // 120
        good_di = self._roll("di", lv.di_quality, episode)
        center = -sign(bot.x)
        if good_di:
            if bot.percent > 80:
                self.doing = "DI de survie"
                lx, ly = center, 0.7            # vers la scène et vers le haut
            else:
                self.doing = "DI anti-combo"
                lx, ly = sign(bot.x - opp.x), 0.0  # s'éloigner de l'adversaire
        else:
            self.doing = "DI ratée"
            lx, ly = self.rng.uniform(-1, 1), self.rng.uniform(-1, 1)

        # tech : appuyer sur bouclier peu avant de toucher le sol
        falling = bot.vy < -0.5 and not bot.grounded
        if falling and self.tick >= self._tech_lock and abs(bot.x) < self.stage.edge + 2:
            frames_to_ground = (bot.y - self.stage.floor) / max(0.5, -bot.vy)
            window = 2 + lv.lookahead
            if frames_to_ground <= window:
                self._tech_lock = self.tick + 40   # le jeu bloque le tech 40 frames après un appui
                if self._roll("tech", lv.tech_chance, self.tick // 60):
                    self.doing = "tech"
                    d = center if self.stage.near_edge(bot.x, 25) else 0.0
                    return Pad(shield=True, lx=d)
        return Pad(lx=lx, ly=ly)

    def _getup(self, bot: Fighter, opp: Fighter) -> Pad:
        if self.action and not self.action.done:
            return self.action.next_pad()
        close = abs(opp.x - bot.x) < 18
        if close and self.rng.random() < 0.5 + 0.4 * self.level.punish_chance:
            return self._start(A.getup_attack())
        if self.stage.near_edge(bot.x, 25):
            return self._start(A.getup_roll(-sign(bot.x)))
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

        toward = -sign(bot.x)
        dist = abs(opp.x - bot.x)
        opp_busy = opp.status in BUSY_STATES and opp.frames_left_in_move > 15
        if opp.hitboxes and dist < 30:
            return NEUTRAL  # on reste accroché le temps que l'attaque passe
        if dist > 40 or opp_busy:
            return self._start(A.ledge_getup(toward))
        if dist < 15:
            options = [A.ledge_attack(), A.ledge_roll(), A.ledge_jump(), A.ledge_drop_aerial(toward)]
        else:
            options = [A.ledge_jump(), A.ledge_getup(toward), A.ledge_roll(), A.ledge_drop_aerial(toward)]
        if lv.reads_habits and opp.shielding:
            return self._start(A.ledge_roll())
        return self._start(self.rng.choice(options))

    # ----------------------------------------------------------- remontée
    def _recover(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        side = sign(bot.x)
        toward = -side
        ledge_x = self.stage.ledge_x(side)
        dx = abs(bot.x - ledge_x)
        below = self.stage.floor - bot.y          # > 0 : on est sous le niveau du sol
        dist = math.hypot(dx, below)
        clumsy = not self._roll("recovery", lv.recovery_skill, self.tick // 180)

        if bot.helpless or bot.status == S.SPECIAL_HI:
            self.doing = "remontée (chute libre)"
            return Pad(lx=toward)
        if bot.status in (S.JUMP_SQUAT,) or (self.action and not self.action.done):
            return self.action.next_pad() if self.action and not self.action.done else Pad(lx=toward)

        # double saut dès qu'on chute sous le rebord, ou qu'on est loin
        if bot.jumps_left > 0 and bot.vy <= 0 and (below > -5 or dx > 60):
            if not clumsy or self.rng.random() < 0.5:
                return self._start(A.double_jump(toward))

        # haut+B quand le rebord est à portée (ou trop tôt si le bot est maladroit)
        reach = UP_B_RANGE * (1.4 if clumsy else 1.0)
        if bot.up_b_available and (dist < reach or (bot.jumps_left == 0 and below > 15)):
            if bot.jumps_left == 0 or below > 10 or clumsy:
                return self._start(A.up_b(toward))

        # dernier recours : esquive aérienne vers le rebord
        if bot.jumps_left == 0 and not bot.up_b_available and bot.airdodge_available and dist < 25:
            return self._start(A.air_dodge(toward, 0.6))

        self.doing = "dérive vers la scène"
        return Pad(lx=toward)

    # ----------------------------------------------------------- défense
    def _threat(self, bot: Fighter, opp: Fighter, horizon: int) -> Optional[int]:
        """Dans combien de frames une hitbox adverse touche le bot (None = pas de danger)."""
        rel_vx = opp.vx - bot.vx
        rel_vy = opp.vy - bot.vy
        points = [(bot.x, bot.y + 2), (bot.x, bot.y + 7), (bot.x, bot.y + 12)]
        for t in range(horizon + 1):
            ox, oy = rel_vx * t, rel_vy * t
            for h in opp.hitboxes:
                for px, py in points:
                    if _seg_dist(px, py, h.x1 + ox, h.y1 + oy, h.x2 + ox, h.y2 + oy) <= h.radius + HURT_RADIUS:
                        return t
        return None

    def _startup_threat(self, bot: Fighter, opp: Fighter) -> bool:
        """L'adversaire a lancé une attaque (pas encore de hitbox) et le bot est à portée."""
        if opp.status not in S.ATTACKS or opp.hitboxes or self._opp_move_had_hitbox:
            return False
        dx = bot.x - opp.x
        dy = bot.y - opp.y
        facing_bot = sign(dx) == opp.facing or opp.status == S.ATTACK_AIR or opp.status in S.SPECIALS
        reach = 34 if opp.status in S.SLOW_STARTUP or opp.status == S.ATTACK_DASH else 26
        return facing_bot and abs(dx) < reach and -15 < dy < 25

    def _defend(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        lv = self.level
        dist = abs(opp.x - bot.x)
        grab_threat = opp.status in (S.CATCH, S.CATCH_DASH, S.CATCH_TURN) and dist < 20 and bot.grounded
        horizon = 3 + lv.lookahead
        t = self._threat(bot, opp, horizon)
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
        if lv.parry and bot.shielding and t is not None and t <= 2:
            return self._start(A.parry())
        self.doing = "bouclier"
        return Pad(shield=True)

    def _out_of_shield(self, bot: Fighter, opp: Fighter) -> Pad:
        lv = self.level
        dx = opp.x - bot.x
        d = sign(dx)
        opp_stuck = (opp.status in S.ATTACKS and not opp.hitboxes and self._opp_move_had_hitbox) \
            or opp.status in S.VULNERABLE
        if opp_stuck and abs(dx) < 30 and self._roll("oos", lv.punish_chance, self._opp_move_status + self.tick // 60):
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
        kill = opp.percent >= self._kill_percent(opp) - 10
        if kill:
            # projeter vers le bord le plus proche
            edge_dir = sign(bot.x) if abs(bot.x) > 10 else bot.facing
            return self._start(A.throw(edge_dir, 0.0))
        if opp.percent < 60:
            return self._start(A.throw(0.0, 1.0))      # projection haut -> combo
        return self._start(A.throw(0.0, -1.0) if self.rng.random() < 0.5 else A.throw(bot.facing, 0.0))

    def _opp_open(self, opp: Fighter) -> bool:
        if opp.status in S.VULNERABLE:
            return True
        if opp.status in S.ATTACKS and not opp.hitboxes and self._opp_move_had_hitbox:
            return opp.frames_left_in_move > 6       # lag de fin d'attaque
        if opp.status in S.DODGES:
            return 0 < opp.frames_left_in_move < 12  # fin de roulade / d'esquive
        if opp.in_hitstun and opp.hitstun_left > 8:
            return True                              # combo
        return False

    def _punish(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        lv = self.level
        if self.stage.offstage(opp, margin=4) or not self._opp_open(opp):
            return None
        if not self._roll("punish", lv.punish_chance, hash((opp.status, self.tick // 60))):
            return None
        return self._attack(bot, opp, punish=True)

    def _attack(self, bot: Fighter, opp: Fighter, punish: bool) -> Optional[Pad]:
        """Choisit le meilleur coup pour toucher l'adversaire depuis la position actuelle."""
        dx = opp.x - bot.x
        adx = abs(dx)
        dy = opp.y - bot.y
        d = sign(dx)
        kill = opp.percent >= self._kill_percent(opp)
        opp_low = opp.grounded or opp.y - self.stage.floor < 8
        if kill:
            self._last_kill_pct = self._kill_percent(opp)

        if not bot.grounded:
            if adx < 25 and -10 < dy < 25:
                kind = "uair" if dy > 12 and adx < 12 else ("dair" if dy < -8 else "toward")
                return self._start(A.air_attack(kind, d, bot.facing))
            return Pad(lx=d)

        if opp_low:
            if adx < 13:
                if kill:
                    return self._start(A.usmash() if dy > 4 else A.fsmash(d))
                if opp.status in S.KNOCKED_DOWN:
                    return self._start(A.dtilt(d))
                if opp.status in S.CAPTURED or opp.status in S.HIT:
                    return self._start(A.ftilt(d))
                return self._start(A.grab())
            if adx < 45:
                run = int(max(1, min(14, (adx - 10) / RUN_SPEED)))
                if self.stage.near_edge(bot.x + d * run * RUN_SPEED, 4):
                    return self._start(A.walk(d, 4))
                if kill or opp.status in S.KNOCKED_DOWN:
                    return self._start(A.dash_attack(d, run))
                return self._start(A.dash_grab(d, run))
            return self._start(A.dash(d, 6))

        # adversaire en l'air
        if adx < 14 and 8 < dy < 30:
            if kill and dy < 18:
                return self._start(A.usmash())
            return self._start(A.aerial("uair", d, bot.facing, short=dy < 20, drift_dir=d * 0.4))
        if adx < 30 and -5 < dy < 35:
            return self._start(A.aerial("toward", d, bot.facing, short=dy < 18, drift_dir=d))
        if punish:
            target = self.stage.clamp(opp.x)
            return self._start(A.dash(sign(target - bot.x), 5))
        return None

    # ------------------------------------------------------- garde du rebord
    def _edgeguard(self, bot: Fighter, opp: Fighter) -> Optional[Pad]:
        lv = self.level
        if not self._roll("edgeguard", lv.edgeguard_chance, self.tick // 240):
            return None
        side = sign(opp.x)
        edge_x = self.stage.ledge_x(side)
        dist_edge = abs(bot.x - edge_x)

        # adversaire qui s'accroche : 2 frames de vulnérabilité
        if opp.two_frame and dist_edge < 16:
            return self._start(A.dsmash())

        if opp.on_ledge or opp.status in S.LEDGE:
            return self._ledge_trap(bot, opp, edge_x, side)

        # les options de remontée de l'adversaire : punir quand il arrive sur la scène
        if opp.status in (S.CLIFF_CLIMB, S.CLIFF_ESCAPE, S.CLIFF_ATTACK, S.CLIFF_JUMP1):
            return None

        stand_x = edge_x - side * 8
        if abs(bot.x - stand_x) > 6:
            self.doing = "se place au rebord"
            return self._start(A.dash(sign(stand_x - bot.x), 3))

        dx = abs(opp.x - edge_x)
        dy = opp.y - self.stage.floor
        if dx < 22 and -22 < dy < 2:
            return self._start(A.dsmash())                  # frappe sous le rebord
        if dx < 28 and 0 <= dy < 25 and lv.edgeguard_chance > 0.5:
            return self._start(A.aerial("toward", side, bot.facing, short=True, drift_dir=0.0,
                                        fastfall=False))
        if bot.facing != side:
            return Pad(lx=0.3 * side)                       # se tourner vers le vide
        self.doing = "attend la remontée"
        return NEUTRAL

    def _ledge_trap(self, bot: Fighter, opp: Fighter, edge_x: float, side: float) -> Pad:
        lv = self.level
        fav = self.profile.favorite_ledge_option() if lv.reads_habits else None
        gap = 12 if fav == "remontée" else 20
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

        if self.rng.random() < lv.mistake_rate:
            return self._start(self._random_action(bot, d))

        # se sortir du coin : l'adversaire nous coince contre le bord
        if self.stage.near_edge(bot.x, 14) and sign(bot.x) == -d and adx < 30:
            return self._start(A.aerial("toward", d, bot.facing, short=False, drift_dir=d))

        if adx > 50:
            target = self.stage.clamp(opp.x)
            if self.rng.random() < 0.15:
                return self._start(A.jump(sign(target - bot.x)))
            self.doing = "approche"
            return self._start(A.dash(sign(target - bot.x), 10))

        shields_a_lot = self.profile.shield_rate() > 0.5 and lv.reads_habits
        if opp.shielding and adx < 16:
            return self._start(A.grab())

        if adx > 24:
            weights = {
                "aerial": 3 * lv.aggression,
                "dash_grab": 2 * lv.aggression + (3 if shields_a_lot else 0),
                "wait": 2 * (1 - lv.aggression),
                "walk": 1.5,
                "dash_back": 1 * (1 - lv.aggression),
            }
            choice = self.rng.choices(list(weights), list(weights.values()))[0]
            if choice == "aerial":
                return self._start(A.aerial("toward", d, bot.facing, short=True, drift_dir=d))
            if choice == "dash_grab":
                run = int(max(1, min(12, (adx - 10) / RUN_SPEED)))
                return self._start(A.dash_grab(d, run))
            if choice == "walk":
                return self._start(A.walk(d, 8))
            if choice == "dash_back" and not self.stage.near_edge(bot.x - d * 20, 0):
                return self._start(A.dash(-d, 6))
            self.doing = "observe"
            return self._start(A.idle(6))

        # proche
        if dy > 15 and adx < 16:
            return self._start(A.aerial("uair", d, bot.facing, short=dy < 25, drift_dir=d * 0.3))
        pad = self._attack(bot, opp, punish=False) if opp.status in BUSY_STATES else None
        if pad is not None:
            return pad
        options = [A.jab(), A.ftilt(d), A.dtilt(d), A.grab(),
                   A.aerial("nair", d, bot.facing, short=True, drift_dir=-d * 0.5)]
        weights = [2, 2, 1.5, 3 if shields_a_lot else 1.5, 2]
        return self._start(self.rng.choices(options, weights)[0])

    def _random_action(self, bot: Fighter, d: float) -> Action:
        return self.rng.choice([
            A.fsmash(d), A.roll(self.rng.choice([-1.0, 1.0])), A.jump(d), A.spot_dodge(),
            A.neutral_b(), A.side_b(d), A.idle(15), A.aerial("nair", d, bot.facing),
        ])
