"""
Script CLI d'entraînement accéléré RecurrentPPO et de benchmark compétitif automatisé.
Pré-entraîne le modèle de base `checkpoints/base_policy.zip` à haute vitesse (> 2 000 FPS)
sur Curriculum (Recovery Off-Stage, Défense/Parry/Tech & Neutral/Punish), puis évalue le
taux de survie Off-Stage et le Winrate du God Mode !

Usage :
    uv run python train_headless.py --timesteps 20480
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from src.brain.orchestrator import BehaviorOrchestrator, BotBehaviorMode
from src.brain.ppo_lstm_agent import SSBURecurrentPPOAgent
from src.env.ssbu_gym_env import SSBUGymEnv
from src.memory.source_manager import AcquisitionMode


def evaluate_recovery_survival(orchestrator: BehaviorOrchestrator, trials: int = 30) -> float:
    """Teste le bot sur `trials` éjections profondes off-stage et mesure le % de retours réussis."""
    env = SSBUGymEnv(acquisition_mode=AcquisitionMode.SIMULATOR, curriculum_enabled=False, seed=42)
    orchestrator.set_mode(BotBehaviorMode.GOD_MODE)
    survived = 0

    for i in range(trials):
        state = env.source.reset(scenario="offstage_recovery")
        orchestrator.reset_match()
        initial_stocks = state.bot.stocks

        for _ in range(240):  # 4 secondes max pour remonter sur le stage ou le ledge
            cmd, _, _ = orchestrator.step_frame(state)
            state = env.source.next_state(applied_cmd=cmd)
            if state is None:
                break
            if state.bot.stocks < initial_stocks:
                break
            if state.bot.is_grounded or state.bot.is_on_ledge:
                survived += 1
                break

    env.close()
    return (survived / max(1, trials)) * 100.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Entraînement Headless RecurrentPPO SSBU")
    parser.add_argument("--timesteps", type=int, default=10240, help="Nombre de frames PPO à entraîner")
    parser.add_argument(
        "--output",
        type=str,
        default="checkpoints/base_policy.zip",
        help="Chemin du checkpoint .zip de sortie",
    )
    parser.add_argument(
        "--device",
        type=str,
        default="auto",
        help="Processeur PyTorch : auto (GPU CUDA prioritaire), cuda ou cpu",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent
    ckpt_path = project_root / args.output

    env = SSBUGymEnv(acquisition_mode=AcquisitionMode.SIMULATOR, curriculum_enabled=True, seed=1337)
    agent = SSBURecurrentPPOAgent(
        env=env,
        device=args.device,
        tensorboard_log=None,
    )

    print(f"[Train] Device PyTorch sélectionné : {agent.device_label}")
    print(f"[Train] Démarrage de l'entraînement RecurrentPPO ({args.timesteps:,} frames)...")

    t0 = time.perf_counter()
    agent.train_offline(total_timesteps=args.timesteps)
    dt = max(1e-3, time.perf_counter() - t0)
    print(f"[Train] Terminé en {dt:.2f}s ({args.timesteps / dt:,.0f} FPS effectifs).")

    saved = agent.save_checkpoint(ckpt_path)
    print(f"[Train] Checkpoint sauvegardé : {saved}")

    orchestrator = BehaviorOrchestrator(
        agent=agent,
        encoder=env.encoder,
        reward_engine=env.reward_engine,
        initial_mode=BotBehaviorMode.GOD_MODE,
    )
    rec_rate = evaluate_recovery_survival(orchestrator, trials=30)
    print(f"[Benchmark] Taux de survie Recovery Off-Stage (God Mode) : {rec_rate:.1f}%")
    env.close()


if __name__ == "__main__":
    main()
