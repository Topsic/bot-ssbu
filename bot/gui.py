"""Fenêtre de contrôle du bot (tkinter, inclus avec Python : rien à installer)."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import ttk

from .difficulty import DEFAULT_LEVEL, LEVELS, get_level
from .gamepad import NEUTRAL, Pad, VirtualGamepad
from .runner import BotRunner

LEVEL_BY_LABEL = {lv.label: lv for lv in LEVELS.values()}


class App:
    def __init__(self, root: tk.Tk, level: str = DEFAULT_LEVEL, slot: int = 2,
                 layout: str = "nintendo") -> None:
        self.root = root
        root.title("Bot SSBU - Ryujinx")
        root.resizable(False, False)
        self.gamepad = VirtualGamepad(layout)
        self.runner: BotRunner | None = None

        frm = ttk.Frame(root, padding=12)
        frm.grid()

        ttk.Label(frm, text="Bot Smash Bros. Ultimate", font=("Segoe UI", 14, "bold")).grid(
            columnspan=2, pady=(0, 8))

        ttk.Label(frm, text="Difficulté :").grid(row=1, column=0, sticky="w")
        self.level_var = tk.StringVar(value=get_level(level).label)
        level_box = ttk.Combobox(frm, textvariable=self.level_var, state="readonly", width=26,
                                 values=[lv.label for lv in LEVELS.values()])
        level_box.grid(row=1, column=1, sticky="w", pady=2)
        level_box.bind("<<ComboboxSelected>>", self._on_level)

        ttk.Label(frm, text="Le bot joue en :").grid(row=2, column=0, sticky="w")
        self.slot_var = tk.StringVar(value=f"Joueur {slot}")
        ttk.Combobox(frm, textvariable=self.slot_var, state="readonly", width=26,
                     values=["Joueur 1", "Joueur 2"]).grid(row=2, column=1, sticky="w", pady=2)

        ttk.Label(frm, text="Boutons :").grid(row=3, column=0, sticky="w")
        self.layout_var = tk.StringVar(value=layout)
        layout_box = ttk.Combobox(frm, textvariable=self.layout_var, state="readonly", width=26,
                                  values=["nintendo", "xbox"])
        layout_box.grid(row=3, column=1, sticky="w", pady=2)
        layout_box.bind("<<ComboboxSelected>>",
                        lambda _e: setattr(self.gamepad, "layout", self.layout_var.get()))

        buttons = ttk.Frame(frm)
        buttons.grid(row=4, columnspan=2, pady=8)
        self.start_btn = ttk.Button(buttons, text="▶ Démarrer", command=self.start)
        self.start_btn.grid(row=0, column=0, padx=4)
        ttk.Button(buttons, text="■ Arrêter", command=self.stop).grid(row=0, column=1, padx=4)

        menu = ttk.LabelFrame(frm, text="Manette du bot dans les menus", padding=6)
        menu.grid(row=5, columnspan=2, sticky="we")
        ttk.Button(menu, text="Rejoindre (L+R)", command=self._join).grid(row=0, column=0, columnspan=2)
        for col, (txt, lx, ly) in enumerate([("◀", -1, 0), ("▲", 0, 1), ("▼", 0, -1), ("▶", 1, 0)]):
            ttk.Button(menu, text=txt, width=3,
                       command=lambda x=lx, y=ly: self._pulse(Pad(lx=x, ly=y), 0.12)).grid(
                row=1, column=col, padx=1, pady=2)
        ttk.Button(menu, text="A", width=3, command=lambda: self._pulse(Pad(a=True))).grid(row=0, column=2)
        ttk.Button(menu, text="B", width=3, command=lambda: self._pulse(Pad(b=True))).grid(row=0, column=3)

        self.info = tk.StringVar()
        ttk.Label(frm, textvariable=self.info, justify="left", width=52).grid(
            row=6, columnspan=2, sticky="w", pady=(8, 0))

        root.protocol("WM_DELETE_WINDOW", self._close)
        self._refresh()

    # ---------------------------------------------------------------
    def _level(self):
        return LEVEL_BY_LABEL[self.level_var.get()]

    def _on_level(self, _event=None) -> None:
        if self.runner:
            self.runner.set_level(self._level())

    def start(self) -> None:
        if self.runner and self.runner.status.running:
            return
        slot = 0 if self.slot_var.get().endswith("1") else 1
        self.gamepad.layout = self.layout_var.get()
        self.runner = BotRunner(self._level(), slot, self.gamepad)
        self.runner.start()

    def stop(self) -> None:
        if self.runner:
            self.runner.stop()

    def _pulse(self, pad: Pad, duration: float = 0.08) -> None:
        if self.runner and self.runner.status.running:
            return  # pendant un combat, c'est le bot qui tient la manette

        def run() -> None:
            self.gamepad.send(pad)
            time.sleep(duration)
            self.gamepad.send(NEUTRAL)

        threading.Thread(target=run, daemon=True).start()

    def _join(self) -> None:
        def run() -> None:
            self.gamepad.press_raw("LEFT_SHOULDER", "RIGHT_SHOULDER")
            time.sleep(0.15)
            self.gamepad.release()

        threading.Thread(target=run, daemon=True).start()

    def _refresh(self) -> None:
        lines = [f"Manette : {self.gamepad.message}"]
        if self.runner:
            st = self.runner.status
            lines.append(f"État : {st.message}")
            if st.running:
                lines.append(f"Vitesse : {st.fps:4.1f} images/s")
                lines.append(f"Action : {st.doing}")
                lines.append(f"Dégâts : bot {st.bot_percent:.0f}%  |  toi {st.opp_percent:.0f}%")
                lines.append(f"Tes habitudes : {st.opponent_habits}")
        else:
            lines.append("État : arrêté")
        self.info.set("\n".join(lines))
        self.root.after(200, self._refresh)

    def _close(self) -> None:
        self.stop()
        self.gamepad.release()
        self.root.destroy()


def run_gui(level: str = DEFAULT_LEVEL, slot: int = 2, layout: str = "nintendo") -> None:
    root = tk.Tk()
    App(root, level, slot, layout)
    root.mainloop()
