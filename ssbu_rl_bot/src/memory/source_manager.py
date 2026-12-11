"""
Gestionnaire unifié de source mémoire :
- RYUJINX_LIVE : Lecture RAM Pymem à 60 FPS sur le processus Ryujinx.exe.
- SIMULATOR    : Simulateur physique SSBU (60 FPS visuel ou > 5 000 FPS entraînement PPO).
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from .ryujinx_reader import GameStateSnapshot, RyujinxMemoryReader
from .simulator_backend import ControllerCommand, SSBUSimulatorBackend


class AcquisitionMode(str, Enum):
    RYUJINX_LIVE = "ryujinx_live"
    SIMULATOR = "simulator"


class MemorySourceManager:
    """Façade unique d'acquisition d'état à 60 FPS consommée par Gymnasium et la GUI."""

    def __init__(
        self,
        mode: AcquisitionMode = AcquisitionMode.RYUJINX_LIVE,
        bot_player_index: int = 0,
        opponent_style: str = "habit_roller",
    ) -> None:
        self.mode = mode
        self.bot_player_index = bot_player_index
        self.ryujinx = RyujinxMemoryReader(bot_player_index=bot_player_index)
        self.simulator = SSBUSimulatorBackend(
            bot_player_index=bot_player_index, opponent_style=opponent_style
        )
        self.is_connected_live: bool = False
        self.status_message: str = "Non initialisé"

    def connect(self) -> bool:
        """Tente l'attachement RAM à Ryujinx ou initialise le simulateur."""
        if self.mode == AcquisitionMode.SIMULATOR:
            self.is_connected_live = False
            self.status_message = "Simulateur Physique SSBU 60 FPS actif"
            return True

        if not self.ryujinx.connect():
            self.is_connected_live = False
            self.status_message = "Ryujinx.exe introuvable (lancez l'émulateur)"
            return False

        self.ryujinx.detect_hostmapped_dram_base()
        beacon = self.ryujinx.locate_telemetry_beacon()
        if beacon is not None:
            self.is_connected_live = True
            self.status_message = f"Connecté à Ryujinx RAM (Beacon 0x{beacon:016X})"
            return True

        self.is_connected_live = False
        self.status_message = (
            f"Attaché à Ryujinx (PID {self.ryujinx.pm.process_id if self.ryujinx.pm else '?'}) "
            "- En attente du struct SSBUAI_V en match"
        )
        return False

    def next_state(
        self,
        applied_cmd: Optional[ControllerCommand] = None,
        opp_cmd: Optional[ControllerCommand] = None,
        timeout_sec: float = 0.2,
    ) -> Optional[GameStateSnapshot]:
        """Récupère la frame suivante (attend le prochain frame_count en live, ou avance le sim)."""
        if self.mode == AcquisitionMode.RYUJINX_LIVE:
            return self.ryujinx.wait_next_frame(timeout_sec=timeout_sec)
        cmd = applied_cmd if applied_cmd is not None else ControllerCommand()
        return self.simulator.step_frame(bot_cmd=cmd, opp_cmd=opp_cmd)

    def reset(self, scenario: str = "standard") -> GameStateSnapshot:
        if self.mode == AcquisitionMode.SIMULATOR:
            return self.simulator.reset_match(scenario=scenario)
        snap = self.ryujinx.wait_next_frame(timeout_sec=1.0)
        if snap is None:
            raise RuntimeError("Impossible de lire une frame initiale depuis Ryujinx.")
        return snap

    def get_snapshot(self) -> GameStateSnapshot:
        """Retourne un instantané immédiat sans avancer la simulation."""
        if self.mode == AcquisitionMode.SIMULATOR:
            return self.simulator.get_snapshot()
        return self.ryujinx.read_snapshot()

    def close(self) -> None:
        self.ryujinx.close()
