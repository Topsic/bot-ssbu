"""
Simulateur Physique & Frame-Data Déterministe 60 FPS de Super Smash Bros. Ultimate.
Produit EXACTEMENT les mêmes `GameStateSnapshot` que `RyujinxMemoryReader` (Pymem).

Rôles :
1. Pré-entraînement ultra-rapide (> 5 000 FPS headless sur CPU/GPU) de RecurrentPPO sur toutes
   les mécaniques critiques : Recovery, Ledge Sweetspot, Two-Frame, Perfect Parry, Tech/Wall-Tech,
   Out-of-Shield, Grabs, Spacing Sweetspot et Fast-Fall Aerials.
2. Mode Bac-à-Sable interactif à 60 Hz dans l'interface PyQt6 lorsque Ryujinx est fermé.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .ryujinx_reader import (
    FighterSnapshot,
    GameStateSnapshot,
    HitboxInfo,
    StageSnapshot,
)

# Codes de status_kind (alignés sur les constantes SSBU StatusModule)
STATUS_WAIT = 0
STATUS_RUN = 1
STATUS_JUMP_SQUAT = 2
STATUS_AIRBORNE = 3
STATUS_FALL_SPECIAL = 4
STATUS_CLIFF_CATCH = 5       # 2 frames vulnérables (Two-Frame window !)
STATUS_CLIFF_WAIT = 6
STATUS_GUARD = 7
STATUS_PARRY = 8             # Perfect Parry réussi !
STATUS_SPOT_DODGE = 9
STATUS_ROLL = 10
STATUS_AIR_DODGE = 11
STATUS_TECH = 12             # Tech sol ou Wall-Tech exécuté !
STATUS_SHIELD_BREAK = 13
STATUS_GRAB = 14
STATUS_GRABBED_THROW = 15
STATUS_ATTACK_JAB = 20
STATUS_ATTACK_FTILT = 21
STATUS_ATTACK_DTILT = 22     # Couvre sous le rebord (Two-Frame snipe)
STATUS_ATTACK_USMASH = 23    # Option OoS directe sans shield-drop
STATUS_ATTACK_FSMASH = 24    # Possède de la Heavy Armor (frames 10..14)
STATUS_ATTACK_NAIR = 25      # Option OoS rapide aérienne
STATUS_ATTACK_FAIR = 26      # Sweetspot disjoint à la pointe (Spacing)
STATUS_ATTACK_BAIR = 27
STATUS_ATTACK_DAIR = 28      # Meteor Smash (Spike vertical)
STATUS_ATTACK_UAIR = 29
STATUS_SPECIAL_UP_B = 30     # Recovery + Option OoS frame-perfect
STATUS_SHIELD_DROP = 31      # 11 frames de lag en relâchant le bouclier hors Parry


@dataclass(slots=True)
class ControllerCommand:
    """Commande manette normalisée à la frame t."""

    stick_x: float = 0.0     # [-1.0, +1.0]
    stick_y: float = 0.0     # [-1.0, +1.0]
    c_stick_x: float = 0.0   # [-1.0, +1.0]
    c_stick_y: float = 0.0   # [-1.0, +1.0]
    btn_a: bool = False
    btn_b: bool = False
    btn_jump: bool = False
    btn_shield: bool = False
    btn_grab: bool = False


@dataclass
class _SimFighter:
    fighter_kind: int = 0
    x: float = -35.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    facing: float = 1.0
    percent: float = 0.0
    shield_hp: float = 50.0
    stocks: int = 3
    is_grounded: bool = True
    is_on_ledge: bool = False
    is_helpless: bool = False
    jumps_used: int = 0
    max_jumps: int = 2
    up_b_available: bool = True
    airdodge_available: bool = True
    status_kind: int = STATUS_WAIT
    action_frame: int = 0
    faf: int = 0
    hitstun_frames: float = 0.0
    shieldstun_frames: float = 0.0
    invincibility_frames: int = 0
    ledge_timer: int = 0
    armor_type: int = 0
    armor_threshold: float = 0.0
    tech_input_buffer: int = 0
    tech_lockout: int = 0
    prev_shield_btn: bool = False
    parry_window_frames: int = 0
    hit_already_connected: bool = False
    fast_falling: bool = False
    active_hitboxes: List[HitboxInfo] = field(default_factory=list)


@dataclass(frozen=True)
class _MoveSpec:
    status: int
    startup: int
    active_end: int
    faf: int
    damage_sweet: float
    damage_sour: float
    angle: float
    bkb: float
    kbg: float
    offset_sweet: Tuple[float, float]
    offset_sour: Optional[Tuple[float, float]]
    radius: float
    heavy_armor_frames: Tuple[int, int] = (0, 0)
    heavy_armor_threshold: float = 0.0


MOVE_SPECS: Dict[int, _MoveSpec] = {
    STATUS_ATTACK_JAB: _MoveSpec(STATUS_ATTACK_JAB, 3, 5, 19, 7.5, 7.5, 55.0, 25.0, 45.0, (7.5, 7.0), None, 4.0),
    STATUS_ATTACK_FTILT: _MoveSpec(STATUS_ATTACK_FTILT, 7, 10, 27, 10.5, 8.5, 38.0, 30.0, 75.0, (13.0, 6.5), (7.0, 6.5), 4.2),
    STATUS_ATTACK_DTILT: _MoveSpec(STATUS_ATTACK_DTILT, 6, 9, 24, 9.0, 9.0, 75.0, 35.0, 68.0, (12.5, -1.5), None, 4.5),
    STATUS_ATTACK_USMASH: _MoveSpec(STATUS_ATTACK_USMASH, 9, 13, 39, 15.0, 12.0, 86.0, 36.0, 96.0, (2.0, 15.5), (2.0, 9.0), 6.0),
    STATUS_ATTACK_FSMASH: _MoveSpec(
        STATUS_ATTACK_FSMASH, 15, 18, 47, 18.5, 13.5, 36.0, 38.0, 102.0,
        (15.5, 7.5), (8.5, 7.5), 5.2, heavy_armor_frames=(9, 15), heavy_armor_threshold=14.0
    ),
    STATUS_ATTACK_NAIR: _MoveSpec(STATUS_ATTACK_NAIR, 4, 14, 28, 9.5, 7.0, 48.0, 25.0, 70.0, (1.5, 6.5), None, 6.8),
    STATUS_ATTACK_FAIR: _MoveSpec(STATUS_ATTACK_FAIR, 9, 12, 33, 13.5, 9.0, 42.0, 32.0, 88.0, (14.5, 7.0), (7.5, 7.0), 4.4),
    STATUS_ATTACK_BAIR: _MoveSpec(STATUS_ATTACK_BAIR, 7, 10, 31, 14.5, 10.5, 142.0, 34.0, 95.0, (-13.5, 7.0), (-7.0, 7.0), 4.5),
    STATUS_ATTACK_DAIR: _MoveSpec(STATUS_ATTACK_DAIR, 12, 15, 38, 14.0, 10.0, 270.0, 28.0, 85.0, (0.0, -4.5), (0.0, 1.5), 4.8),
    STATUS_ATTACK_UAIR: _MoveSpec(STATUS_ATTACK_UAIR, 6, 10, 27, 10.5, 10.5, 85.0, 30.0, 76.0, (0.0, 15.0), None, 5.8),
    STATUS_SPECIAL_UP_B: _MoveSpec(STATUS_SPECIAL_UP_B, 5, 14, 42, 12.0, 8.0, 75.0, 38.0, 84.0, (4.5, 10.5), None, 5.5),
}


class SSBUSimulatorBackend:
    """Moteur physique 60 Hz fidèle à SSBU (Battlefield) pour entraînement RL & test live."""

    STAGE = StageSnapshot(
        stage_id=1,  # Battlefield
        blastzone_left=-240.0,
        blastzone_right=240.0,
        blastzone_top=180.0,
        blastzone_bottom=-140.0,
        ledge_left=(-85.0, 0.0),
        ledge_right=(85.0, 0.0),
        platforms=[
            (-85.0, 85.0, 0.0, False),      # Sol principal
            (-54.0, -18.0, 27.2, True),     # Plateforme gauche
            (18.0, 54.0, 27.2, True),       # Plateforme droite
            (-18.0, 18.0, 54.4, True),      # Plateforme haute
        ],
    )

    GRAVITY = 0.092
    MAX_FALL = -1.65
    FAST_FALL = -2.65
    AIR_ACCEL = 0.11
    MAX_AIR_SPEED = 1.22
    RUN_SPEED = 1.78
    TRACTION = 0.18
    FULL_HOP_VY = 2.65
    DOUBLE_JUMP_VY = 2.58
    UP_B_VY = 3.15
    UP_B_VX = 1.15

    def __init__(
        self,
        bot_player_index: int = 0,
        opponent_style: str = "habit_roller",
        seed: Optional[int] = None,
    ) -> None:
        self.bot_idx = bot_player_index
        self.opp_idx = 1 - bot_player_index
        self.opponent_style = opponent_style
        self.rng = random.Random(seed)

        self.frame_count: int = 0
        self.fighters: List[_SimFighter] = [_SimFighter(), _SimFighter()]
        self.last_events: Dict[str, bool] = {}
        self.reset_match()

    def reset_match(self, scenario: str = "standard") -> GameStateSnapshot:
        """Réinitialise un match ou place le bot dans un scénario Curriculum (ex: offstage_deep)."""
        self.frame_count = 0
        p0 = _SimFighter(fighter_kind=0, x=-35.0, y=0.0, facing=1.0, stocks=3)
        p1 = _SimFighter(fighter_kind=21, x=35.0, y=0.0, facing=-1.0, stocks=3)
        self.fighters = [p0, p1]

        bot = self.fighters[self.bot_idx]
        opp = self.fighters[self.opp_idx]

        if scenario == "offstage_recovery":
            side = self.rng.choice([-1.0, 1.0])
            bot.x = side * self.rng.uniform(105.0, 175.0)
            bot.y = self.rng.uniform(-75.0, 35.0)
            bot.vx = side * self.rng.uniform(-0.4, 0.8)
            bot.vy = self.rng.uniform(-1.2, 0.8)
            bot.facing = -side
            bot.is_grounded = False
            bot.status_kind = STATUS_AIRBORNE
            opp.x = side * 76.0
            opp.y = 0.0
            opp.facing = side
        elif scenario == "defense_pressure":
            bot.x = 0.0
            bot.y = 0.0
            bot.percent = self.rng.uniform(40.0, 100.0)
            opp.x = 14.0
            opp.y = 0.0
            opp.facing = -1.0

        self.last_events = {
            "bot_parried": False,
            "bot_teched": False,
            "bot_missed_tech": False,
            "bot_shield_broken": False,
            "bot_grabbed_shield": False,
            "bot_two_framed_opp": False,
            "bot_oos_punish": False,
        }
        return self.get_snapshot()

    def step_frame(
        self,
        bot_cmd: ControllerCommand,
        opp_cmd: Optional[ControllerCommand] = None,
    ) -> GameStateSnapshot:
        """Avance le moteur physique d'exactement 1 frame (1/60 s)."""
        self.frame_count += 1
        self.last_events = {k: False for k in self.last_events}

        if opp_cmd is None:
            opp_cmd = self._compute_scripted_opponent_cmd()

        cmds = [ControllerCommand(), ControllerCommand()]
        cmds[self.bot_idx] = bot_cmd
        cmds[self.opp_idx] = opp_cmd

        # 1. Mise à jour des états, actions & physique de chaque combattant
        for idx in (0, 1):
            self._update_fighter(idx, cmds[idx], self.fighters[1 - idx])

        # 2. Résolution des Grabs (prioritaires sur les boucliers !)
        self._resolve_grabs()

        # 3. Résolution des collisions Hitboxes vs Hurtboxes / Shields / Parries / Armor
        self._resolve_combat_hits()

        # 4. Vérification des Blast Zones (KO & Respawn)
        self._check_blastzones()

        return self.get_snapshot()

    # ------------------------------------------------------------------------
    # PHYSIQUE & MACHINE À ÉTATS PAR COMBATTANT
    # ------------------------------------------------------------------------

    def _update_fighter(
        self, idx: int, cmd: ControllerCommand, other: _SimFighter
    ) -> None:
        f = self.fighters[idx]
        is_bot = idx == self.bot_idx

        # Décrément des timers globaux
        if f.invincibility_frames > 0:
            f.invincibility_frames -= 1
        if f.parry_window_frames > 0:
            f.parry_window_frames -= 1
        if f.tech_input_buffer > 0:
            f.tech_input_buffer -= 1
        if f.tech_lockout > 0:
            f.tech_lockout -= 1

        # Enregistrement du buffer de Tech (20 frames de fenêtre, 40 frames de lockout anti-spam)
        if cmd.btn_shield and not f.prev_shield_btn:
            if f.tech_lockout == 0:
                f.tech_input_buffer = 20
            f.tech_lockout = 40

        # Régénération passive du bouclier hors garde
        if f.status_kind != STATUS_GUARD:
            f.shield_hp = min(50.0, f.shield_hp + 0.08)

        f.active_hitboxes.clear()
        f.armor_type = 0
        f.armor_threshold = 0.0

        # --- CAS 1 : EN HITSTUN (DI + Opportunité de Tech Sol/Mur) ---
        if f.hitstun_frames > 0:
            f.hitstun_frames = max(0.0, f.hitstun_frames - 1.0)
            # Directional Influence (DI) léger
            f.vx += cmd.stick_x * 0.025
            f.vy = max(self.MAX_FALL * 1.4, f.vy - self.GRAVITY)
            next_x = f.x + f.vx
            next_y = f.y + f.vy

            # Collision murale sous le stage (Wall-Tech check à x = ±85, y < 0)
            hit_under_wall = (
                f.y < -1.0
                and f.y > -60.0
                and ((f.x < -85.0 <= next_x) or (f.x > 85.0 >= next_x))
            )
            # Collision sol pendant une éjection descendante (Ground Tech check)
            hit_ground_tumble = (
                f.vy < -0.6 and next_y <= 0.0 and -85.0 <= next_x <= 85.0
            )

            if hit_under_wall or hit_ground_tumble:
                if f.tech_input_buffer > 0:
                    # TECH / WALL-TECH FRAME-PERFECT !
                    f.hitstun_frames = 0.0
                    f.status_kind = STATUS_TECH
                    f.action_frame = 0
                    f.faf = 20
                    f.invincibility_frames = 18
                    f.vx = 0.0
                    f.vy = 0.65 if hit_under_wall else 0.0
                    if hit_ground_tumble:
                        f.y = 0.0
                        f.is_grounded = True
                        f.jumps_used = 0
                        f.up_b_available = True
                        f.airdodge_available = True
                    if is_bot:
                        self.last_events["bot_teched"] = True
                else:
                    # Tech raté -> rebond punitif (Stage Spike sous le stage ou knockdown au sol)
                    if hit_under_wall:
                        f.vx = -f.vx * 0.85
                        f.vy = min(f.vy, -1.1)
                    else:
                        f.y = 0.0
                        f.vy = abs(f.vy) * 0.35
                        f.vx *= 0.6
                    if is_bot:
                        self.last_events["bot_missed_tech"] = True
            else:
                f.x = next_x
                f.y = next_y
                f.is_grounded = False

            f.prev_shield_btn = cmd.btn_shield
            return

        # --- CAS 2 : SHIELDSTUN ---
        if f.shieldstun_frames > 0:
            f.shieldstun_frames = max(0.0, f.shieldstun_frames - 1.0)
            f.status_kind = STATUS_GUARD
            f.prev_shield_btn = cmd.btn_shield
            return

        # --- CAS 3 : ACCROCHÉ AU REBORD (CLIFF_CATCH 2-FRAME -> CLIFF_WAIT) ---
        if f.is_on_ledge:
            f.ledge_timer += 1
            if f.ledge_timer <= 2:
                # Les 2 fameuses frames vulnérables du Two-Frame avant l'intangibilité !
                f.status_kind = STATUS_CLIFF_CATCH
                f.invincibility_frames = 0
            else:
                f.status_kind = STATUS_CLIFF_WAIT
                if f.ledge_timer == 3:
                    f.invincibility_frames = 38

            # Options de remontée du rebord (Ledge Options) après les 8 premières frames
            if f.ledge_timer > 8:
                inward = 1.0 if f.x < 0 else -1.0
                if cmd.btn_jump or cmd.stick_y > 0.55:
                    # Ledge Jump
                    f.is_on_ledge = False
                    f.vy = self.FULL_HOP_VY
                    f.vx = inward * 0.9
                    f.status_kind = STATUS_AIRBORNE
                elif cmd.btn_shield:
                    # Ledge Roll (souvent une habitude punissable !)
                    f.is_on_ledge = False
                    f.is_grounded = True
                    f.y = 0.0
                    f.x += inward * 20.0
                    f.facing = inward
                    f.status_kind = STATUS_ROLL
                    f.action_frame = 0
                    f.faf = 28
                    f.invincibility_frames = 12
                elif cmd.btn_a:
                    # Ledge Getup Attack
                    f.is_on_ledge = False
                    f.is_grounded = True
                    f.y = 0.0
                    f.x += inward * 8.0
                    f.facing = inward
                    self._start_move(f, STATUS_ATTACK_JAB)
                elif cmd.stick_x * inward > 0.45 or f.ledge_timer > 90:
                    # Neutral Getup
                    f.is_on_ledge = False
                    f.is_grounded = True
                    f.y = 0.0
                    f.x += inward * 6.0
                    f.facing = inward
                    f.status_kind = STATUS_TECH
                    f.action_frame = 0
                    f.faf = 16
                    f.invincibility_frames = 12

            f.prev_shield_btn = cmd.btn_shield
            return

        # --- CAS 4 : ACTION VERROUILLÉE EN COURS (ATTAQUE, ESQUIVE, SHIELD DROP, PARRY...) ---
        if f.faf > 0 and f.action_frame < f.faf:
            f.action_frame += 1

            # Physique pendant une attaque aérienne ou Up-B
            if not f.is_grounded:
                if f.status_kind == STATUS_SPECIAL_UP_B and f.action_frame <= 14:
                    f.vx += cmd.stick_x * 0.06
                    f.vy = max(0.4, f.vy - 0.14)
                else:
                    if cmd.stick_y < -0.65 and f.vy <= 0.0:
                        f.fast_falling = True
                    target_fall = self.FAST_FALL if f.fast_falling else self.MAX_FALL
                    f.vy = max(target_fall, f.vy - self.GRAVITY)
                    f.vx = max(-self.MAX_AIR_SPEED, min(self.MAX_AIR_SPEED, f.vx + cmd.stick_x * self.AIR_ACCEL * 0.7))

                self._integrate_air_motion_and_landing(f, cmd)

            # Génération des hitboxes actives & Heavy Armor si c'est une attaque
            if f.status_kind in MOVE_SPECS:
                self._populate_move_hitboxes_and_armor(f, MOVE_SPECS[f.status_kind])

            # Fin de l'Up-B aérien -> bascule en FALL_SPECIAL (helpless)
            if f.action_frame >= f.faf:
                if f.status_kind == STATUS_SPECIAL_UP_B and not f.is_grounded:
                    f.status_kind = STATUS_FALL_SPECIAL
                    f.is_helpless = True
                else:
                    f.status_kind = STATUS_WAIT if f.is_grounded else STATUS_AIRBORNE
                f.action_frame = 0
                f.faf = 0

            f.prev_shield_btn = cmd.btn_shield
            return

        # --- CAS 5 : EN BOUCLIER ACTIF (OPTIONS OUT-OF-SHIELD OU PERFECT PARRY AU RELÂCHEMENT) ---
        if f.status_kind == STATUS_GUARD and f.is_grounded:
            f.vx *= 0.7
            f.shield_hp -= 0.14
            if f.shield_hp <= 0.0:
                f.shield_hp = 35.0
                f.status_kind = STATUS_SHIELD_BREAK
                f.action_frame = 0
                f.faf = 150
                if is_bot:
                    self.last_events["bot_shield_broken"] = True
                f.prev_shield_btn = cmd.btn_shield
                return

            # Options Out-of-Shield (OoS) SANS subir les 11 frames de Shield Drop !
            opp_unsafe = other.faf > 0 and (other.faf - other.action_frame) >= 7 and abs(other.x - f.x) < 22.0
            if cmd.btn_b and cmd.stick_y > 0.55:
                self._start_move(f, STATUS_SPECIAL_UP_B)
                f.is_grounded = False
                f.vy = self.UP_B_VY * 0.85
                f.vx = f.facing * 0.5
                if is_bot and opp_unsafe:
                    self.last_events["bot_oos_punish"] = True
            elif (cmd.c_stick_y > 0.6) or (cmd.btn_a and cmd.stick_y > 0.65):
                self._start_move(f, STATUS_ATTACK_USMASH)
                if is_bot and opp_unsafe:
                    self.last_events["bot_oos_punish"] = True
            elif cmd.btn_grab or cmd.btn_a:
                f.status_kind = STATUS_GRAB
                f.action_frame = 0
                f.faf = 26
                if is_bot and opp_unsafe:
                    self.last_events["bot_oos_punish"] = True
            elif cmd.btn_jump:
                f.is_grounded = False
                f.vy = self.FULL_HOP_VY * 0.78
                self._start_move(f, STATUS_ATTACK_NAIR)
                if is_bot and opp_unsafe:
                    self.last_events["bot_oos_punish"] = True
            elif cmd.stick_y < -0.65:
                # Spot-Dodge
                f.status_kind = STATUS_SPOT_DODGE
                f.action_frame = 0
                f.faf = 25
                f.invincibility_frames = 14
            elif abs(cmd.stick_x) > 0.65:
                # Roll
                roll_dir = 1.0 if cmd.stick_x > 0 else -1.0
                f.status_kind = STATUS_ROLL
                f.action_frame = 0
                f.faf = 29
                f.invincibility_frames = 12
                f.x = max(-83.0, min(83.0, f.x + roll_dir * 20.0))
                f.facing = -roll_dir
            elif not cmd.btn_shield:
                # Relâchement du bouclier -> Ouvre la fenêtre de 5 frames de PERFECT PARRY !
                f.status_kind = STATUS_SHIELD_DROP
                f.action_frame = 0
                f.faf = 11
                f.parry_window_frames = 5

            f.prev_shield_btn = cmd.btn_shield
            return

        # --- CAS 6 : ÉTAT LIBRE (NEUTRAL AU SOL OU EN L'AIR) ---
        if f.is_grounded:
            f.is_helpless = False
            f.jumps_used = 0
            f.up_b_available = True
            f.airdodge_available = True
            f.fast_falling = False

            if cmd.btn_shield:
                f.status_kind = STATUS_GUARD
                f.vx = 0.0
            elif cmd.btn_grab:
                f.status_kind = STATUS_GRAB
                f.action_frame = 0
                f.faf = 24
            elif cmd.btn_b and cmd.stick_y > 0.55:
                f.is_grounded = False
                f.up_b_available = False
                f.vy = self.UP_B_VY
                f.vx = cmd.stick_x * self.UP_B_VX
                self._start_move(f, STATUS_SPECIAL_UP_B)
            elif cmd.btn_jump:
                f.is_grounded = False
                f.jumps_used = 1
                # Short-Hop si stick_y <= 0.2, sinon Full-Hop
                f.vy = self.FULL_HOP_VY * (0.76 if cmd.stick_y <= 0.2 else 1.0)
                f.status_kind = STATUS_AIRBORNE
                if cmd.btn_a or abs(cmd.c_stick_x) > 0.5 or abs(cmd.c_stick_y) > 0.5:
                    self._trigger_aerial_from_cmd(f, cmd)
            elif abs(cmd.c_stick_x) > 0.6 or abs(cmd.c_stick_y) > 0.6:
                if cmd.c_stick_y > 0.6:
                    self._start_move(f, STATUS_ATTACK_USMASH)
                elif cmd.c_stick_y < -0.6:
                    self._start_move(f, STATUS_ATTACK_DTILT)
                else:
                    f.facing = 1.0 if cmd.c_stick_x > 0 else -1.0
                    self._start_move(f, STATUS_ATTACK_FSMASH)
            elif cmd.btn_a:
                if cmd.stick_y < -0.45:
                    self._start_move(f, STATUS_ATTACK_DTILT)
                elif cmd.stick_y > 0.55:
                    self._start_move(f, STATUS_ATTACK_USMASH)
                elif abs(cmd.stick_x) > 0.45:
                    f.facing = 1.0 if cmd.stick_x > 0 else -1.0
                    self._start_move(f, STATUS_ATTACK_FTILT)
                else:
                    self._start_move(f, STATUS_ATTACK_JAB)
            else:
                # Déplacement au sol / Dash
                if abs(cmd.stick_x) > 0.2:
                    f.facing = 1.0 if cmd.stick_x > 0 else -1.0
                    f.vx = cmd.stick_x * self.RUN_SPEED
                    f.status_kind = STATUS_RUN
                else:
                    if abs(f.vx) <= self.TRACTION:
                        f.vx = 0.0
                    else:
                        f.vx -= math.copysign(self.TRACTION, f.vx)
                    f.status_kind = STATUS_WAIT

                f.x += f.vx
                # Chute hors du bord du terrain si on dépasse les ledges (±85)
                if abs(f.x) > 85.0 and f.y == 0.0:
                    f.is_grounded = False
                    f.status_kind = STATUS_AIRBORNE
                # Descente d'une plateforme traversable
                elif f.y > 0.0 and cmd.stick_y < -0.68:
                    f.is_grounded = False
                    f.y -= 1.5
                    f.status_kind = STATUS_AIRBORNE
        else:
            # --- ÉTAT AÉRIEN LIBRE (RECOVERY, AIR FIGHT, FAST-FALL, AIR-DODGE) ---
            if not f.is_helpless:
                if cmd.btn_b and cmd.stick_y > 0.45 and f.up_b_available:
                    if abs(cmd.stick_x) > 0.2:
                        f.facing = 1.0 if cmd.stick_x > 0 else -1.0
                    f.up_b_available = False
                    f.fast_falling = False
                    f.vy = self.UP_B_VY
                    f.vx = cmd.stick_x * self.UP_B_VX
                    self._start_move(f, STATUS_SPECIAL_UP_B)
                elif cmd.btn_jump and f.jumps_used < f.max_jumps:
                    f.jumps_used += 1
                    f.fast_falling = False
                    f.vy = self.DOUBLE_JUMP_VY
                    f.vx = cmd.stick_x * self.MAX_AIR_SPEED * 0.9
                elif cmd.btn_shield and f.airdodge_available:
                    f.airdodge_available = False
                    f.status_kind = STATUS_AIR_DODGE
                    f.action_frame = 0
                    directional = abs(cmd.stick_x) > 0.35 or abs(cmd.stick_y) > 0.35
                    f.faf = 58 if directional else 42
                    f.invincibility_frames = 18 if directional else 24
                    if directional:
                        norm = math.hypot(cmd.stick_x, cmd.stick_y) + 1e-6
                        f.vx = (cmd.stick_x / norm) * 1.95
                        f.vy = (cmd.stick_y / norm) * 1.95
                elif cmd.btn_a or abs(cmd.c_stick_x) > 0.5 or abs(cmd.c_stick_y) > 0.5:
                    self._trigger_aerial_from_cmd(f, cmd)

            if cmd.stick_y < -0.65 and f.vy <= 0.0:
                f.fast_falling = True

            target_fall = self.FAST_FALL if f.fast_falling else self.MAX_FALL
            f.vy = max(target_fall, f.vy - self.GRAVITY)
            f.vx = max(
                -self.MAX_AIR_SPEED,
                min(self.MAX_AIR_SPEED, f.vx + cmd.stick_x * self.AIR_ACCEL),
            )
            self._integrate_air_motion_and_landing(f, cmd)

        f.prev_shield_btn = cmd.btn_shield

    def _integrate_air_motion_and_landing(
        self, f: _SimFighter, cmd: ControllerCommand
    ) -> None:
        prev_y = f.y
        f.x += f.vx
        f.y += f.vy

        # 1. Vérification d'accroche au rebord (Ledge Snap Box)
        if f.vy <= 0.5:
            for lx, ly in (self.STAGE.ledge_left, self.STAGE.ledge_right):
                outside_or_near = (lx < 0 and f.x <= lx + 4.5) or (lx > 0 and f.x >= lx - 4.5)
                if outside_or_near and abs(f.x - lx) <= 10.5 and (ly - 13.0) <= f.y <= (ly + 6.5):
                    f.x = lx
                    f.y = ly - 2.0
                    f.vx = 0.0
                    f.vy = 0.0
                    f.facing = 1.0 if lx < 0 else -1.0
                    f.is_on_ledge = True
                    f.is_grounded = False
                    f.is_helpless = False
                    f.jumps_used = 1  # Le ledge redonne le double saut aérien
                    f.up_b_available = True
                    f.airdodge_available = True
                    f.ledge_timer = 0
                    f.status_kind = STATUS_CLIFF_CATCH
                    f.action_frame = 0
                    f.faf = 0
                    return

        # 2. Atterrissage sur le sol principal ou les plateformes
        if f.vy <= 0.0:
            for x_min, x_max, plat_y, is_pass in self.STAGE.platforms:
                if is_pass and cmd.stick_y < -0.68:
                    continue
                if x_min <= f.x <= x_max and prev_y >= plat_y >= f.y:
                    f.y = plat_y
                    f.vy = 0.0
                    f.is_grounded = True
                    f.is_helpless = False
                    f.fast_falling = False
                    f.jumps_used = 0
                    f.up_b_available = True
                    f.airdodge_available = True
                    # Landing lag léger si une attaque aérienne était en cours
                    if f.status_kind in MOVE_SPECS and f.status_kind != STATUS_SPECIAL_UP_B:
                        f.action_frame = 0
                        f.faf = 7
                        f.status_kind = STATUS_SHIELD_DROP
                    else:
                        f.action_frame = 0
                        f.faf = 0
                        f.status_kind = STATUS_WAIT
                    return

    def _start_move(self, f: _SimFighter, move_status: int) -> None:
        spec = MOVE_SPECS[move_status]
        f.status_kind = move_status
        f.action_frame = 0
        f.faf = spec.faf
        f.hit_already_connected = False

    def _trigger_aerial_from_cmd(self, f: _SimFighter, cmd: ControllerCommand) -> None:
        sx = cmd.c_stick_x if abs(cmd.c_stick_x) > 0.5 else cmd.stick_x
        sy = cmd.c_stick_y if abs(cmd.c_stick_y) > 0.5 else cmd.stick_y

        if sy > 0.55:
            self._start_move(f, STATUS_ATTACK_UAIR)
        elif sy < -0.55:
            self._start_move(f, STATUS_ATTACK_DAIR)
        elif abs(sx) > 0.35:
            if sx * f.facing >= 0:
                self._start_move(f, STATUS_ATTACK_FAIR)
            else:
                self._start_move(f, STATUS_ATTACK_BAIR)
        else:
            self._start_move(f, STATUS_ATTACK_NAIR)

    def _populate_move_hitboxes_and_armor(
        self, f: _SimFighter, spec: _MoveSpec
    ) -> None:
        af = f.action_frame
        if spec.heavy_armor_frames[0] <= af <= spec.heavy_armor_frames[1] and spec.heavy_armor_threshold > 0:
            f.armor_type = 2  # Heavy Armor basée sur les dégâts
            f.armor_threshold = spec.heavy_armor_threshold

        if spec.startup <= af <= spec.active_end and not f.hit_already_connected:
            hx = f.x + spec.offset_sweet[0] * f.facing
            hy = f.y + spec.offset_sweet[1]
            f.active_hitboxes.append(
                HitboxInfo(
                    id=0,  # ID 0 = Sweetspot optimal !
                    damage=spec.damage_sweet,
                    angle=spec.angle,
                    kbg=spec.kbg,
                    bkb=spec.bkb,
                    radius=spec.radius,
                    p1=(hx, hy),
                    p2=(hx, hy),
                )
            )
            if spec.offset_sour is not None:
                sx = f.x + spec.offset_sour[0] * f.facing
                sy = f.y + spec.offset_sour[1]
                f.active_hitboxes.append(
                    HitboxInfo(
                        id=1,  # ID 1 = Sourspot (mauvais spacing)
                        damage=spec.damage_sour,
                        angle=spec.angle,
                        kbg=spec.kbg * 0.82,
                        bkb=spec.bkb * 0.85,
                        radius=spec.radius * 0.95,
                        p1=(sx, sy),
                        p2=(sx, sy),
                    )
                )

    # ------------------------------------------------------------------------
    # RÉSOLUTION DES GRABS, HITBOXES, PARRIES, ARMURE & KO
    # ------------------------------------------------------------------------

    def _resolve_grabs(self) -> None:
        for atk_idx in (0, 1):
            def_idx = 1 - atk_idx
            atk = self.fighters[atk_idx]
            dfd = self.fighters[def_idx]

            if atk.status_kind == STATUS_GRAB and 6 <= atk.action_frame <= 8:
                if dfd.invincibility_frames > 0 or not dfd.is_grounded and abs(dfd.y - atk.y) > 9.0:
                    continue
                reach_x = atk.x + atk.facing * 9.5
                if abs(dfd.x - reach_x) <= 7.5 and abs(dfd.y - atk.y) <= 9.0:
                    was_shielding = dfd.status_kind == STATUS_GUARD
                    if atk_idx == self.bot_idx and was_shielding:
                        self.last_events["bot_grabbed_shield"] = True

                    # Projection intelligente automatique : Down-Throw combo à bas %, Back-Throw KO à haut %
                    atk.action_frame = atk.faf
                    dfd.is_on_ledge = False
                    dfd.is_grounded = False
                    if dfd.percent < 75.0:
                        dfd.percent += 7.0
                        dfd.vx = atk.facing * 0.65
                        dfd.vy = 1.95
                        dfd.hitstun_frames = 22.0
                    else:
                        dfd.percent += 11.0
                        kb = 1.5 + (dfd.percent / 55.0)
                        dfd.vx = -atk.facing * kb * 1.15
                        dfd.vy = kb * 0.85
                        dfd.hitstun_frames = 34.0

    def _resolve_combat_hits(self) -> None:
        for atk_idx in (0, 1):
            def_idx = 1 - atk_idx
            atk = self.fighters[atk_idx]
            dfd = self.fighters[def_idx]

            if not atk.active_hitboxes or atk.hit_already_connected:
                continue

            hurt_xmin, hurt_ymin, hurt_xmax, hurt_ymax = (
                dfd.x - 5.5,
                dfd.y,
                dfd.x + 5.5,
                dfd.y + 13.5,
            )

            for hb in atk.active_hitboxes:
                cx, cy = hb.p1
                closest_x = max(hurt_xmin, min(cx, hurt_xmax))
                closest_y = max(hurt_ymin, min(cy, hurt_ymax))
                dist_sq = (cx - closest_x) ** 2 + (cy - closest_y) ** 2

                if dist_sq <= hb.radius**2:
                    atk.hit_already_connected = True

                    # 1. Défenseur invincible / intangible (Dodge, Ledge Wait, Tech)
                    if dfd.invincibility_frames > 0:
                        break

                    # 2. PERFECT PARRY (relâchement bouclier dans les 5 dernières frames !)
                    if dfd.parry_window_frames > 0:
                        dfd.status_kind = STATUS_PARRY
                        dfd.action_frame = 0
                        dfd.faf = 3
                        dfd.invincibility_frames = 14
                        # L'attaquant subit un lag de parade (+11 frames d'avantage au défenseur !)
                        atk.faf += 8
                        if def_idx == self.bot_idx:
                            self.last_events["bot_parried"] = True
                        break

                    # 3. Coup absorbé par le Bouclier
                    if dfd.status_kind == STATUS_GUARD:
                        dfd.shield_hp -= hb.damage * 0.85
                        dfd.shieldstun_frames = max(3.0, hb.damage * 0.58 + 2.0)
                        dfd.vx = math.copysign(0.45, dfd.x - atk.x)
                        if dfd.shield_hp <= 0.0:
                            dfd.shield_hp = 35.0
                            dfd.shieldstun_frames = 0.0
                            dfd.status_kind = STATUS_SHIELD_BREAK
                            dfd.action_frame = 0
                            dfd.faf = 150
                            if def_idx == self.bot_idx:
                                self.last_events["bot_shield_broken"] = True
                        break

                    # 4. Vérification du Two-Frame Snipe au rebord !
                    if (
                        atk_idx == self.bot_idx
                        and dfd.is_on_ledge
                        and dfd.status_kind == STATUS_CLIFF_CATCH
                    ):
                        self.last_events["bot_two_framed_opp"] = True

                    # 5. Super Armor / Heavy Armor
                    dfd.percent += hb.damage
                    if dfd.armor_type == 1 or (
                        dfd.armor_type == 2 and hb.damage < dfd.armor_threshold
                    ):
                        # Le défenseur encaisse les dégâts mais ne subit aucun knockback !
                        break

                    # 6. Application du Knockback & Hitstun (formule SSBU calibrée)
                    dfd.is_on_ledge = False
                    dfd.is_grounded = False
                    dfd.faf = 0
                    dfd.action_frame = 0

                    scaled_kb = (
                        ((dfd.percent / 10.0 + (dfd.percent * hb.damage) / 20.0) * 1.4 + 18.0)
                        * (hb.kbg / 100.0)
                        + hb.bkb
                    ) * 0.032

                    rad = math.radians(hb.angle)
                    dir_x = atk.facing if hb.angle <= 90.0 or hb.angle >= 270.0 else -atk.facing
                    cos_a = abs(math.cos(rad))
                    sin_a = math.sin(rad)

                    dfd.vx = dir_x * cos_a * scaled_kb
                    dfd.vy = sin_a * scaled_kb
                    dfd.hitstun_frames = max(6.0, scaled_kb * 11.5)
                    break

    def _check_blastzones(self) -> None:
        st = self.STAGE
        for idx, f in enumerate(self.fighters):
            out_bottom = f.y < st.blastzone_bottom
            out_side = f.x < st.blastzone_left or f.x > st.blastzone_right
            out_top = f.y > st.blastzone_top and f.hitstun_frames > 0

            if out_bottom or out_side or out_top:
                f.stocks = max(0, f.stocks - 1)
                if f.stocks > 0:
                    # Respawn au centre avec invincibilité Halo
                    f.x = 0.0
                    f.y = 45.0
                    f.vx = 0.0
                    f.vy = 0.0
                    f.percent = 0.0
                    f.shield_hp = 50.0
                    f.is_grounded = False
                    f.is_on_ledge = False
                    f.is_helpless = False
                    f.jumps_used = 0
                    f.up_b_available = True
                    f.airdodge_available = True
                    f.hitstun_frames = 0.0
                    f.shieldstun_frames = 0.0
                    f.faf = 0
                    f.action_frame = 0
                    f.status_kind = STATUS_AIRBORNE
                    f.invincibility_frames = 90

    # ------------------------------------------------------------------------
    # SPARRING PARTNER CONFIGURABLE (AVEC HABITUDES EXPLOITABLES EN MODE 3)
    # ------------------------------------------------------------------------

    def _compute_scripted_opponent_cmd(self) -> ControllerCommand:
        """
        Génère le comportement d'entraînement selon 5 archétypes compétitifs distincts :
        - 'aggressive'    : Rushdown aérien short-hop fast-fall, pression constante sur bouclier (entraîne Parry & OoS).
        - 'shield_camper' : Campe en bouclier et punit les approches naïves (force le bot à utiliser Grab & Spacing !).
        - 'edgeguarder'   : Chasse le bot off-stage avec Dair/Fair et tente des Two-Frames au rebord (entraîne Recovery).
        - 'habit_roller'  : Roule vers le centre sous pression et au rebord (entraîne la lecture d'habitudes).
        - 'balanced'      : Mixe micro-spacing, anti-airs, grabs et tech-chase.
        """
        opp = self.fighters[self.opp_idx]
        bot = self.fighters[self.bot_idx]
        cmd = ControllerCommand()

        dx = bot.x - opp.x
        dy = bot.y - opp.y
        abs_dx = abs(dx)
        dir_to_bot = 1.0 if dx >= 0 else -1.0
        style = self.opponent_style

        # 1. Recovery intelligente de l'adversaire s'il est off-stage
        if not opp.is_grounded and (abs(opp.x) > 85.0 or opp.y < -5.0):
            # L'archétype 'edgeguarder' ose poursuivre le bot off-stage s'il a encore ses ressources !
            if (
                style == "edgeguarder"
                and (abs(bot.x) > 86.0 or bot.y < -2.0)
                and opp.y > -28.0
                and opp.jumps_used < opp.max_jumps
                and abs_dx < 26.0
            ):
                cmd.stick_x = dir_to_bot * 0.8
                if abs_dx < 15.0 and abs(dy) < 16.0:
                    cmd.c_stick_y = -1.0  # Tente un Meteor Spike (Dair) !
                    return cmd

            target_lx = -85.0 if opp.x < 0 else 85.0
            cmd.stick_x = 1.0 if target_lx > opp.x else -1.0
            if opp.y < -16.0 and opp.jumps_used < opp.max_jumps and self.frame_count % 7 == 0:
                cmd.btn_jump = True
            elif opp.y < -26.0 and opp.up_b_available:
                cmd.stick_y = 1.0
                cmd.btn_b = True
            return cmd

        # 2. Comportement au rebord (Ledge Options)
        if opp.is_on_ledge and opp.ledge_timer > 10:
            r = self.rng.random()
            if style == "habit_roller" and r < 0.82:
                cmd.btn_shield = True  # Ledge Roll prévisible
            elif style == "aggressive" and r < 0.65:
                cmd.btn_a = True       # Getup Attack
            elif r < 0.50:
                cmd.btn_jump = True    # Ledge Jump
            else:
                cmd.stick_x = 1.0 if opp.x < 0 else -1.0  # Neutral Getup
            return cmd

        # 3. Défense en Hitstun (Tech sol/mur 65% du temps en balanced/aggressive)
        if opp.hitstun_frames > 0:
            cmd.stick_x = -dir_to_bot * 0.6  # DI survival
            tech_rate = 0.25 if style in ("balanced", "aggressive", "edgeguarder") else 0.12
            if (opp.y < 8.0 or abs(abs(opp.x) - 85.0) < 6.0) and self.rng.random() < tech_rate:
                cmd.btn_shield = True
            return cmd

        # 4. Edgeguarding & Ledge-Trap quand le BOT est off-stage ou au rebord
        if (abs(bot.x) > 83.0 or bot.is_on_ledge) and opp.is_grounded:
            ledge_x = -85.0 if bot.x < 0 else 85.0
            dist_to_ledge = ledge_x - opp.x
            if abs(dist_to_ledge) > 13.0:
                cmd.stick_x = math.copysign(0.95, dist_to_ledge)
                return cmd
            if style in ("edgeguarder", "balanced") and (bot.is_on_ledge or bot.y < 2.0):
                # Tente un Down-Tilt Two-Frame au bord !
                cmd.stick_x = dir_to_bot * 0.35
                cmd.stick_y = -0.85
                cmd.btn_a = True
                return cmd

        # 5. Archétype 'shield_camper' : abuse du bouclier et punit en Shield-Grab !
        if style == "shield_camper" and opp.is_grounded:
            if abs_dx < 26.0:
                if opp.status_kind == STATUS_GUARD and abs_dx < 12.5 and bot.faf > bot.action_frame:
                    cmd.btn_shield = True
                    cmd.btn_grab = True
                    cmd.btn_a = True  # Shield-Grab OoS !
                    return cmd
                if self.rng.random() < 0.78:
                    cmd.btn_shield = True
                    return cmd

        # 6. Archétype 'habit_roller' : roule vers le centre sous pression
        if style == "habit_roller" and abs_dx < 18.0 and opp.is_grounded:
            if (abs(opp.x) > 40.0 or self.rng.random() < 0.35) and self.rng.random() < 0.35:
                cmd.btn_shield = True
                cmd.stick_x = -1.0 if opp.x > 0 else 1.0
                return cmd

        # 7. Archétype 'aggressive' : Rushdown Short-Hop Aerials + Fast-Fall + Smashes sur bouclier
        if style == "aggressive":
            if abs_dx > 15.0:
                cmd.stick_x = dir_to_bot * 1.0
                if abs_dx < 28.0 and opp.is_grounded and self.rng.random() < 0.16:
                    cmd.btn_jump = True
                    cmd.btn_a = True  # Short-Hop Rising Aerial !
                return cmd
            if not opp.is_grounded and opp.vy <= 0.0:
                cmd.stick_y = -1.0  # Fast-fall agressif !
            r = self.rng.random()
            if r < 0.22:
                cmd.c_stick_x = dir_to_bot  # Smash lourd (punit les whiffs, mais punissable en OoS par le bot !)
            elif r < 0.48:
                cmd.stick_x = dir_to_bot * 0.5
                cmd.btn_a = True
            elif r < 0.58 and opp.is_grounded:
                cmd.btn_grab = True
            return cmd

        # 8. Archétype 'balanced' (et défaut) : Neutral propre, anti-airs, spacing & grabs
        if abs_dx > 18.0:
            cmd.stick_x = dir_to_bot * 0.85
            if dy > 16.0 and opp.is_grounded and self.rng.random() < 0.12:
                cmd.btn_jump = True
        else:
            if dy > 12.0 and self.rng.random() < 0.30:
                cmd.c_stick_y = 1.0  # Anti-Air Up-Smash / Up-Air !
                return cmd
            if bot.status_kind == STATUS_GUARD and opp.is_grounded and abs_dx < 13.5 and self.rng.random() < 0.35:
                cmd.btn_grab = True  # Punit le bouclier du bot avec un Grab !
                return cmd

            r = self.rng.random()
            if r < 0.12 and bot.active_hitboxes:
                cmd.btn_shield = True
            elif r < 0.26:
                cmd.stick_x = dir_to_bot * 0.52  # F-Tilt de spacing
                cmd.btn_a = True
            elif r < 0.36:
                cmd.c_stick_x = dir_to_bot
            elif r < 0.44 and opp.is_grounded:
                cmd.btn_jump = True
                cmd.btn_a = True

        return cmd

    # ------------------------------------------------------------------------
    # CONVERSION EN SNAPSHOT IDENTIQUE À RYUJINX MEMORY READER
    # ------------------------------------------------------------------------

    def get_snapshot(self) -> GameStateSnapshot:
        is_active = self.fighters[0].stocks > 0 and self.fighters[1].stocks > 0
        return GameStateSnapshot(
            frame_count=self.frame_count,
            timestamp_ns=time.perf_counter_ns(),
            is_in_match=is_active,
            stage=self.STAGE,
            bot=self._to_snapshot(self.fighters[self.bot_idx]),
            opponent=self._to_snapshot(self.fighters[self.opp_idx]),
        )

    def _to_snapshot(self, f: _SimFighter) -> FighterSnapshot:
        near_wall = f.y < -1.0 and abs(abs(f.x) - 85.0) < 5.0
        near_floor = not f.is_grounded and f.vy < -0.5 and 0.0 <= f.y <= 5.5 and abs(f.x) <= 85.0
        can_tech = f.hitstun_frames > 0 and (near_wall or near_floor)

        return FighterSnapshot(
            fighter_kind=f.fighter_kind,
            x=f.x,
            y=f.y,
            vx=f.vx,
            vy=f.vy,
            facing=f.facing,
            percent=f.percent,
            shield_hp=f.shield_hp,
            stocks=f.stocks,
            is_grounded=f.is_grounded,
            is_on_ledge=f.is_on_ledge,
            is_in_hitstun=f.hitstun_frames > 0,
            is_helpless=f.is_helpless,
            is_shielding=f.status_kind == STATUS_GUARD,
            jumps_left=max(0, f.max_jumps - f.jumps_used),
            up_b_available=f.up_b_available and not f.is_helpless,
            airdodge_available=f.airdodge_available and not f.is_helpless,
            can_tech_now=can_tech,
            armor_type=f.armor_type,
            armor_threshold=f.armor_threshold,
            status_kind=f.status_kind,
            action_frame=float(f.action_frame),
            faf=float(f.faf),
            hitstun_frames_left=f.hitstun_frames,
            shieldstun_frames_left=f.shieldstun_frames,
            invincibility_frames=f.invincibility_frames,
            is_in_two_frame_window=(f.is_on_ledge and f.status_kind == STATUS_CLIFF_CATCH),
            hurtbox=(f.x - 5.5, f.y, f.x + 5.5, f.y + 13.5),
            active_hitboxes=list(f.active_hitboxes),
        )
