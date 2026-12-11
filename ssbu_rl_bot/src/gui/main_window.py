"""
Fenêtre Principale PyQt6 du Bot IA Super Smash Bros. Ultimate (Ryujinx 60 FPS).
Permet :
1. De lier le bot au processus Ryujinx.exe (RAM Pymem) et à vgamepad (ViGEmBus) ou au Simulateur.
2. De basculer en direct entre les 3 Modes : God Mode (1f), Human-Like (12-18f), Adaptive Coaching (Online RL + DDA).
3. De visualiser à 60 Hz le Radar Hitboxes/Hurtboxes, la manette virtuelle et l'analyseur d'habitudes adverses.
4. De paramétrer et lancer l'entraînement RecurrentPPO (LSTM) avec courbes de Reward en direct.
"""

from __future__ import annotations

import ctypes
import os
import shutil
from pathlib import Path
from typing import Optional

import pyqtgraph as pg
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from stable_baselines3.common.vec_env import DummyVecEnv
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..brain.modes.god_mode import ModeTelemetry
from ..brain.orchestrator import BehaviorOrchestrator, BotBehaviorMode
from ..brain.ppo_lstm_agent import SSBURecurrentPPOAgent
from ..brain.rtx_gpu_optimizer import get_optimal_rtx_profile
from ..controller.vgamepad_driver import ButtonLayoutProfile, VirtualGamepadDriver
from ..env.ssbu_gym_env import SSBUGymEnv
from ..memory.ryujinx_reader import GameStateSnapshot
from ..memory.simulator_backend import ControllerCommand
from ..memory.source_manager import AcquisitionMode
from .live_telemetry_hud import LiveArenaRadarWidget, VirtualPadVisualizer
from .worker_threads import OfflineTrainingWorker, RealtimeBotWorker

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0f121d;
    color: #e2e8f0;
    font-family: 'Segoe UI', sans-serif;
    font-size: 10pt;
}
QGroupBox {
    border: 1px solid #252d47;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: bold;
    color: #00e5ff;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QPushButton {
    background-color: #1e2640;
    border: 1px solid #3949ab;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: bold;
    color: #ffffff;
}
QPushButton:hover {
    background-color: #2c385e;
    border-color: #00e5ff;
}
QPushButton#primaryBtn {
    background-color: #00b8d4;
    border-color: #00e5ff;
    color: #090c14;
}
QPushButton#primaryBtn:hover {
    background-color: #00e5ff;
}
QPushButton#dangerBtn {
    background-color: #c62828;
    border-color: #ff5252;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #171c2e;
    border: 1px solid #303b5c;
    border-radius: 5px;
    padding: 4px 8px;
    color: #ffffff;
}
QProgressBar {
    background-color: #171c2e;
    border: 1px solid #2c385e;
    border-radius: 5px;
    text-align: center;
    color: #ffffff;
    height: 18px;
}
QProgressBar::chunk {
    background-color: #7c4dff;
    border-radius: 4px;
}
QTabWidget::pane {
    border: 1px solid #252d47;
    border-radius: 6px;
}
QTabBar::tab {
    background-color: #171c2e;
    padding: 8px 18px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background-color: #283354;
    color: #00e5ff;
    font-weight: bold;
}
"""


class SSBUAiMainWindow(QMainWindow):
    """Centre de contrôle complet du Bot IA SSBU (Ryujinx 60 FPS + RecurrentPPO)."""

    def __init__(self, project_root: Path) -> None:
        super().__init__()
        self.project_root = project_root
        self.checkpoints_dir = project_root / "checkpoints"
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        self.default_ckpt = self.checkpoints_dir / "base_policy.zip"

        self.setWindowTitle("SSBU Ultimate AI Bot — Ryujinx 60 FPS RAM Hook & RecurrentPPO")
        self.resize(1240, 790)
        self.setStyleSheet(DARK_STYLESHEET)

        # Initialisation du moteur RL auto-calibré NVIDIA RTX (20xx/3050/40xx/5060), manette et orchestrateur
        is_offscreen = os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        self.rtx_profile = get_optimal_rtx_profile("auto")
        self.gamepad = VirtualGamepadDriver(
            profile=ButtonLayoutProfile.NINTENDO_POSITIONAL,
            force_dry_run=is_offscreen,
        )
        self.train_env = SSBUGymEnv(
            acquisition_mode=AcquisitionMode.SIMULATOR,
            opponent_style="mixed_league",
        )
        n_gpu_arenas = 1 if is_offscreen else self.rtx_profile.recommended_gui_envs
        n_steps = 128 if is_offscreen else self.rtx_profile.recommended_n_steps
        gui_bs = 128 if is_offscreen else min(self.rtx_profile.recommended_batch_size, n_gpu_arenas * n_steps)
        self.vec_train_env = DummyVecEnv(
            [
                (
                    lambda idx=i: SSBUGymEnv(
                        acquisition_mode=AcquisitionMode.SIMULATOR,
                        opponent_style="mixed_league",
                        seed=4000 + idx * 73,
                    )
                )
                for i in range(n_gpu_arenas)
            ]
        )
        self.agent = SSBURecurrentPPOAgent(
            env=self.vec_train_env,
            n_steps=n_steps,
            batch_size=gui_bs,
            device="auto",
            tensorboard_log=str(project_root / "logs"),
        )
        if self.default_ckpt.exists():
            try:
                self.agent.load_checkpoint(self.default_ckpt)
            except Exception:
                pass

        self.orchestrator = BehaviorOrchestrator(
            agent=self.agent,
            encoder=self.train_env.encoder,
            reward_engine=self.train_env.reward_engine,
            initial_mode=BotBehaviorMode.GOD_MODE,
            autosave_path=self.default_ckpt,
        )

        self.bot_worker: Optional[RealtimeBotWorker] = None
        self.train_worker: Optional[OfflineTrainingWorker] = None
        self._reward_curve_x: list[int] = []
        self._reward_curve_y: list[float] = []

        self._build_ui()
        self._refresh_connection_labels()

    # ------------------------------------------------------------------------
    # CONSTRUCTION DE L'INTERFACE GRAPHIQUE
    # ------------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(14)

        # === COLONNE GAUCHE : CONNEXION, SÉLECTION MODE 1/2/3 & PILOTAGE ===
        left_panel = QWidget()
        left_panel.setFixedWidth(390)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)

        title_lbl = QLabel("SSBU ULTIMATE RL BOT")
        title_lbl.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        title_lbl.setStyleSheet("color: #00e5ff;")
        sub_lbl = QLabel(f"Backend PyTorch : {self.agent.device_label} | RecurrentPPO LSTM")
        sub_color = "#00e676" if self.agent.device_str.startswith("cuda") else "#8c9eff"
        sub_lbl.setStyleSheet(f"color: {sub_color}; font-size: 9pt; font-weight: bold;")
        sub_lbl.setWordWrap(True)
        left_layout.addWidget(title_lbl)
        left_layout.addWidget(sub_lbl)

        # 1. Liaison Ryujinx & vgamepad
        conn_group = QGroupBox("1. Liaison Émulateur Ryujinx & Manette")
        conn_form = QFormLayout(conn_group)

        self.source_combo = QComboBox()
        self.source_combo.addItem("Ryujinx.exe (RAM Pymem 60 FPS Live)", AcquisitionMode.RYUJINX_LIVE)
        self.source_combo.addItem("Simulateur Physique SSBU 60 FPS (Test/Visualisation)", AcquisitionMode.SIMULATOR)
        conn_form.addRow("Source :", self.source_combo)

        self.slot_combo = QComboBox()
        self.slot_combo.addItem("Joueur 1 (Player1)", 0)
        self.slot_combo.addItem("Joueur 2 (Player2)", 1)
        conn_form.addRow("Slot Bot :", self.slot_combo)

        self.layout_combo = QComboBox()
        self.layout_combo.addItem("Nintendo Positionnel (Config.json)", ButtonLayoutProfile.NINTENDO_POSITIONAL)
        self.layout_combo.addItem("Xbox Direct (A->A, B->B)", ButtonLayoutProfile.XBOX_LITERAL)
        self.layout_combo.currentIndexChanged.connect(self._on_pad_profile_changed)
        conn_form.addRow("Mapping :", self.layout_combo)

        self.ram_status_lbl = QLabel("RAM : En attente")
        self.pad_status_lbl = QLabel("Gamepad : Vérification...")
        self.pad_status_lbl.setWordWrap(True)
        conn_form.addRow(self.ram_status_lbl)
        conn_form.addRow(self.pad_status_lbl)

        btn_attach = QPushButton("Lier à Ryujinx.exe && Tester vgamepad")
        btn_attach.clicked.connect(self._on_attach_clicked)
        conn_form.addRow(btn_attach)

        btn_deploy_plugin = QPushButton("📦 Installer Plugin Skyline dans Ryujinx...")
        btn_deploy_plugin.clicked.connect(self._on_deploy_skyline_clicked)
        conn_form.addRow(btn_deploy_plugin)
        left_layout.addWidget(conn_group)

        # 2. Choix du Mode de Comportement (1 / 2 / 3)
        mode_group = QGroupBox("2. Mode d'Intelligence Artificielle")
        mode_layout = QVBoxLayout(mode_group)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Mode 1 : God Mode (1-Frame Parfait, Imbattable)", BotBehaviorMode.GOD_MODE)
        self.mode_combo.addItem("Mode 2 : Human-Like (Lag 12-18f, Erreurs Spacing)", BotBehaviorMode.HUMAN_LIKE)
        self.mode_combo.addItem("Mode 3 : Adaptive Coaching (Online RL + DDA)", BotBehaviorMode.ADAPTIVE_COACHING)
        self.mode_combo.addItem("Mode 4 : Live Pro Training (1f + Online RL vs CPU Niv.9)", BotBehaviorMode.LIVE_PRO_TRAINING)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_layout.addWidget(self.mode_combo)

        mode_params_form = QFormLayout()
        self.human_delay_min_spin = QSpinBox()
        self.human_delay_min_spin.setRange(1, 30)
        self.human_delay_min_spin.setValue(12)
        self.human_delay_min_spin.valueChanged.connect(self._sync_mode_hyperparams)
        mode_params_form.addRow("Lag Min (Mode 2, frames) :", self.human_delay_min_spin)

        self.human_delay_max_spin = QSpinBox()
        self.human_delay_max_spin.setRange(1, 35)
        self.human_delay_max_spin.setValue(18)
        self.human_delay_max_spin.valueChanged.connect(self._sync_mode_hyperparams)
        mode_params_form.addRow("Lag Max (Mode 2, frames) :", self.human_delay_max_spin)

        self.online_rl_chk = QCheckBox("Activer Online PPO Live (Mode 3)")
        self.online_rl_chk.setChecked(True)
        self.online_rl_chk.toggled.connect(self._sync_mode_hyperparams)
        mode_params_form.addRow(self.online_rl_chk)

        self.dda_bar = QProgressBar()
        self.dda_bar.setRange(0, 100)
        self.dda_bar.setValue(100)
        self.dda_bar.setFormat("Calibrage Niveau DDA : %p%")
        mode_params_form.addRow(self.dda_bar)

        mode_layout.addLayout(mode_params_form)
        left_layout.addWidget(mode_group)

        # 3. Contrôle d'Exécution & Checkpoints
        ctrl_group = QGroupBox("3. Exécution Temps Réel && Modèles")
        ctrl_layout = QVBoxLayout(ctrl_group)

        run_row = QHBoxLayout()
        self.btn_start_bot = QPushButton("▶ Démarrer le Bot (60 FPS)")
        self.btn_start_bot.setObjectName("primaryBtn")
        self.btn_start_bot.clicked.connect(self._on_start_bot)

        self.btn_stop_bot = QPushButton("■ Arrêter")
        self.btn_stop_bot.setObjectName("dangerBtn")
        self.btn_stop_bot.setEnabled(False)
        self.btn_stop_bot.clicked.connect(self._on_stop_bot)

        run_row.addWidget(self.btn_start_bot)
        run_row.addWidget(self.btn_stop_bot)
        ctrl_layout.addLayout(run_row)

        ckpt_row = QHBoxLayout()
        btn_load = QPushButton("Charger .zip")
        btn_load.clicked.connect(self._on_load_checkpoint)
        btn_save = QPushButton("Sauvegarder .zip")
        btn_save.clicked.connect(self._on_save_checkpoint)
        ckpt_row.addWidget(btn_load)
        ckpt_row.addWidget(btn_save)
        ctrl_layout.addLayout(ckpt_row)

        self.live_status_banner = QLabel("Prêt.")
        self.live_status_banner.setWordWrap(True)
        self.live_status_banner.setStyleSheet("color: #00e676; font-size: 9pt;")
        ctrl_layout.addWidget(self.live_status_banner)
        left_layout.addWidget(ctrl_group)

        # 4. Télécommande Menu SSBU (redonne automatiquement le focus Windows à Ryujinx !)
        menu_group = QGroupBox("4. Télécommande Menu SSBU (Choix Perso Bot)")
        menu_layout = QVBoxLayout(menu_group)

        btn_auto_j2 = QPushButton("🤖 Activer J2 (L+R) && Auto-Choisir un Perso")
        btn_auto_j2.setObjectName("primaryBtn")
        btn_auto_j2.clicked.connect(self._auto_select_j2_character)
        menu_layout.addWidget(btn_auto_j2)

        dpad_row = QHBoxLayout()
        for lbl, sx, sy in (("◀", -0.85, 0.0), ("▲", 0.0, 0.85), ("▼", 0.0, -0.85), ("▶", 0.85, 0.0)):
            b_dir = QPushButton(lbl)
            b_dir.clicked.connect(lambda _checked=False, x=sx, y=sy: self._nudge_menu_stick(x, y))
            dpad_row.addWidget(b_dir)

        btn_menu_a = QPushButton("A (Valider)")
        btn_menu_a.clicked.connect(lambda: self._pulse_menu_button(btn_a=True))

        btn_menu_b = QPushButton("B (Retour)")
        btn_menu_b.clicked.connect(lambda: self._pulse_menu_button(btn_b=True))

        dpad_row.addWidget(btn_menu_a)
        dpad_row.addWidget(btn_menu_b)
        menu_layout.addLayout(dpad_row)
        left_layout.addWidget(menu_group)

        left_layout.addStretch()

        # === COLONNE DROITE : ONGLETS RADAR 60 FPS / COACHING & ENTRAÎNEMENT PPO ===
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_live_tab(), "Radar Tactique 60 FPS && Coaching")
        self.tabs.addTab(self._build_training_tab(), "Entraînement RecurrentPPO && Rewards")

        root_layout.addWidget(left_panel)
        root_layout.addWidget(self.tabs, stretch=1)

    def _build_live_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        self.radar_widget = LiveArenaRadarWidget()
        layout.addWidget(self.radar_widget, stretch=1)

        self.pad_visualizer = VirtualPadVisualizer()
        layout.addWidget(self.pad_visualizer)

        # Panneau d'analyse des habitudes adverses (Mode 3 Adaptive Coaching)
        coach_group = QGroupBox("Analyseur d'Habitudes Adverses en Temps Réel (Adaptive Coaching)")
        coach_layout = QVBoxLayout(coach_group)

        self.coaching_advice_lbl = QLabel(
            "Conseil Coach IA : Lance un match en Mode 3 pour analyser tes habitudes défensives."
        )
        self.coaching_advice_lbl.setWordWrap(True)
        self.coaching_advice_lbl.setStyleSheet("color: #ffd740; font-weight: bold;")
        coach_layout.addWidget(self.coaching_advice_lbl)

        bars_form = QFormLayout()
        self.habit_bars: list[QProgressBar] = []
        for label in (
            "Roll-In (Roulade centre) :",
            "Spot-Dodge / Neutral Getup :",
            "Bouclier passif (Shield Camp) :",
            "Saut défensif (Jump Out) :",
        ):
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(25)
            self.habit_bars.append(bar)
            bars_form.addRow(label, bar)

        coach_layout.addLayout(bars_form)
        layout.addWidget(coach_group)
        return page

    def _build_training_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        top_row = QHBoxLayout()

        # Paramètres PPO
        ppo_box = QGroupBox("Hyperparamètres RecurrentPPO")
        ppo_form = QFormLayout(ppo_box)

        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(2048, 2_000_000)
        self.steps_spin.setSingleStep(10_000)
        self.steps_spin.setValue(30_000)
        ppo_form.addRow("Timesteps à entraîner :", self.steps_spin)

        self.lr_spin = QDoubleSpinBox()
        self.lr_spin.setDecimals(5)
        self.lr_spin.setRange(0.00001, 0.01)
        self.lr_spin.setSingleStep(0.00005)
        self.lr_spin.setValue(0.00030)
        ppo_form.addRow("Learning Rate :", self.lr_spin)

        self.curriculum_chk = QCheckBox("Curriculum Off-Stage Recovery && Défense")
        self.curriculum_chk.setChecked(True)
        ppo_form.addRow(self.curriculum_chk)
        top_row.addWidget(ppo_box)

        # Pondération du Reward Shaping
        rew_box = QGroupBox("Poids du Reward Shaping (Anti-Défauts)")
        rew_form = QFormLayout(rew_box)

        self.w_rec_spin = QDoubleSpinBox()
        self.w_rec_spin.setRange(0.0, 15.0)
        self.w_rec_spin.setValue(2.5)
        rew_form.addRow("Recovery PBRS && Ledge :", self.w_rec_spin)

        self.w_parry_spin = QDoubleSpinBox()
        self.w_parry_spin.setRange(0.0, 15.0)
        self.w_parry_spin.setValue(3.0)
        rew_form.addRow("Perfect Parry (1-5f) :", self.w_parry_spin)

        self.w_tech_spin = QDoubleSpinBox()
        self.w_tech_spin.setRange(0.0, 15.0)
        self.w_tech_spin.setValue(2.2)
        rew_form.addRow("Tech Sol && Wall-Tech :", self.w_tech_spin)

        self.w_oos_spin = QDoubleSpinBox()
        self.w_oos_spin.setRange(0.0, 15.0)
        self.w_oos_spin.setValue(2.4)
        rew_form.addRow("Punition Out-of-Shield :", self.w_oos_spin)
        top_row.addWidget(rew_box)

        layout.addLayout(top_row)

        # Boutons de lancement entraînement + Barre de progression
        train_ctrl = QHBoxLayout()
        self.btn_train = QPushButton("⚡ Lancer l'Entraînement Intensif RecurrentPPO")
        self.btn_train.setObjectName("primaryBtn")
        self.btn_train.clicked.connect(self._on_start_training)

        self.btn_stop_train = QPushButton("Arrêter && Sauvegarder")
        self.btn_stop_train.setEnabled(False)
        self.btn_stop_train.clicked.connect(self._on_stop_training)

        train_ctrl.addWidget(self.btn_train)
        train_ctrl.addWidget(self.btn_stop_train)
        layout.addLayout(train_ctrl)

        self.train_progress = QProgressBar()
        self.train_progress.setRange(0, 100)
        self.train_progress.setValue(0)
        layout.addWidget(self.train_progress)

        self.train_metrics_lbl = QLabel("Vitesse : -- FPS | Récompense moyenne par match : --")
        layout.addWidget(self.train_metrics_lbl)

        # Graphique PyQtGraph temps réel
        pg.setConfigOptions(antialias=True)
        self.plot_widget = pg.PlotWidget(title="Courbe d'Apprentissage RecurrentPPO (Reward Moyen / Épisode)")
        self.plot_widget.setBackground("#0b0e17")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.25)
        self.reward_curve = self.plot_widget.plot(pen=pg.mkPen(color="#00e5ff", width=2.5))
        layout.addWidget(self.plot_widget, stretch=1)

        return page

    # ------------------------------------------------------------------------
    # SLOTS & ACTIONS UTILISATEUR
    # ------------------------------------------------------------------------

    def _refresh_connection_labels(self) -> None:
        if self.gamepad.is_hardware_active:
            self.pad_status_lbl.setText("Gamepad : ✅ Xbox 360 Virtuelle active (ViGEmBus)")
            self.pad_status_lbl.setStyleSheet("color: #00e676;")
        else:
            self.pad_status_lbl.setText(f"Gamepad : ⚠️ {self.gamepad.status_message}")
            self.pad_status_lbl.setStyleSheet("color: #ffd740;")

    @staticmethod
    def _focus_ryujinx_window() -> bool:
        """Remet la fenêtre Ryujinx au premier plan Windows (requis par SDL3/XInput)."""
        try:
            user32 = ctypes.windll.user32
            found: list[int] = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum_cb(hwnd, _lparam):
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        title = buf.value.lower()
                        if "ryujinx" in title and "ssbu ultimate ai bot" not in title:
                            found.append(hwnd)
                            return False
                return True

            user32.EnumWindows(_enum_cb, 0)
            if found:
                hwnd = found[0]
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)
                user32.SetForegroundWindow(hwnd)
                return True
        except Exception:
            pass
        return False

    def _on_pad_profile_changed(self) -> None:
        self.gamepad.profile = self.layout_combo.currentData()

    def _nudge_menu_stick(self, stick_x: float, stick_y: float) -> None:
        """Focus Ryujinx puis maintient le stick pendant 320 ms pour déplacer franchement la main J2."""
        if self.bot_worker is not None and self.bot_worker.isRunning():
            return
        self._focus_ryujinx_window()
        QTimer.singleShot(80, lambda: self.gamepad.send(ControllerCommand(stick_x=stick_x, stick_y=stick_y)))
        QTimer.singleShot(400, self.gamepad.release_all)

    def _pulse_menu_button(self, btn_a: bool = False, btn_b: bool = False) -> None:
        """Focus Ryujinx puis appuie sur A ou B pendant 140 ms."""
        if self.bot_worker is not None and self.bot_worker.isRunning():
            return
        self._focus_ryujinx_window()
        QTimer.singleShot(80, lambda: self.gamepad.send(ControllerCommand(btn_a=btn_a, btn_b=btn_b)))
        QTimer.singleShot(220, self.gamepad.release_all)

    def _auto_select_j2_character(self) -> None:
        """Séquence automatique : Focus Ryujinx -> L+R (active J2) -> Monte le curseur -> Appuie A !"""
        if self.bot_worker is not None and self.bot_worker.isRunning():
            return
        self._focus_ryujinx_window()
        self.live_status_banner.setText("Activation J2 (L+R) et sélection automatique du perso en cours...")
        QTimer.singleShot(100, self.gamepad.press_lr_shoulders)
        QTimer.singleShot(260, self.gamepad.release_all)
        QTimer.singleShot(360, lambda: self.gamepad.send(ControllerCommand(stick_y=0.90)))
        QTimer.singleShot(860, self.gamepad.release_all)
        QTimer.singleShot(960, lambda: self.gamepad.send(ControllerCommand(btn_a=True)))
        QTimer.singleShot(1140, self.gamepad.release_all)
        QTimer.singleShot(1200, lambda: self.live_status_banner.setText("Perso J2 sélectionné ! Lance le match (+) sur ta manette PS4."))

    def _on_attach_clicked(self) -> None:
        self.gamepad.connect()
        self._refresh_connection_labels()

        selected_mode: AcquisitionMode = self.source_combo.currentData()
        slot_idx = int(self.slot_combo.currentData())
        self.train_env.source.mode = selected_mode
        self.train_env.source.bot_player_index = slot_idx
        self.train_env.source.ryujinx.bot_idx = slot_idx
        self.train_env.source.ryujinx.opp_idx = 1 - slot_idx

        ok = self.train_env.source.connect()
        self.ram_status_lbl.setText(f"RAM : {self.train_env.source.status_message}")
        self.ram_status_lbl.setStyleSheet("color: #00e676;" if ok else "color: #ff8a65;")

    def _on_deploy_skyline_clicked(self) -> None:
        """Déploie hors-ligne Skyline ExeFS + libssbu_ai_telemetry.nro dans n'importe quel dossier Ryujinx."""
        default_dir = Path(os.environ.get("APPDATA", "")) / "Ryujinx"
        start_dir = str(default_dir if default_dir.exists() else Path.home())
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Sélectionnez le dossier de données Ryujinx (ex: %APPDATA%\\Ryujinx ou dossier 'portable')",
            start_dir,
        )
        if not chosen:
            return

        ryu_dir = Path(chosen)
        prebuilt_exefs = self.project_root / "prebuilt" / "skyline_exefs"
        prebuilt_nro = self.project_root / "prebuilt" / "plugins" / "libssbu_ai_telemetry.nro"

        if not prebuilt_nro.exists():
            QMessageBox.critical(self, "Fichier manquant", f"Plugin précompilé introuvable : {prebuilt_nro}")
            return

        try:
            skyline_mod = ryu_dir / "mods" / "contents" / "01006a800016e000" / "skyline"
            exefs_dst = skyline_mod / "exefs"
            plugin_mod_dst = skyline_mod / "romfs" / "skyline" / "plugins"
            plugin_sd_dst = (
                ryu_dir / "sdcard" / "atmosphere" / "contents" / "01006a800016e000" / "romfs" / "skyline" / "plugins"
            )

            for d in (exefs_dst, plugin_mod_dst, plugin_sd_dst):
                d.mkdir(parents=True, exist_ok=True)

            if prebuilt_exefs.exists():
                for item in prebuilt_exefs.iterdir():
                    if item.is_file():
                        shutil.copy2(item, exefs_dst / item.name)

            shutil.copy2(prebuilt_nro, plugin_mod_dst / "libssbu_ai_telemetry.nro")
            shutil.copy2(prebuilt_nro, plugin_sd_dst / "libssbu_ai_telemetry.nro")

            QMessageBox.information(
                self,
                "Plugin Skyline Installé",
                f"Skyline et libssbu_ai_telemetry.nro ont été installés dans :\n{ryu_dir}\n\n"
                "Pensez à vérifier dans Ryujinx (Clic droit sur SSBU -> Gérer les Mods) que 'skyline' est coché.",
            )
            self.live_status_banner.setText(f"Plugin Skyline déployé avec succès dans {ryu_dir.name}.")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur d'installation", str(exc))

    def _on_mode_changed(self) -> None:
        mode: BotBehaviorMode = self.mode_combo.currentData()
        self.orchestrator.set_mode(mode)
        self.live_status_banner.setText(f"Mode basculé en direct -> {self.mode_combo.currentText()}")

    def _sync_mode_hyperparams(self) -> None:
        d_min = self.human_delay_min_spin.value()
        d_max = max(d_min, self.human_delay_max_spin.value())
        self.orchestrator.human_ctrl.delay_min = d_min
        self.orchestrator.human_ctrl.delay_max = d_max
        self.orchestrator.coaching_ctrl.enable_online_rl = self.online_rl_chk.isChecked()

    def _on_start_bot(self) -> None:
        if self.bot_worker is not None and self.bot_worker.isRunning():
            return

        selected_mode: AcquisitionMode = self.source_combo.currentData()
        slot_idx = int(self.slot_combo.currentData())
        self.train_env.source.mode = selected_mode
        self.train_env.source.bot_player_index = slot_idx
        self._sync_mode_hyperparams()
        self.orchestrator.set_mode(self.mode_combo.currentData())

        self.bot_worker = RealtimeBotWorker(
            source=self.train_env.source,
            orchestrator=self.orchestrator,
            gamepad=self.gamepad,
        )
        self.bot_worker.telemetry_signal.connect(self._on_realtime_telemetry)
        self.bot_worker.status_signal.connect(self.live_status_banner.setText)
        self.bot_worker.finished.connect(self._on_bot_worker_stopped)

        self.btn_start_bot.setEnabled(False)
        self.btn_stop_bot.setEnabled(True)
        self.bot_worker.start()
        self._focus_ryujinx_window()

    def _on_stop_bot(self) -> None:
        if self.bot_worker is not None:
            self.bot_worker.stop()
            self.bot_worker.wait(1500)

    def _on_bot_worker_stopped(self) -> None:
        self.btn_start_bot.setEnabled(True)
        self.btn_stop_bot.setEnabled(False)

    def _on_realtime_telemetry(
        self,
        state: GameStateSnapshot,
        cmd: ControllerCommand,
        telem: ModeTelemetry,
        habit_probs: tuple,
    ) -> None:
        self.radar_widget.update_state(state, active_reflex=telem.active_reflex)
        self.pad_visualizer.update_command(cmd)
        self.dda_bar.setValue(int(telem.dda_difficulty_pct))
        self.coaching_advice_lbl.setText(
            f"[{telem.mode_name} | Lag:{telem.effective_delay_frames}f | "
            f"Online Updates:{telem.online_updates}] {telem.coaching_insight}"
        )
        for idx, p in enumerate(habit_probs):
            self.habit_bars[idx].setValue(int(round(p * 100)))

    def _on_start_training(self) -> None:
        if self.bot_worker is not None and self.bot_worker.isRunning():
            QMessageBox.warning(
                self,
                "Bot Temps Réel Actif",
                "Arrêtez d'abord la boucle 60 FPS avant de lancer l'entraînement accéléré.",
            )
            return

        # Application des poids de Reward configurés dans l'interface à toutes les arènes GPU
        self.train_env.source.mode = AcquisitionMode.SIMULATOR
        all_arenas = [self.train_env, *self.vec_train_env.envs]
        for arena in all_arenas:
            if isinstance(arena, SSBUGymEnv):
                arena.curriculum_enabled = self.curriculum_chk.isChecked()
                w = arena.reward_engine.weights
                w.recovery_pbrs = self.w_rec_spin.value()
                w.perfect_parry = self.w_parry_spin.value()
                w.tech_success = self.w_tech_spin.value()
                w.oos_punish = self.w_oos_spin.value()

        for pg_group in self.agent.model.policy.optimizer.param_groups:
            pg_group["lr"] = self.lr_spin.value()

        self._reward_curve_x.clear()
        self._reward_curve_y.clear()
        self.reward_curve.setData([], [])

        self.train_worker = OfflineTrainingWorker(
            agent=self.agent,
            total_timesteps=self.steps_spin.value(),
            checkpoint_path=self.default_ckpt,
        )
        self.train_worker.progress_signal.connect(self._on_training_progress)
        self.train_worker.finished_signal.connect(self._on_training_finished)

        self.btn_train.setEnabled(False)
        self.btn_stop_train.setEnabled(True)
        self.train_worker.start()

    def _on_stop_training(self) -> None:
        if self.train_worker is not None:
            self.train_worker.request_stop()

    def _on_training_progress(
        self, steps: int, pct: int, fps: float, mean_rew: float
    ) -> None:
        self.train_progress.setValue(pct)
        self.train_metrics_lbl.setText(
            f"Steps : {steps:,} | Vitesse : {fps:,.0f} FPS | Reward Moyen / Match : {mean_rew:+.2f}"
        )
        self._reward_curve_x.append(steps)
        self._reward_curve_y.append(mean_rew)
        self.reward_curve.setData(self._reward_curve_x, self._reward_curve_y)

    def _on_training_finished(self, msg: str, ok: bool) -> None:
        self.btn_train.setEnabled(True)
        self.btn_stop_train.setEnabled(False)
        self.live_status_banner.setText(msg)

    def _on_save_checkpoint(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Sauvegarder le modèle RecurrentPPO",
            str(self.default_ckpt),
            "Modèles Stable-Baselines3 (*.zip)",
        )
        if file_path:
            saved = self.agent.save_checkpoint(file_path)
            self.live_status_banner.setText(f"Modèle sauvegardé : {saved.name}")

    def _on_load_checkpoint(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Charger un modèle RecurrentPPO",
            str(self.checkpoints_dir),
            "Modèles Stable-Baselines3 (*.zip)",
        )
        if file_path:
            self.agent.load_checkpoint(file_path)
            self.live_status_banner.setText(f"Modèle chargé : {Path(file_path).name}")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.bot_worker is not None and self.bot_worker.isRunning():
            self.bot_worker.stop()
            self.bot_worker.wait(1500)
        if self.train_worker is not None and self.train_worker.isRunning():
            self.train_worker.request_stop()
            self.train_worker.wait(2000)
        self.vec_train_env.close()
        self.train_env.close()
        super().closeEvent(event)
