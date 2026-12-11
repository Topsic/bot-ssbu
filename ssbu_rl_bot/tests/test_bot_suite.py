"""
Suite complète de tests unitaires et d'intégration du Bot IA Super Smash Bros. Ultimate.
Vérifie :
1. La désérialisation binaire zero-copy du Memory Reader (`RawTelemetryPacket` / `SSBUAI_V`).
2. L'encodeur d'observation 48D, l'absence de NaN et la marge cinématique M_y(s_t).
3. Les propriétés mathématiques de la Reward Function de Recovery (anti-suicide PBRS, Point-of-No-Return, Two-Frame).
4. Les micro-macros frame-perfect (Perfect Parry stick neutre, Short-Hop 3e frame) et le TacticalReflexShield.
5. Les 3 modes comportementaux (God Mode 1f, Human-Like 12-18f FIFO, Adaptive Coaching Online PPO + Habit Profiler + DDA).
"""

from __future__ import annotations

import ctypes

import numpy as np
import pytest
import torch

from src.brain.opponent_profiler import OpponentHabitProfiler
from src.brain.orchestrator import BehaviorOrchestrator, BotBehaviorMode
from src.brain.ppo_lstm_agent import SSBURecurrentPPOAgent, resolve_torch_device
from src.brain.rtx_gpu_optimizer import classify_rtx_profile_from_specs, get_optimal_rtx_profile
from src.brain.tactical_reflex_shield import TacticalReflexShield
from src.controller.micro_macros import FrameMacroExecutor, MacroType
from src.controller.vgamepad_driver import VirtualGamepadDriver
from src.env.observation_encoder import OBSERVATION_DIM, ObservationEncoder
from src.env.ssbu_gym_env import BatchedGPUSelfPlayVecEnv, SSBUGymEnv
from src.memory.ryujinx_reader import (
    TELEMETRY_MAGIC,
    TELEMETRY_STRUCT_VERSION,
    RawTelemetryPacket,
    RyujinxMemoryReader,
)
from src.memory.simulator_backend import (
    STATUS_CLIFF_CATCH,
    STATUS_ROLL,
    ControllerCommand,
    SSBUSimulatorBackend,
)
from src.memory.source_manager import AcquisitionMode
from src.rewards.composite_reward import CompositeRewardEngine


def test_raw_telemetry_packet_binary_layout() -> None:
    """Vérifie l'alignement binaire exact C-Struct lu par Pymem dans la RAM de Ryujinx."""
    pkt = RawTelemetryPacket()
    pkt.magic = TELEMETRY_MAGIC
    pkt.version = TELEMETRY_STRUCT_VERSION
    pkt.frame_count = 12345
    pkt.is_in_match = 1
    pkt.player_count = 2
    pkt.stage.blastzone_left = -240.0
    pkt.stage.blastzone_right = 240.0
    pkt.stage.ledge_left_x = -85.0
    pkt.stage.ledge_right_x = 85.0
    pkt.fighters[0].pos_x = -22.5
    pkt.fighters[0].percent = 42.3
    pkt.fighters[0].shield_hp = 48.0
    pkt.fighters[0].max_jumps = 2
    pkt.fighters[0].jumps_used = 1
    pkt.fighters[1].ledge_two_frame_vuln = 1

    raw_buf = ctypes.string_at(ctypes.byref(pkt), ctypes.sizeof(pkt))
    unpacked = RawTelemetryPacket.from_buffer_copy(raw_buf)

    assert unpacked.magic == b"SSBUAI_V"
    assert unpacked.frame_count == 12345
    fighter0 = RyujinxMemoryReader._parse_fighter(unpacked.fighters[0])
    fighter1 = RyujinxMemoryReader._parse_fighter(unpacked.fighters[1])
    assert pytest.approx(fighter0.x, rel=1e-5) == -22.5
    assert pytest.approx(fighter0.percent, rel=1e-4) == 42.3
    assert fighter0.jumps_left == 1
    assert fighter1.is_in_two_frame_window is True


