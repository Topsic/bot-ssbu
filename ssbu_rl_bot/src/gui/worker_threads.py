"""
Threads QThread non-bloquants pour l'interface PyQt6 :
1. `RealtimeBotWorker` : Boucle déterministe à 60.00 FPS (Ryujinx RAM Live ou Simulateur 60 Hz)
   exécutant l'orchestrateur des 3 Modes et pilotant `VirtualGamepadDriver`.
2. `OfflineTrainingWorker` : Entraînement intensif GPU CUDA de `RecurrentPPO` (> 3 000 FPS)
   avec remontée télémétrique en direct vers les graphiques PyQtGraph.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QThread, pyqtSignal
from stable_baselines3.common.callbacks import BaseCallback

from ..brain.orchestrator import BehaviorOrchestrator, BotBehaviorMode
from ..brain.ppo_lstm_agent import SSBURecurrentPPOAgent
from ..controller.vgamepad_driver import VirtualGamepadDriver
from ..env.ssbu_gym_env import SSBUGymEnv
from ..memory.source_manager import AcquisitionMode, MemorySourceManager


class _GuiTrainingCallback(BaseCallback):
    """Callback Stable-Baselines3 émettant la progression vers l'UI PyQt6 sans blocage."""

    def __init__(self, worker: "OfflineTrainingWorker", total_steps: int) -> None:
        super().__init__(verbose=0)
        self.worker = worker
        self.total_steps = max(1, total_steps)
        self.t_start = time.perf_counter()
        self._recent_ep_rewards: list[float] = []

    def _on_step(self) -> bool:
        if self.worker.stop_requested:
            return False

        infos = self.locals.get("infos", [])
        for info in infos:
            if "episode_summary" in info:
                self._recent_ep_rewards.append(float(info["episode_summary"]["total_reward"]))
                if len(self._recent_ep_rewards) > 25:
                    self._recent_ep_rewards.pop(0)

        if self.num_timesteps % 256 == 0:
            elapsed = max(1e-3, time.perf_counter() - self.t_start)
            fps = self.num_timesteps / elapsed
            mean_rew = (
                sum(self._recent_ep_rewards) / len(self._recent_ep_rewards)
                if self._recent_ep_rewards
                else 0.0
            )
            pct = min(100, int((self.num_timesteps / self.total_steps) * 100))
            self.worker.progress_signal.emit(self.num_timesteps, pct, fps, mean_rew)

        return True


class OfflineTrainingWorker(QThread):
    """Exécute l'apprentissage PPO/LSTM en arrière-plan et sauvegarde le modèle .zip."""

    progress_signal = pyqtSignal(int, int, float, float)  # steps, pct, fps, mean_reward
    finished_signal = pyqtSignal(str, bool)               # message, success

    def __init__(
        self,
        agent: SSBURecurrentPPOAgent,
        total_timesteps: int,
        checkpoint_path: Path,
    ) -> None:
        super().__init__()
        self.agent = agent
        self.total_timesteps = total_timesteps
        self.checkpoint_path = checkpoint_path
        self.stop_requested: bool = False

    def request_stop(self) -> None:
        self.stop_requested = True

    def run(self) -> None:
        try:
            cb = _GuiTrainingCallback(self, self.total_timesteps)
            self.agent.train_offline(total_timesteps=self.total_timesteps, callback=cb)
            saved = self.agent.save_checkpoint(self.checkpoint_path)
            self.finished_signal.emit(f"Modèle entraîné et sauvegardé : {saved.name}", True)
        except Exception as exc:
            self.finished_signal.emit(f"Erreur d'entraînement : {exc}", False)


class RealtimeBotWorker(QThread):
    """Boucle temps réel à 60.00 Hz reliant MemorySourceManager -> Orchestrator -> vgamepad."""

    telemetry_signal = pyqtSignal(object, object, object, object)
    status_signal = pyqtSignal(str)

    def __init__(
        self,
        source: MemorySourceManager,
        orchestrator: BehaviorOrchestrator,
        gamepad: VirtualGamepadDriver,
    ) -> None:
        super().__init__()
        self.source = source
        self.orchestrator = orchestrator
        self.gamepad = gamepad
        self.running: bool = False

    def stop(self) -> None:
        self.running = False

    def run(self) -> None:
        self.running = True
        self.orchestrator.reset_match()

        if self.source.mode == AcquisitionMode.RYUJINX_LIVE and not self.source.is_connected_live:
            ok = self.source.connect()
            self.status_signal.emit(self.source.status_message)
            if not ok:
                self.running = False
                return
        elif self.source.mode == AcquisitionMode.SIMULATOR:
            self.source.reset(scenario="standard")
            self.status_signal.emit("Match temps réel 60 FPS démarré sur le Simulateur SSBU.")

        frame_duration = 1.0 / 60.0
        last_cmd = None
        ui_emit_counter = 0

        try:
            while self.running:
                t0 = time.perf_counter()
                state = self.source.next_state(applied_cmd=last_cmd, timeout_sec=0.1)

                if state is None:
                    continue

                # Auto-reset d'un match terminé en mode Simulateur visuel
                if (
                    self.source.mode == AcquisitionMode.SIMULATOR
                    and (state.bot.stocks <= 0 or state.opponent.stocks <= 0)
                ):
                    time.sleep(0.6)
                    state = self.source.reset(scenario="standard")
                    self.orchestrator.reset_match()

                cmd, _, mode_telem = self.orchestrator.step_frame(state)
                last_cmd = cmd

                # Envoi matériel vgamepad vers Ryujinx
                self.gamepad.send(cmd)

                # Émission vers le radar PyQt6 à 30 Hz (fluide et ultra-léger sur le thread UI)
                ui_emit_counter += 1
                if ui_emit_counter % 2 == 0:
                    probs = self.orchestrator.profiler.get_probabilities()
                    self.telemetry_signal.emit(state, cmd, mode_telem, probs)

                # Cadencement exact à 60.00 FPS en mode Simulateur (en mode Live, Ryujinx cadence via frame_count)
                if self.source.mode == AcquisitionMode.SIMULATOR:
                    elapsed = time.perf_counter() - t0
                    rem = frame_duration - elapsed
                    if rem > 0:
                        time.sleep(rem)
        finally:
            self.gamepad.release_all()
            self.status_signal.emit("Bot arrêté — sticks et boutons relâchés.")
