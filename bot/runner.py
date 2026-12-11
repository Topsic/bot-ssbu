"""
Boucle temps réel : lit une frame dans Ryujinx -> le cerveau décide -> la manette appuie.
Tourne dans un thread pour que l'interface reste fluide.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from .brain import Brain
from .difficulty import Difficulty
from .gamepad import NEUTRAL, VirtualGamepad


@dataclass
class Status:
    running: bool = False
    message: str = "Arrêté"
    fps: float = 0.0
    doing: str = ""
    bot_percent: float = 0.0
    opp_percent: float = 0.0
    opponent_habits: str = ""
    frames: int = field(default=0)


class BotRunner:
    def __init__(self, level: Difficulty, bot_index: int, gamepad: VirtualGamepad,
                 reader_factory: Optional[Callable[[int], object]] = None) -> None:
        self.brain = Brain(level)
        self.bot_index = bot_index
        self.gamepad = gamepad
        self.status = Status()
        self._reader_factory = reader_factory
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def set_level(self, level: Difficulty) -> None:
        self.brain.set_level(level)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="bot-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        self.gamepad.release()
        self.status.running = False
        self.status.message = "Arrêté"

    # ----------------------------------------------------------------
    def _make_reader(self):
        if self._reader_factory:
            return self._reader_factory(self.bot_index)
        from .ryujinx import RyujinxReader
        return RyujinxReader(self.bot_index)

    def _loop(self) -> None:
        st = self.status
        st.running = True
        try:
            reader = self._make_reader()
        except Exception as exc:
            st.message = f"Erreur : {exc}"
            st.running = False
            return

        last_fps_time = time.perf_counter()
        frames_since = 0
        idle_sent = False
        try:
            while not self._stop.is_set():
                if getattr(reader, "address", 1) is None:
                    st.message = "Recherche de Ryujinx et du plugin... (lance un combat)"
                    self.gamepad.release()
                    try:
                        if not reader.find_packet(progress=lambda m: setattr(st, "message", m)):
                            st.message = ("Plugin introuvable : vérifie que Ryujinx est lancé, que le "
                                          "mod skyline est coché et qu'un combat a commencé.")
                            self._stop.wait(2.0)
                            continue
                    except PermissionError as exc:
                        st.message = str(exc)
                        self._stop.wait(3.0)
                        continue
                    self.brain.reset()

                state = reader.wait_next_frame(timeout=0.25)
                if state is None:
                    if not idle_sent:
                        self.gamepad.send(NEUTRAL)
                        idle_sent = True
                    st.message = "En attente du jeu (pause / menu)"
                    continue
                idle_sent = False

                pad = self.brain.step(state)
                self.gamepad.send(pad)

                frames_since += 1
                st.frames += 1
                now = time.perf_counter()
                if now - last_fps_time >= 0.5:
                    st.fps = frames_since / (now - last_fps_time)
                    frames_since = 0
                    last_fps_time = now
                st.message = "En combat" if state.in_match else "Hors combat"
                st.doing = self.brain.doing
                st.bot_percent = state.bot.percent
                st.opp_percent = state.opp.percent
                st.opponent_habits = self.brain.profile.summary()
        except Exception as exc:  # on affiche l'erreur au lieu de planter en silence
            st.message = f"Erreur : {type(exc).__name__}: {exc}"
        finally:
            self.gamepad.release()
            try:
                reader.close()
            except Exception:
                pass
            st.running = False