def test_observation_encoder_shape_and_kinematic_margin() -> None:
    sim = SSBUSimulatorBackend(seed=7)
    snap = sim.reset_match(scenario="offstage_recovery")
    enc = ObservationEncoder()

    obs = enc.encode(snap)
    assert obs.shape == (OBSERVATION_DIM,)
    assert obs.dtype == np.float32
    assert not np.isnan(obs).any()
    assert not np.isinf(obs).any()

    # Quand le bot perd son double saut et son Up-B très bas sous le stage, M_y doit devenir < 0
    helpless_bot = snap.bot
    helpless_bot.y = -35.0
    helpless_bot.vy = -1.5
    helpless_bot.jumps_left = 0
    helpless_bot.up_b_available = False
    helpless_bot.is_helpless = True
    assert enc.compute_kinematic_margin_y(helpless_bot, ledge_y=0.0) < 0.0


def test_recovery_pbrs_anti_suicide_and_ponr_penalty() -> None:
    """Démontre mathématiquement que remonter vers le ledge > 0 et plonger vers la mort < 0."""
    sim = SSBUSimulatorBackend(seed=10)
    enc = ObservationEncoder()
    engine = CompositeRewardEngine(encoder=enc)

    # État initial off-stage à droite (x = +120, y = -25)
    s0 = sim.reset_match(scenario="standard")
    s0.bot.x, s0.bot.y = 120.0, -25.0
    s0.bot.is_grounded = False
    s0.bot.jumps_left = 1
    s0.bot.up_b_available = True

    # Cas A : Le bot remonte vers le rebord droit (85, 0) -> (x = +102, y = -10)
    s_good = sim.get_snapshot()
    s_good.bot.x, s_good.bot.y = 102.0, -10.0
    s_good.bot.vx, s_good.bot.vy = -1.1, 1.8
    s_good.bot.is_grounded = False
    r_good, _ = engine.compute(s0, ControllerCommand(stick_x=-1.0, btn_jump=True), s_good)

    # Cas B : Le bot fast-fall vers la Blast Zone et gaspille ses ressources -> Point-of-No-Return
    s_bad = sim.get_snapshot()
    s_bad.bot.x, s_bad.bot.y = 132.0, -65.0
    s_bad.bot.vx, s_bad.bot.vy = 0.8, -2.5
    s_bad.bot.is_grounded = False
    s_bad.bot.jumps_left = 0
    s_bad.bot.up_b_available = False
    s_bad.bot.is_helpless = True
    r_bad, _ = engine.compute(s0, ControllerCommand(stick_y=-1.0), s_bad)

    assert r_good > 0.3
    assert r_bad < -2.5


def test_frame_perfect_macros_and_tactical_reflexes() -> None:
    """Vérifie le relâchement Parry au neutre, le Tech 1-frame et la punition Two-Frame."""
    macros = FrameMacroExecutor()
    macros.trigger(MacroType.PERFECT_PARRY_RELEASE)
    parry_cmd = macros.resolve_frame_command(ControllerCommand(stick_x=1.0, btn_shield=True))
    # Le stick DOIT être forcé à (0, 0) et btn_shield=False pour éviter une Roll !
    assert parry_cmd.stick_x == 0.0
    assert parry_cmd.stick_y == 0.0
    assert parry_cmd.btn_shield is False

    sim = SSBUSimulatorBackend(seed=99)
    state = sim.reset_match()
    enc = ObservationEncoder()
    shield = TacticalReflexShield(encoder=enc)

    # 1. Test réflexe Tech 1-frame
    state.bot.can_tech_now = True
    cmd_tech = shield.evaluate_override(state, FrameMacroExecutor(), tech_prob=1.0)
    assert cmd_tech is not None and cmd_tech.btn_shield is True
    assert "TECH" in shield.last_triggered_reflex

    # 2. Test réflexe Two-Frame Ledge Snipe
    state.bot.can_tech_now = False
    state.bot.is_grounded = True
    state.bot.x = 74.0
    state.opponent.x = 85.0
    state.opponent.is_on_ledge = True
    state.opponent.status_kind = STATUS_CLIFF_CATCH
    state.opponent.is_in_two_frame_window = True
    cmd_2f = shield.evaluate_override(state, FrameMacroExecutor(), two_frame_prob=1.0)
    assert cmd_2f is not None and cmd_2f.btn_a is True and cmd_2f.stick_y < -0.5
    assert "TWO-FRAME" in shield.last_triggered_reflex


