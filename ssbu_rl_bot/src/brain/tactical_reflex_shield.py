"""
Couche Réflexe Tactique Frame-Perfect (1-Frame Precision Override).
Garantit l'exécution parfaite des techniques exigeant une précision à la frame près :
- Perfect Parry (relâchement bouclier à 1..3 frames de l'impact hitbox avec stick neutre)
- Tech au sol & Wall-Tech sous le stage (dans la fenêtre de collision)
- Sauvetage Cinématique Critique Off-Stage (avant franchissement de M_y < 0)
- Punition Two-Frame au rebord (Down-Tilt sur les 2 frames de CLIFF_CATCH)
- Punition Out-of-Shield optimale dès que opp_remaining_lag >= fastest_oos_frame
"""

from __future__ import annotations

import math
import random
from typing import Optional

from ..controller.micro_macros import FrameMacroExecutor, MacroType
from ..env.observation_encoder import ObservationEncoder
from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import ControllerCommand
from ..rewards.recovery_reward import RecoveryLedgeReward


class TacticalReflexShield:
    """Superviseur déterministe ultra-rapide combiné à la politique RecurrentPPO."""

    def __init__(
        self,
        encoder: ObservationEncoder,
        fastest_oos_frame: int = 6,
        seed: Optional[int] = None,
    ) -> None:
        self.encoder = encoder
        self.fastest_oos_frame = fastest_oos_frame
        self._rng = random.Random(seed)
        self.last_triggered_reflex: str = ""

    def evaluate_override(
        self,
        state: GameStateSnapshot,
        macro_executor: FrameMacroExecutor,
        parry_prob: float = 1.0,
        tech_prob: float = 1.0,
        two_frame_prob: float = 1.0,
        oos_enabled: bool = True,
        recovery_guard_enabled: bool = True,
    ) -> Optional[ControllerCommand]:
        """
        Inspecte le `GameStateSnapshot` à la frame t.
        Si une fenêtre frame-perfect critique est détectée, déclenche l'action optimale.
        Retourne `None` si le réseau RecurrentPPO garde le plein contrôle.
        """
        self.last_triggered_reflex = ""
        b = state.bot
        o = state.opponent
        st = state.stage

        if macro_executor.is_busy:
            return None

        # --------------------------------------------------------------------
        # 1. TECH AU SOL & WALL-TECH (Survie aux Stage Spikes & gros coups)
        # --------------------------------------------------------------------
        if b.can_tech_now and self._rng.random() <= tech_prob:
            self.last_triggered_reflex = "TECH / WALL-TECH (1f)"
            macro_executor.trigger(MacroType.TECH_PULSE)
            return macro_executor.resolve_frame_command(ControllerCommand())

        # --------------------------------------------------------------------
        # 2. PERFECT PARRY (Relâchement bouclier à l'impact exact d'une hitbox)
        # --------------------------------------------------------------------
        if b.is_shielding and b.shieldstun_frames_left <= 0.0 and o.active_hitboxes:
            hurt_xmin, hurt_ymin, hurt_xmax, hurt_ymax = b.hurtbox
            imminent_hit = False
            for hb in o.active_hitboxes:
                # Projection de la position de la hitbox à t et t+1 avec la vitesse adverse
                for dt in (0.0, 1.0, 2.0):
                    hx = hb.p1[0] + o.vx * dt
                    hy = hb.p1[1] + o.vy * dt
                    cx = max(hurt_xmin, min(hx, hurt_xmax))
                    cy = max(hurt_ymin, min(hy, hurt_ymax))
                    if (hx - cx) ** 2 + (hy - cy) ** 2 <= (hb.radius + 1.8) ** 2:
                        imminent_hit = True
                        break
                if imminent_hit:
                    break

            if imminent_hit and self._rng.random() <= parry_prob:
                self.last_triggered_reflex = "PERFECT PARRY (1f)"
                macro_executor.trigger(MacroType.PERFECT_PARRY_RELEASE)
                return macro_executor.resolve_frame_command(ControllerCommand())

        # --------------------------------------------------------------------
        # 3. GARDE-FOU DE RECOVERY CRITIQUE OFF-STAGE (Cinématique 2D Complète)
        # --------------------------------------------------------------------
        if recovery_guard_enabled and not b.is_in_hitstun:
            if RecoveryLedgeReward.is_offstage(b, st):
                lx, ly = RecoveryLedgeReward.nearest_ledge(b, st)
                horiz_dist = abs(lx - b.x)
                dir_to_ledge = 1.0 if lx >= b.x else -1.0
                margin_y = self.encoder.compute_kinematic_margin_y(b, ly)

                # En cours d'Up-B ou en Freefall (helpless) : drift maximal vers la snap-box du rebord
                if b.is_helpless or b.faf > b.action_frame:
                    self.last_triggered_reflex = "RECOVERY DRIFT TO LEDGE"
                    return ControllerCommand(stick_x=dir_to_ledge, stick_y=0.2)

                # Temps horizontal nécessaire pour rejoindre le rebord (air speed ~1.2 u/frame)
                frames_needed_horiz = max(0.0, (horiz_dist - 8.0) / 1.15)
                # Double saut nécessaire si loin horizontalement sous le stage ou si la marge verticale baisse
                if (
                    b.jumps_left > 0
                    and b.vy <= 0.35
                    and (
                        b.y < (ly - 14.0)
                        or (horiz_dist > 26.0 and b.y < (ly + 10.0))
                        or margin_y <= 28.0
                        or frames_needed_horiz > 24.0
                    )
                ):
                    self.last_triggered_reflex = "RECOVERY OPTIMAL DOUBLE-JUMP"
                    return ControllerCommand(stick_x=dir_to_ledge, btn_jump=True)

                # Up-B Sweetspot dès qu'on est sous le rebord à portée ou à la limite cinématique
                if b.up_b_available and b.vy <= 0.25:
                    in_upb_box = horiz_dist <= 30.0 and (ly - 46.0) <= b.y <= (ly - 8.0)
                    critical_low = b.jumps_left == 0 and (b.y <= (ly - 22.0) or margin_y <= 18.0)
                    if in_upb_box or critical_low:
                        self.last_triggered_reflex = "LEDGE SWEETSPOT UP-B"
                        macro_executor.trigger(MacroType.UP_B_TOWARD_LEDGE, target_dir_x=dir_to_ledge)
                        return macro_executor.resolve_frame_command(ControllerCommand())

                # En hauteur off-stage : drift pur vers le rebord sans jamais fast-fall ni air-dodge suicide
                if horiz_dist > 7.0 or b.y < ly:
                    self.last_triggered_reflex = "RECOVERY AIR-DRIFT"
                    return ControllerCommand(stick_x=dir_to_ledge, stick_y=0.15)

        # --------------------------------------------------------------------
        # 4. PUNITION TWO-FRAME AU REBORD (Frappe les 2 frames vulnérables)
        # --------------------------------------------------------------------
        if (
            b.is_grounded
            and not b.is_in_hitstun
            and b.faf <= b.action_frame
            and o.is_in_two_frame_window
        ):
            dist_x = abs(o.x - b.x)
            if dist_x <= 17.5 and self._rng.random() <= two_frame_prob:
                face_opp = 1.0 if o.x >= b.x else -1.0
                self.last_triggered_reflex = "TWO-FRAME LEDGE SNIPE"
                return ControllerCommand(stick_x=face_opp * 0.35, stick_y=-0.85, btn_a=True)

        # --------------------------------------------------------------------
        # 5. PUNITION OUT-OF-SHIELD (OoS) OPTIMALE
        # --------------------------------------------------------------------
        if oos_enabled and b.is_shielding and b.shieldstun_frames_left <= 0.0:
            opp_rem_lag = max(0.0, o.faf - o.action_frame) if o.faf > 0 else 0.0
            dx = o.x - b.x
            dy = o.y - b.y
            dist = math.hypot(dx, dy)

            if dist <= 18.0 and opp_rem_lag >= self.fastest_oos_frame:
                dir_x = 1.0 if dx >= 0 else -1.0
                if opp_rem_lag >= 10.0 and o.is_grounded and (dx * b.facing > 0) and abs(dx) <= 13.0:
                    self.last_triggered_reflex = "OOS SHIELD-GRAB"
                    macro_executor.trigger(MacroType.OOS_SHIELD_GRAB, target_dir_x=dir_x)
                elif opp_rem_lag >= 9.0:
                    self.last_triggered_reflex = "OOS UP-SMASH"
                    macro_executor.trigger(MacroType.OOS_UP_SMASH, target_dir_x=dir_x)
                else:
                    self.last_triggered_reflex = "OOS FRAME-PERFECT UP-B"
                    macro_executor.trigger(MacroType.OOS_UP_B, target_dir_x=dir_x)
                return macro_executor.resolve_frame_command(ControllerCommand())

        return None
