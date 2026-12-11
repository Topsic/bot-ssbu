"""
Pipeline d'Entraînement Compétitif 4-Phases + Ligue Self-Play Neuronal (RecurrentPPO LSTM).
Transforme le modèle de base en un bot redoutable grâce à :
- 8 arènes parallèles vectorisées (`DummyVecEnv`) pour un apprentissage batché rapide et stable.
- Phase 1 : Survie Off-Stage, Sweetspot Ledge & Wall-Techs face aux Edgeguarders.
- Phase 2 : Bouclier, Perfect Parry, Spot-Dodge & Punitions Out-of-Shield face aux Rushdowns.
- Phase 3 : Micro-Spacing, Grabs anti-Shield-Campers, Combos aériens Fast-Fall & Two-Frame.
- Phase 4 : Ligue Self-Play (le bot affronte ses propres clones neuronaux + les 5 archétypes).

Usage :
    .venv\\Scripts\\python.exe train_pro_league.py --preset pro
    .venv\\Scripts\\python.exe train_pro_league.py --preset overnight
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Callable, Dict, Tuple

import torch
from sb3_contrib import RecurrentPPO
from stable_baselines3.common.vec_env import DummyVecEnv

from src.brain.orchestrator import BehaviorOrchestrator, BotBehaviorMode
from src.brain.ppo_lstm_agent import SSBURecurrentPPOAgent
from src.brain.rtx_gpu_optimizer import get_optimal_rtx_profile
from src.env.ssbu_gym_env import BatchedGPUSelfPlayVecEnv, SSBUGymEnv
from src.memory.source_manager import AcquisitionMode

ARCHETYPES = ("aggressive", "shield_camper", "edgeguarder", "habit_roller", "balanced")

PRESET_SCHEDULES: Dict[str, Tuple[int, int, int, int]] = {
    "quick": (8_192, 8_192, 8_192, 8_192),              # 32 768 frames (~15s sur RTX 3050, ~6s sur RTX 5060)
    "pro": (16_384, 24_576, 24_576, 24_576),            # 90 112 frames (~40s sur RTX 3050, ~18s sur RTX 5060)
    "elite": (49_152, 65_536, 81_920, 98_304),          # 294 912 frames (~2m sur RTX 3050, ~55s sur RTX 5060)
    "overnight": (163_840, 245_760, 327_680, 491_520),  # 1 228 800 frames (~8m sur RTX 3050, ~3.5m sur RTX 5060)
}


def make_arena_fn(rank: int, base_seed: int = 2026) -> Callable[[], SSBUGymEnv]:
    style = ARCHETYPES[rank % len(ARCHETYPES)]

    def _init() -> SSBUGymEnv:
        return SSBUGymEnv(
            acquisition_mode=AcquisitionMode.SIMULATOR,
            max_episode_frames=2400,
            curriculum_enabled=True,
            opponent_style="mixed_league" if rank >= len(ARCHETYPES) else style,
            seed=base_seed + rank * 97,
        )

    return _init


def benchmark_god_mode(
    ckpt_path: Path, matches_per_style: int = 4, device: str = "auto"
) -> Dict[str, float]:
    """Évalue le Winrate, le ratio de dégâts et la survie Off-Stage du God Mode contre les 5 styles."""
    eval_env = SSBUGymEnv(acquisition_mode=AcquisitionMode.SIMULATOR, curriculum_enabled=False, seed=777)
    agent = SSBURecurrentPPOAgent(env=eval_env, device=device)
    if ckpt_path.exists():
        agent.load_checkpoint(ckpt_path)

    orch = BehaviorOrchestrator(
        agent=agent,
        encoder=eval_env.encoder,
        reward_engine=eval_env.reward_engine,
        initial_mode=BotBehaviorMode.GOD_MODE,
    )

    wins = 0
    total_matches = 0
    total_dmg_dealt = 0.0
    total_dmg_taken = 0.0

    for style in ARCHETYPES:
        eval_env.source.simulator.opponent_style = style
        for m in range(matches_per_style):
            state = eval_env.source.reset(scenario="standard")
            orch.reset_match()
            prev_bot_pct, prev_opp_pct = 0.0, 0.0
            prev_bot_stocks, prev_opp_stocks = state.bot.stocks, state.opponent.stocks

            for _ in range(1800):  # Match rapide 30s (ou KO 3 stocks)
                cmd, _, _ = orch.step_frame(state)
                state = eval_env.source.next_state(applied_cmd=cmd)
                if state is None:
                    break

                if state.opponent.stocks == prev_opp_stocks:
                    total_dmg_dealt += max(0.0, state.opponent.percent - prev_opp_pct)
                if state.bot.stocks == prev_bot_stocks:
                    total_dmg_taken += max(0.0, state.bot.percent - prev_bot_pct)

                prev_bot_pct, prev_opp_pct = state.bot.percent, state.opponent.percent
                prev_bot_stocks, prev_opp_stocks = state.bot.stocks, state.opponent.stocks

                if state.bot.stocks <= 0 or state.opponent.stocks <= 0:
                    break

            total_matches += 1
            # Victoire aux stocks ou à l'avantage de % au timeout
            bot_won = (state.bot.stocks > state.opponent.stocks) or (
                state.bot.stocks == state.opponent.stocks and state.bot.percent <= state.opponent.percent
            )
            if bot_won:
                wins += 1

    # Benchmark dédié Recovery Off-Stage (25 éjections profondes)
    rec_survived = 0
    rec_trials = 25
    eval_env.source.simulator.opponent_style = "edgeguarder"
    for _ in range(rec_trials):
        state = eval_env.source.reset(scenario="offstage_recovery")
        orch.reset_match()
        init_s = state.bot.stocks
        for _ in range(240):
            cmd, _, _ = orch.step_frame(state)
            state = eval_env.source.next_state(applied_cmd=cmd)
            if state is None or state.bot.stocks < init_s:
                break
            if state.bot.is_grounded or state.bot.is_on_ledge:
                rec_survived += 1
                break

    eval_env.close()
    return {
        "winrate_pct": (wins / max(1, total_matches)) * 100.0,
        "damage_ratio": total_dmg_dealt / max(1.0, total_dmg_taken),
        "recovery_pct": (rec_survived / rec_trials) * 100.0,
    }


def set_vec_curriculum(vec_env: DummyVecEnv, off_p: float, def_p: float) -> None:
    for env in vec_env.envs:
        if isinstance(env, SSBUGymEnv):
            env.set_curriculum_distribution(offstage_prob=off_p, defense_prob=def_p)


def set_vec_lr(model: RecurrentPPO, new_lr: float) -> None:
    model.learning_rate = new_lr
    for pg in model.policy.optimizer.param_groups:
        pg["lr"] = new_lr


def main() -> None:
    parser = argparse.ArgumentParser(description="Ligue d'Entraînement Compétitive 4-Phases SSBU")
    parser.add_argument(
        "--preset",
        choices=list(PRESET_SCHEDULES.keys()),
        default="pro",
        help="Intensité : quick (~1m), pro (~3m), elite (~12m), overnight (~1h+)",
    )
    parser.add_argument(
        "--n-envs",
        type=int,
        default=0,
        help="Nombre d'arènes parallèles (0 = auto-calibré selon RTX 3050=32 / RTX 5060=64)",
    )
    parser.add_argument(
        "--device",
        type=str,
        default="auto",
        help="Processeur PyTorch : auto (GPU RTX CUDA prioritaire), cuda ou cpu",
    )
    args = parser.parse_args()

    rtx = get_optimal_rtx_profile(args.device)
    device_str = rtx.device_str
    device_label = rtx.short_label
    n_envs = args.n_envs if args.n_envs > 0 else rtx.recommended_league_envs
    n_steps = rtx.recommended_n_steps
    batch_size = min(rtx.recommended_batch_size, n_envs * n_steps)

    p1_steps, p2_steps, p3_steps, p4_steps = PRESET_SCHEDULES[args.preset]
    total_planned = p1_steps + p2_steps + p3_steps + p4_steps

    root = Path(__file__).resolve().parent
    ckpt_dir = root / "checkpoints"
    league_dir = ckpt_dir / "league_pool"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    league_dir.mkdir(parents=True, exist_ok=True)
    main_ckpt = ckpt_dir / "base_policy.zip"

    print("======================================================================", flush=True)
    print(f"  LIGUE D'ENTRAÎNEMENT PRO SSBU — PRESET '{args.preset.upper()}' ({total_planned:,} frames)", flush=True)
    print(f"  GPU / IA : {device_label}", flush=True)
    print(f"  Profil RTX : {rtx.diagnostic_note}", flush=True)
    print(f"  Arènes parallèles : {n_envs} | n_steps : {n_steps} | Batch Tensor Cores : {batch_size}", flush=True)
    print("======================================================================", flush=True)

    if main_ckpt.exists():
        before = benchmark_god_mode(main_ckpt, matches_per_style=3, device=device_str)
        print(
            f"[Score Avant] Winrate: {before['winrate_pct']:.1f}% | "
            f"Ratio Dégâts: {before['damage_ratio']:.2f}x | "
            f"Recovery vs Edgeguarder: {before['recovery_pct']:.1f}%",
            flush=True,
        )

    vec_env = BatchedGPUSelfPlayVecEnv([make_arena_fn(i) for i in range(n_envs)])

    policy_kwargs = {
        "lstm_hidden_size": 256,
        "n_lstm_layers": 1,
        "shared_lstm": False,
        "enable_critic_lstm": True,
        "net_arch": dict(pi=[256, 256], vf=[256, 256]),
        "ortho_init": True,
    }

    if main_ckpt.exists():
        print(f"[Init] Reprise et perfectionnement sur {device_label} : {main_ckpt.name}", flush=True)
        model = RecurrentPPO.load(
            str(main_ckpt),
            env=vec_env,
            device=device_str,
            custom_objects={"n_steps": n_steps, "batch_size": batch_size, "n_epochs": 4},
        )
    else:
        print(f"[Init] Création d'un nouveau réseau RecurrentPPO (LSTM 256) sur {device_label}...", flush=True)
        model = RecurrentPPO(
            policy="MlpLstmPolicy",
            env=vec_env,
            learning_rate=3.0e-4,
            n_steps=n_steps,
            batch_size=batch_size,
            n_epochs=4,
            gamma=0.993,
            gae_lambda=0.95,
            clip_range=0.2,
            ent_coef=0.012,
            policy_kwargs=policy_kwargs,
            device=device_str,
            verbose=0,
        )

    t_global = time.perf_counter()

    # --- PHASE 1 : RECOVERY, LEDGE SWEETSPOT & WALL-TECH ---
    print(f"\n[Phase 1/4] Survie Off-Stage, Ledge Sweetspot & Wall-Tech ({p1_steps:,} frames)...", flush=True)
    t0 = time.perf_counter()
    set_vec_curriculum(vec_env, off_p=0.55, def_p=0.15)
    set_vec_lr(model, 3.0e-4)
    model.learn(total_timesteps=p1_steps, reset_num_timesteps=False)
    print(f"            -> Terminé en {time.perf_counter() - t0:.1f}s ({p1_steps / max(1e-3, time.perf_counter() - t0):,.0f} FPS)", flush=True)

    # --- PHASE 2 : DÉFENSE, PERFECT PARRY & OUT-OF-SHIELD ---
    print(f"[Phase 2/4] Bouclier, Perfect Parry, Techs & Out-of-Shield ({p2_steps:,} frames)...", flush=True)
    t0 = time.perf_counter()
    set_vec_curriculum(vec_env, off_p=0.20, def_p=0.45)
    set_vec_lr(model, 2.4e-4)
    model.learn(total_timesteps=p2_steps, reset_num_timesteps=False)
    print(f"            -> Terminé en {time.perf_counter() - t0:.1f}s ({p2_steps / max(1e-3, time.perf_counter() - t0):,.0f} FPS)", flush=True)

    # --- PHASE 3 : NEUTRAL, MICRO-SPACING, GRABS ANTI-SHIELD & COMBOS AÉRIENS ---
    print(f"[Phase 3/4] Neutral, Micro-Spacing, Grabs & Combos Fast-Fall ({p3_steps:,} frames)...", flush=True)
    t0 = time.perf_counter()
    set_vec_curriculum(vec_env, off_p=0.15, def_p=0.15)
    set_vec_lr(model, 1.8e-4)
    model.learn(total_timesteps=p3_steps, reset_num_timesteps=False)
    print(f"            -> Terminé en {time.perf_counter() - t0:.1f}s ({p3_steps / max(1e-3, time.perf_counter() - t0):,.0f} FPS)", flush=True)

    # Sauvegarde d'un clone dans le pool Self-Play
    clone_path = league_dir / "self_play_clone.zip"
    model.save(str(clone_path))

    # --- PHASE 4 : LIGUE SELF-PLAY NEURONAL BATCHÉE SUR GPU (CLONE + 5 ARCHÉTYPES) ---
    print(f"[Phase 4/4] Ligue Self-Play Neuronal GPU Batchée contre Clone + 5 Styles ({p4_steps:,} frames)...", flush=True)
    t0 = time.perf_counter()
    frozen_clone = RecurrentPPO.load(str(clone_path), device=device_str)
    set_vec_curriculum(vec_env, off_p=0.15, def_p=0.15)
    vec_env.enable_batched_self_play(frozen_clone, probability=0.45)

    set_vec_lr(model, 1.2e-4)
    model.learn(total_timesteps=p4_steps, reset_num_timesteps=False)
    print(f"            -> Terminé en {time.perf_counter() - t0:.1f}s ({p4_steps / max(1e-3, time.perf_counter() - t0):,.0f} FPS)", flush=True)

    # Sauvegarde du Champion final
    model.save(str(main_ckpt))
    vec_env.close()

    total_dt = max(1e-3, time.perf_counter() - t_global)
    vram_info = ""
    if device_str.startswith("cuda") and torch.cuda.is_available():
        peak_mb = torch.cuda.max_memory_allocated() / (1024 * 1024)
        vram_info = f" | Pic VRAM GPU : {peak_mb:.1f} Mo"
    print(
        f"\n[SUCCÈS] Entraînement GPU/IA terminé en {total_dt:.1f}s "
        f"({total_planned / total_dt:,.0f} FPS moyens{vram_info}).",
        flush=True,
    )
    print(f"[SUCCÈS] Champion sauvegardé dans : {main_ckpt}", flush=True)

    after = benchmark_god_mode(main_ckpt, matches_per_style=4, device=device_str)
    print("======================================================================", flush=True)
    print(
        f"[Score Champion] Winrate vs 5 Styles : {after['winrate_pct']:.1f}% | "
        f"Ratio Dégâts (Infligés/Subis) : {after['damage_ratio']:.2f}x | "
        f"Survie Recovery vs Edgeguarder : {after['recovery_pct']:.1f}%",
        flush=True,
    )
    print("======================================================================", flush=True)


if __name__ == "__main__":
    main()