def test_three_modes_and_online_habit_coaching() -> None:
    """Valide l'exécution bout-en-bout des 3 Modes (God, Human-Like 12-18f, Adaptive Coaching)."""
    pad = VirtualGamepadDriver(force_dry_run=True)
    env = SSBUGymEnv(acquisition_mode=AcquisitionMode.SIMULATOR, gamepad=pad, seed=21)
    agent = SSBURecurrentPPOAgent(env=env, n_steps=64, batch_size=32, n_epochs=2, device="cpu")
    orch = BehaviorOrchestrator(agent=agent, encoder=env.encoder, reward_engine=env.reward_engine)

    # Mode 1 : God Mode (latence 1 frame)
    orch.set_mode(BotBehaviorMode.GOD_MODE)
    s = env.source.reset(scenario="offstage_recovery")
    cmd1, _, t1 = orch.step_frame(s)
    assert t1.effective_delay_frames == 1
    assert isinstance(cmd1, ControllerCommand)

    # Mode 2 : Human-Like Mode (latence 12 à 18 frames)
    orch.set_mode(BotBehaviorMode.HUMAN_LIKE)
    orch.reset_match()
    cmd2, _, t2 = orch.step_frame(s)
    assert 12 <= t2.effective_delay_frames <= 18
    assert isinstance(cmd2, ControllerCommand)

    # Mode 3 : Adaptive Coaching (profiler détectant l'habitude de Roll-In + Online PPO)
    orch.set_mode(BotBehaviorMode.ADAPTIVE_COACHING)
    orch.reset_match()
    for i in range(8):
        s_roll = env.source.get_snapshot()
        s_roll.bot.x = 45.0
        s_roll.opponent.x = 55.0
        s_roll.opponent.status_kind = STATUS_ROLL if (i % 2 == 1) else 0
        orch.profiler.observe_frame(s_roll)

    dom_idx, dom_p, msg = orch.profiler.dominant_habit()
    assert dom_idx == 0  # Roll-In détecté !
    assert dom_p > 0.52
    assert "Roll" in msg

    # Vérifie le déclenchement d'une mise à jour Online RL rapide
    obs, _ = env.reset()
    loss = None
    for _ in range(40):
        act = agent.predict_action(obs, deterministic=False)
        next_obs, rew, term, trunc, _ = env.step(act)
        res = agent.record_online_transition(obs, act, rew, update_every=32)
        if res is not None:
            loss = res
        obs = next_obs if not (term or trunc) else env.reset()[0]

    assert loss is not None
    assert agent.online_updates_count >= 1

    # Mode 4 : Live Pro Training (1-frame + Online RL) & bascule à chaud vers God Mode sans reset
    orch.set_mode(BotBehaviorMode.LIVE_PRO_TRAINING)
    orch.reset_match()
    s_live = env.source.reset(scenario="standard")
    cmd4, _, t4 = orch.step_frame(s_live)
    assert t4.effective_delay_frames == 1
    assert isinstance(cmd4, ControllerCommand)

    orch.set_mode(BotBehaviorMode.GOD_MODE)
    cmd_hot, _, t_hot = orch.step_frame(s_live)
    assert t_hot.effective_delay_frames == 1
    assert isinstance(cmd_hot, ControllerCommand)

    env.set_self_play_opponent(agent.model, probability=1.0)
    obs_sp, _ = env.reset()
    next_obs_sp, _, _, _, _ = env.step(agent.predict_action(obs_sp))
    assert next_obs_sp.shape == (OBSERVATION_DIM,)

    # Vérification stricte de l'accélération GPU CUDA automatique dès qu'une carte NVIDIA est présente
    expected_dev = "cuda" if torch.cuda.is_available() else "cpu"
    assert resolve_torch_device("auto") == expected_dev
    gpu_agent = SSBURecurrentPPOAgent(env=env, n_steps=64, batch_size=32, n_epochs=2, device="auto")
    assert gpu_agent.model.policy.device.type == expected_dev
    env.close()


