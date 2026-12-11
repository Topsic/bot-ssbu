"""
Widgets de visualisation télémétrique temps réel (60 Hz) :
1. `LiveArenaRadarWidget` : Rendu vectoriel 2D des Blast Zones, du Stage, des Plateformes,
   des Ledges (avec alerte Two-Frame), des Hurtboxes, des Boucliers, de l'Armure et des Hitboxes !
2. `VirtualPadVisualizer` : Affichage temps réel des deux sticks analogiques et des boutons envoyés.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from ..memory.ryujinx_reader import FighterSnapshot, GameStateSnapshot
from ..memory.simulator_backend import ControllerCommand


class LiveArenaRadarWidget(QWidget):
    """Radar tactique temps réel affichant les Hitboxes/Hurtboxes invisibles extraites de la RAM."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(540, 340)
        self._state: Optional[GameStateSnapshot] = None
        self._active_reflex: str = ""

    def update_state(self, state: GameStateSnapshot, active_reflex: str = "") -> None:
        self._state = state
        self._active_reflex = active_reflex
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())

        # Fond sombre quadrillé
        painter.fillRect(QRectF(0, 0, w, h), QColor("#0b0e17"))

        if self._state is None:
            painter.setPen(QColor("#6c7a9c"))
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(
                QRectF(0, 0, w, h),
                Qt.AlignmentFlag.AlignCenter,
                "Radar Tactique RAM 60 FPS en attente...\nCliquez sur « Démarrer le Bot » pour visualiser les Hitboxes & Hurtboxes.",
            )
            return

        st = self._state.stage
        world_w = max(100.0, (st.blastzone_right - st.blastzone_left) + 40.0)
        world_h = max(100.0, (st.blastzone_top - st.blastzone_bottom) + 40.0)
        scale = min(w / world_w, h / world_h)

        cx = w * 0.5 - ((st.blastzone_left + st.blastzone_right) * 0.5) * scale
        cy = h * 0.5 + ((st.blastzone_top + st.blastzone_bottom) * 0.5) * scale

        def to_screen(wx: float, wy: float) -> QPointF:
            return QPointF(cx + wx * scale, cy - wy * scale)

        # 1. Blast Zones (limites de mort)
        bz_tl = to_screen(st.blastzone_left, st.blastzone_top)
        bz_br = to_screen(st.blastzone_right, st.blastzone_bottom)
        bz_pen = QPen(QColor("#ff3366"), 1.5, Qt.PenStyle.DashLine)
        painter.setPen(bz_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(bz_tl, bz_br))

        # 2. Sol principal & Plateformes
        for x_min, x_max, py, is_pass in st.platforms:
            p1 = to_screen(x_min, py)
            p2 = to_screen(x_max, py)
            if not is_pass:
                # Bloc solide sous le stage (murs de Wall-Tech visibles !)
                under_br = to_screen(x_max, py - 48.0)
                painter.setPen(QPen(QColor("#3949ab"), 2.0))
                painter.setBrush(QBrush(QColor(35, 45, 90, 150)))
                painter.drawRect(QRectF(p1, under_br))
            else:
                painter.setPen(QPen(QColor("#7986cb"), 2.5))
                painter.drawLine(p1, p2)

        # 3. Rebords (Ledges)
        for lx, ly in (st.ledge_left, st.ledge_right):
            lp = to_screen(lx, ly)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#ffd54f")))
            painter.drawEllipse(lp, 4.5, 4.5)

        # 4. Rendu des 2 Combattants (Hurtboxes, Shields, Invincibilité, Armor & Hitboxes)
        self._draw_fighter(painter, self._state.opponent, QColor("#ff5252"), "OPP", to_screen, scale)
        self._draw_fighter(painter, self._state.bot, QColor("#00e5ff"), "BOT", to_screen, scale)

        # 5. Bandeau HUD supérieur (Score, %, Frame & Réflexe Actif)
        b, o = self._state.bot, self._state.opponent
        painter.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        painter.setPen(QColor("#00e5ff"))
        painter.drawText(
            14,
            24,
            f"BOT  {'●' * b.stocks}  {b.percent:5.1f}%  Shield:{b.shield_hp:4.1f}  Jumps:{b.jumps_left}",
        )
        painter.setPen(QColor("#ff5252"))
        painter.drawText(
            14,
            44,
            f"OPP  {'●' * o.stocks}  {o.percent:5.1f}%  Shield:{o.shield_hp:4.1f}  "
            f"{'[2-FRAME VULN !]' if o.is_in_two_frame_window else ''}",
        )

        if self._active_reflex:
            painter.setPen(QColor("#00e676"))
            painter.drawText(int(w - 270), 24, f"Action : {self._active_reflex}")
        painter.setPen(QColor("#8c9eff"))
        painter.drawText(int(w - 270), 44, f"Frame Moteur : {self._state.frame_count:07d}")

    @staticmethod
    def _draw_fighter(
        painter: QPainter,
        f: FighterSnapshot,
        base_color: QColor,
        tag: str,
        to_screen,
        scale: float,
    ) -> None:
        xmin, ymin, xmax, ymax = f.hurtbox
        tl = to_screen(xmin, ymax)
        br = to_screen(xmax, ymin)

        # Couleur Hurtbox : Or si invincible/intangible, Violet si Super/Heavy Armor, sinon couleur joueur
        if f.invincibility_frames > 0:
            box_color = QColor("#ffd740")
        elif f.armor_type > 0:
            box_color = QColor("#e040fb")
        else:
            box_color = base_color

        fill = QColor(box_color)
        fill.setAlpha(95)
        painter.setPen(QPen(box_color, 2.0))
        painter.setBrush(QBrush(fill))
        painter.drawRect(QRectF(tl, br))

        # Bulle de Bouclier proportionnelle à shield_hp / 50.0
        center = to_screen(f.x, f.y + 7.0)
        if f.is_shielding:
            rad_px = max(4.0, (9.5 * (f.shield_hp / 50.0)) * scale)
            sh_fill = QColor(base_color)
            sh_fill.setAlpha(115)
            painter.setPen(QPen(QColor("#ffffff"), 1.5))
            painter.setBrush(QBrush(sh_fill))
            painter.drawEllipse(center, rad_px, rad_px)

        # Hitboxes actives (cercles rouges/oranges translucides)
        for hb in f.active_hitboxes:
            hp = to_screen(hb.p1[0], hb.p1[1])
            hr = max(3.0, hb.radius * scale)
            hb_col = QColor("#ff1744") if hb.id == 0 else QColor("#ff9100")
            hb_fill = QColor(hb_col)
            hb_fill.setAlpha(145)
            painter.setPen(QPen(hb_col, 1.8))
            painter.setBrush(QBrush(hb_fill))
            painter.drawEllipse(hp, hr, hr)

        # Étiquette joueur
        painter.setPen(QColor("#ffffff"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.drawText(QPointF(tl.x(), tl.y() - 5.0), f"{tag} ({f.percent:.0f}%)")


class VirtualPadVisualizer(QWidget):
    """Visualiseur compact en temps réel de la manette virtuelle vgamepad."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(92)
        self._cmd = ControllerCommand()

    def update_command(self, cmd: ControllerCommand) -> None:
        self._cmd = cmd
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        painter.fillRect(QRectF(0, 0, w, h), QColor("#121624"))

        # Stick Gauche & C-Stick
        self._draw_stick(painter, 52.0, h * 0.5, 28.0, self._cmd.stick_x, self._cmd.stick_y, "L-Stick", "#00e5ff")
        self._draw_stick(painter, 145.0, h * 0.5, 24.0, self._cmd.c_stick_x, self._cmd.c_stick_y, "C-Stick", "#ffd740")

        # Boutons
        buttons = [
            ("A", self._cmd.btn_a, "#00e676"),
            ("B", self._cmd.btn_b, "#ff5252"),
            ("JUMP", self._cmd.btn_jump, "#40c4ff"),
            ("SHIELD", self._cmd.btn_shield, "#b388ff"),
            ("GRAB", self._cmd.btn_grab, "#ffd740"),
        ]
        x_start = 215.0
        for idx, (label, pressed, col_hex) in enumerate(buttons):
            bx = x_start + idx * 64.0
            rect = QRectF(bx, h * 0.5 - 16.0, 56.0, 32.0)
            col = QColor(col_hex) if pressed else QColor("#232942")
            painter.setPen(QPen(QColor(col_hex), 1.5))
            painter.setBrush(QBrush(col))
            painter.drawRoundedRect(rect, 6.0, 6.0)
            painter.setPen(QColor("#0b0e17") if pressed else QColor("#cfd8dc"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    @staticmethod
    def _draw_stick(
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        sx: float,
        sy: float,
        label: str,
        color_hex: str,
    ) -> None:
        painter.setPen(QPen(QColor("#3949ab"), 1.5))
        painter.setBrush(QBrush(QColor("#0b0e17")))
        painter.drawEllipse(QPointF(cx, cy), radius, radius)

        dot = QPointF(cx + sx * (radius - 5.0), cy - sy * (radius - 5.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(color_hex)))
        painter.drawEllipse(dot, 6.0, 6.0)

        painter.setPen(QColor("#9fa8da"))
        painter.setFont(QFont("Segoe UI", 7))
        painter.drawText(QRectF(cx - 30, cy + radius + 1, 60, 14), Qt.AlignmentFlag.AlignCenter, label)