def test_pyqt6_gui_offscreen_smoke(tmp_path) -> None:
    """Vérifie l'instanciation complète de l'interface PyQt6, du Radar 60 Hz et de PyQtGraph."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from src.gui.main_window import SSBUAiMainWindow

    app = QApplication.instance() or QApplication([])
    win = SSBUAiMainWindow(project_root=tmp_path)
    snap = win.train_env.source.get_snapshot()
    win.radar_widget.update_state(snap, active_reflex="PERFECT PARRY (1f)")
    win.pad_visualizer.update_command(ControllerCommand(stick_x=0.8, btn_a=True))
    win.radar_widget.grab()
    win.pad_visualizer.grab()
    win.close()
    assert app is not None


def test_rtx_multi_generation_profiles_and_batched_self_play() -> None:
    """
    Valide le calibrage matériel automatique pour toutes les générations NVIDIA RTX
    (en priorité RTX 3050 Laptop Ampere 4 Go et RTX 5060 Laptop Blackwell 8 Go sm_120)
    ainsi que le Self-Play GPU vectorisé (`BatchedGPUSelfPlayVecEnv`).
    """
    # 1. Priorité #1 : NVIDIA GeForce RTX 3050 Laptop GPU (Ampere SM 8.6, 4.0 Go VRAM, 16 SMs)
    p_3050 = classify_rtx_profile_from_specs(
        gpu_name="NVIDIA GeForce RTX 3050 Laptop GPU",
        major=8,
        minor=6,
        vram_gb=4.0,
        sm_count=16,
        compiled_archs=["sm_75", "sm_86", "sm_90"],
        bf16_hw_ok=True,
    )
    assert p_3050.device_str == "cuda"
    assert "Ampere" in p_3050.architecture
    assert p_3050.supports_tf32 is True
    assert p_3050.amp_dtype == torch.bfloat16
    assert p_3050.vram_fraction_cap == pytest.approx(0.65)
    assert p_3050.recommended_league_envs == 32
    assert p_3050.recommended_batch_size == 1024

    # 2. Priorité #2 : NVIDIA GeForce RTX 5060 Laptop GPU (Blackwell SM 12.0, 8.0 Go GDDR7, cu128 sm_120)
    p_5060 = classify_rtx_profile_from_specs(
        gpu_name="NVIDIA GeForce RTX 5060 Laptop GPU",
        major=12,
        minor=0,
        vram_gb=8.0,
        sm_count=28,
        compiled_archs=["sm_75", "sm_86", "sm_89", "sm_90", "sm_120"],
        bf16_hw_ok=True,
    )
    assert p_5060.device_str == "cuda"
    assert "Blackwell" in p_5060.architecture
    assert p_5060.kernel_arch_compatible is True
    assert p_5060.supports_tf32 is True
    assert p_5060.amp_dtype == torch.bfloat16
    assert p_5060.recommended_league_envs == 64
    assert p_5060.recommended_batch_size == 2048

    # Sécurité Blackwell sur un vieux binaire sans sm_120 : bascule propre sans crash CUDA
    p_5060_old_bin = classify_rtx_profile_from_specs(
        gpu_name="NVIDIA GeForce RTX 5060 Laptop GPU",
        major=12,
        minor=0,
        vram_gb=8.0,
        sm_count=28,
        compiled_archs=["sm_75", "sm_86", "sm_90"],
        bf16_hw_ok=True,
    )
    assert p_5060_old_bin.kernel_arch_compatible is False
    assert p_5060_old_bin.device_str == "cpu"

    # 3. RTX 2060 Turing (SM 7.5, pas de TF32 ni BF16 natif -> FP16 Tensor Cores)
    p_2060 = classify_rtx_profile_from_specs(
        gpu_name="NVIDIA GeForce RTX 2060",
        major=7,
        minor=5,
        vram_gb=6.0,
        sm_count=30,
        compiled_archs=["sm_75", "sm_86"],
        bf16_hw_ok=False,
    )
    assert "Turing" in p_2060.architecture
    assert p_2060.supports_tf32 is False
    assert p_2060.amp_dtype == torch.float16

    # 4. Test de bout-en-bout du BatchedGPUSelfPlayVecEnv + Online RL Mixed Precision sur le GPU local
    live_prof = get_optimal_rtx_profile("auto")
    vec = BatchedGPUSelfPlayVecEnv(
        [lambda idx=i: SSBUGymEnv(acquisition_mode=AcquisitionMode.SIMULATOR, seed=500 + idx) for i in range(4)]
    )
    sp_agent = SSBURecurrentPPOAgent(env=vec, n_steps=32, batch_size=32, n_epochs=1, device="auto")
    vec.enable_batched_self_play(sp_agent.model, probability=1.0)
    obs = vec.reset()
    assert obs.shape == (4, OBSERVATION_DIM)
    acts = np.array([vec.action_space.sample() for _ in range(4)])
    next_obs, rews, dones, _ = vec.step(acts)
    assert next_obs.shape == (4, OBSERVATION_DIM)
    assert rews.shape == (4,)
    assert dones.shape == (4,)
    assert sp_agent.rtx_profile.device_str == live_prof.device_str
    vec.close()

