"""Fenêtre de contrôle du bot (CustomTkinter) + overlay par-dessus le jeu."""

from __future__ import annotations

import os
import queue
import threading
import time
from typing import Dict, List

import customtkinter as ctk

from .brain import DRILLS, STYLE_LABELS
from .checks import fix, run_checks
from .difficulty import LEVELS
from .gamepad import NEUTRAL, Pad, VirtualGamepad
from .hotkeys import HELP, GlobalHotkeys
from .paths import ERRORS_FILE, MENUS_FILE, REPORTS_DIR, log_error, show_error, user_dir
from .runner import BotRunner
from .settings import MODES, Settings

GREEN, RED, ORANGE, GREY = "#2ecc71", "#e74c3c", "#f39c12", "#7f8c8d"


def _inverse(d: Dict) -> Dict:
    return {v: k for k, v in d.items()}


class Overlay(ctk.CTkToplevel):
    """Barre de contrôle par-dessus le jeu : état + démarrer/arrêter + mode + intouchable.
    S'ouvre / se ferme avec Ctrl+Maj+O, se déplace en la faisant glisser."""

    def __init__(self, app: "App") -> None:
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.9)
        self.configure(fg_color="#111111")
        self.geometry(f"+{self.winfo_screenwidth() // 2 - 330}+8")
        bar = ctk.CTkFrame(self, fg_color="#111111", corner_radius=10)
        bar.pack(padx=4, pady=4)
        self.run_btn = ctk.CTkButton(bar, text="▶", width=44, height=32, font=("Segoe UI", 16, "bold"),
                                     fg_color=GREEN, hover_color="#27ae60", command=app._toggle_run)
        self.run_btn.pack(side="left", padx=(4, 2))
        self.mode_btn = ctk.CTkButton(bar, text="", width=120, height=32, command=app._cycle_mode)
        self.mode_btn.pack(side="left", padx=2)
        self.ghost_btn = ctk.CTkButton(bar, text="Intouchable", width=96, height=32,
                                       command=lambda: app._set("intangible", not app.settings.intangible))
        self.ghost_btn.pack(side="left", padx=2)
        self.label = ctk.CTkLabel(bar, text="", font=("Segoe UI", 14, "bold"), padx=10)
        self.label.pack(side="left")
        ctk.CTkButton(bar, text="✕", width=28, height=32, fg_color="#333333",
                      command=app._toggle_overlay).pack(side="left", padx=(2, 4))
        for w in (bar, self.label):
            w.bind("<ButtonPress-1>", self._grab)
            w.bind("<B1-Motion>", self._drag)
        self._off = (0, 0)

    def _grab(self, e) -> None:
        self._off = (e.x, e.y)

    def _drag(self, e) -> None:
        self.geometry(f"+{e.x_root - self._off[0]}+{e.y_root - self._off[1]}")

    def show(self, text: str, running: bool, mode: str, ghost: bool) -> None:
        set_if_changed(self.label, text=text)
        set_if_changed(self.run_btn, text="■" if running else "▶", fg_color=RED if running else GREEN,
                       hover_color="#c0392b" if running else "#27ae60")
        set_if_changed(self.mode_btn, text=mode)
        set_if_changed(self.ghost_btn, fg_color=GREEN if ghost else "#333333")


def set_if_changed(widget, **kw) -> None:
    """Ne reconfigure un widget que si quelque chose a changé.

    Chaque configure() de CustomTkinter redessine le widget en entier : le faire 10 fois par seconde
    sur des boutons qui n'ont pas changé suffisait à faire ramer (voire figer) la fenêtre."""
    last = getattr(widget, "_last_cfg", None)
    if last == kw:
        return
    widget.configure(**kw)
    widget._last_cfg = kw


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        try:
            from ._build import VERSION
        except ImportError:
            VERSION = "dev"
        self.title(f"Bot SSBU - Ryujinx  (version {VERSION})")
        self.geometry("600x700")
        self.minsize(560, 640)

        self.settings = Settings.load()
        self.gamepad = VirtualGamepad(self.settings.layout)
        self.runner = BotRunner(self.settings, self.gamepad, on_report=self._report_ready)
        self.hotkeys = GlobalHotkeys() if self.settings.hotkeys else None
        self.overlay: Overlay | None = None
        self._overlay_visible = self.settings.overlay
        self._report_pending: str | None = None
        self._failed_checks: list = []
        self._next_check = time.monotonic() + 10
        self._ui_queue: "queue.Queue" = queue.Queue()   # les threads passent par ici pour toucher l'interface

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(14, 4))
        ctk.CTkLabel(header, text="Bot Smash Bros. Ultimate", font=("Segoe UI", 22, "bold")).pack(side="left")
        self.pill = ctk.CTkLabel(header, text="  ARRÊTÉ  ", fg_color=GREY, corner_radius=12,
                                 font=("Segoe UI", 12, "bold"))
        self.pill.pack(side="right")

        tabs = self.tabs = ctk.CTkTabview(self)
        tabs.pack(fill="both", expand=True, padx=12, pady=8)
        self._build_play(tabs.add("Jouer"))
        self._build_checks(tabs.add("Vérifications"))
        self._build_report(tabs.add("Bilan"))
        self._build_menus(tabs.add("Menus"))
        self._build_help(tabs.add("Aide"))

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.report_callback_exception = self._on_ui_error
        self._sync_visibility()
        self._refresh_checks()
        self._tick()

    # =============================================================== onglet Jouer
    def _row(self, parent, label: str, values: List[str], current: str, command) -> ctk.CTkOptionMenu:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=3)
        ctk.CTkLabel(row, text=label, width=150, anchor="w").pack(side="left")
        menu = ctk.CTkOptionMenu(row, values=values, command=command, width=300)
        menu.set(current)
        menu.pack(side="left")
        row.menu = menu
        return row

    def _build_play(self, tab) -> None:
        s = self.settings
        self.mode_row = self._row(tab, "Mode", list(MODES.values()), MODES.get(s.mode, MODES["coaching"]),
                                  lambda v: self._set("mode", _inverse(MODES)[v]))
        level_labels = {k: lv.label for k, lv in LEVELS.items()}
        self.level_row = self._row(tab, "Niveau", list(level_labels.values()),
                                   level_labels.get(s.level, level_labels["moyen"]),
                                   lambda v: self._set("level", _inverse(level_labels)[v]))
        drills = {k or "": v for k, v in DRILLS.items() if k}
        self.drill_row = self._row(tab, "Entraînement", list(drills.values()),
                                   drills.get(s.drill or "remontee"),
                                   lambda v: self._set("drill", _inverse(drills)[v]))
        self._row(tab, "Style de jeu", list(STYLE_LABELS.values()), STYLE_LABELS.get(s.style, "Équilibré"),
                  lambda v: self._set("style", _inverse(STYLE_LABELS)[v]))
        slots = {"auto": "Détection automatique", "1": "Joueur 1", "2": "Joueur 2"}
        self._row(tab, "Le bot joue en", list(slots.values()), slots.get(s.slot, slots["auto"]),
                  lambda v: self._set("slot", _inverse(slots)[v]))
        layouts = {"nintendo": "Nintendo (par défaut)", "xbox": "Xbox (si A/B inversés)"}
        self._row(tab, "Boutons", list(layouts.values()), layouts.get(s.layout),
                  lambda v: self._set("layout", _inverse(layouts)[v]))

        toggles = ctk.CTkFrame(tab, fg_color="transparent")
        toggles.pack(fill="x", pady=6)
        for i, (key, text) in enumerate([("intangible", "Intouchable (les coups le traversent)"),
                                         ("taunt", "T-bag après une vie prise"),
                                         ("learning", "Apprend tes habitudes"),
                                         ("overlay", "Overlay en jeu"),
                                         ("hotkeys", "Raccourcis clavier"),
                                         ("auto_rematch", "Nouvelle partie automatique"),
                                         ("punish_tbag", "Furie si tu le t-bag")]):
            var = ctk.BooleanVar(value=getattr(s, key))
            sw = ctk.CTkSwitch(toggles, text=text, variable=var,
                               command=lambda k=key, v=var: self._set(k, v.get()))
            sw.grid(row=i // 2, column=i % 2, sticky="w", padx=4, pady=3)
            if key == "intangible":
                self._intangible_var = var

        buttons = ctk.CTkFrame(tab, fg_color="transparent")
        buttons.pack(fill="x", pady=8)
        self.start_btn = ctk.CTkButton(buttons, text="▶  DÉMARRER", height=46, font=("Segoe UI", 16, "bold"),
                                       fg_color=GREEN, hover_color="#27ae60", command=self._toggle_run)
        self.start_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.pause_btn = ctk.CTkButton(buttons, text="⏸ Pause", height=46, width=110,
                                       command=self.runner.toggle_pause)
        self.pause_btn.pack(side="left")

        self.live = ctk.CTkLabel(tab, text="", justify="left", anchor="w", font=("Consolas", 13), wraplength=540)
        self.live.pack(fill="x", pady=4)

    def _set(self, key: str, value) -> None:
        setattr(self.settings, key, value)
        self.settings.save()
        if key == "layout":
            self.gamepad.layout = value
        if key == "hotkeys":
            if value and not self.hotkeys:
                self.hotkeys = GlobalHotkeys()
            elif not value and self.hotkeys:
                self.hotkeys.close()
                self.hotkeys = None
        if key == "slot":
            self.runner._slot_known = value in ("1", "2")
            if value in ("1", "2"):
                self.runner.bot_index = int(value) - 1
        self.runner.apply_settings()
        self._sync_visibility()

    def _sync_visibility(self) -> None:
        for row, visible in ((self.level_row, self.settings.mode == "niveau"),
                             (self.drill_row, self.settings.mode == "entrainement")):
            if visible:
                row.pack(fill="x", pady=3, after=self.mode_row)
            else:
                row.pack_forget()

    def _toggle_run(self) -> None:
        if self.runner.status.running:
            self.runner.stop()
        else:
            self.runner = BotRunner(self.settings, self.gamepad, on_report=self._report_ready)
            self.pause_btn.configure(command=self.runner.toggle_pause)
            self.runner.start()

    # =========================================================== onglet Vérifications
    def _build_checks(self, tab) -> None:
        self.checks_box = ctk.CTkFrame(tab, fg_color="transparent")
        self.checks_box.pack(fill="x")
        ctk.CTkButton(tab, text="↻ Revérifier", command=self._refresh_checks, width=140).pack(pady=6)
        self.fix_msg = ctk.CTkLabel(tab, text="", wraplength=520, text_color=ORANGE)
        self.fix_msg.pack()

        menu = ctk.CTkFrame(tab)
        menu.pack(fill="x", pady=10)
        ctk.CTkLabel(menu, text="Manette du bot dans les menus (choix du perso)",
                     font=("Segoe UI", 13, "bold")).pack(pady=(6, 2))
        row = ctk.CTkFrame(menu, fg_color="transparent")
        row.pack(pady=6)
        ctk.CTkButton(row, text="Rejoindre (L+R)", width=120, command=self._join).pack(side="left", padx=3)
        for txt, lx, ly in (("◀", -1, 0), ("▲", 0, 1), ("▼", 0, -1), ("▶", 1, 0)):
            ctk.CTkButton(row, text=txt, width=36,
                          command=lambda x=lx, y=ly: self._pulse(Pad(lx=x, ly=y), 0.12)).pack(side="left", padx=2)
        ctk.CTkButton(row, text="A", width=36, command=lambda: self._pulse(Pad(a=True))).pack(side="left", padx=2)
        ctk.CTkButton(row, text="B", width=36, command=lambda: self._pulse(Pad(b=True))).pack(side="left", padx=2)


    def _refresh_checks(self) -> None:
        def work() -> None:
            slot = None if self.settings.slot == "auto" else int(self.settings.slot)
            results = run_checks(self.gamepad.active, self.settings.ryujinx_dir, slot or 2)
            self._ui_queue.put(lambda: self._show_checks(results))
        threading.Thread(target=work, daemon=True).start()

    def _show_checks(self, results) -> None:
        self._failed_checks = [c for c in results if not c.ok and c.name != "Ryujinx lancé"]
        key = [(c.name, c.ok, c.detail, c.fix) for c in results]
        if key == getattr(self, "_checks_key", None):
            return                       # rien n'a changé : on ne reconstruit pas la liste (≈100 ms)
        self._checks_key = key
        for w in self.checks_box.winfo_children():
            w.destroy()
        for c in results:
            row = ctk.CTkFrame(self.checks_box)
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text="✔" if c.ok else "✘", text_color=GREEN if c.ok else RED,
                         font=("Segoe UI", 18, "bold"), width=30).pack(side="left", padx=4)
            text = ctk.CTkFrame(row, fg_color="transparent")
            text.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(text, text=c.name, font=("Segoe UI", 13, "bold"), anchor="w").pack(fill="x")
            ctk.CTkLabel(text, text=c.detail, anchor="w", text_color=GREY, wraplength=380,
                         justify="left").pack(fill="x")
            if c.fix:
                ctk.CTkButton(row, text="Réparer", width=80, fg_color=ORANGE,
                              command=lambda k=c.fix: self._fix(k)).pack(side="right", padx=6)

    def _fix(self, kind: str) -> None:
        self.fix_msg.configure(text="Réparation en cours...")

        def work() -> None:
            msg = fix(kind, self.settings.ryujinx_dir)
            self._ui_queue.put(lambda: (self.fix_msg.configure(text=msg), self._refresh_checks()))
        threading.Thread(target=work, daemon=True).start()

    def _pulse(self, pad: Pad, duration: float = 0.08) -> None:
        if self.runner.status.running:
            return  # pendant un combat, c'est le bot qui tient la manette

        def run() -> None:
            self.gamepad.send(pad)
            time.sleep(duration)
            self.gamepad.send(NEUTRAL)
        threading.Thread(target=run, daemon=True).start()

    def _menu_pilot(self):
        from .menus import MenuPilot
        return MenuPilot(self.gamepad, lambda: self.runner.status.running, lambda m: None)

    # ================================================================ onglet Menus
    def _build_menus(self, tab) -> None:
        from .screen import MenuKnowledge
        self.menus = MenuKnowledge.load(user_dir() / MENUS_FILE)
        ctk.CTkLabel(tab, justify="left", anchor="w", wraplength=640, text=(
            "Dans les menus, le bot regarde l'écran de Ryujinx. Montre-lui chaque écran UNE fois :\n"
            "va sur l'écran dans le jeu, puis clique sur le bouton qui correspond. "
            "La fenêtre Ryujinx doit être visible (pas cachée derrière celle-ci).")).pack(fill="x", pady=(4, 8))

        grid = ctk.CTkFrame(tab, fg_color="transparent")
        grid.pack()
        for i, (name, text) in enumerate([("resultats", "C'est l'écran des résultats"),
                                          ("selection", "C'est la sélection des persos"),
                                          ("autre_A", "Autre écran : appuyer sur A"),
                                          ("autre_START", "Autre écran : appuyer sur +"),
                                          ("autre_B", "Autre écran : appuyer sur B")]):
            ctk.CTkButton(grid, text=text, width=230, command=lambda n=name: self._teach_screen(n)).grid(
                row=i // 2, column=i % 2, padx=4, pady=3)

        ctk.CTkButton(tab, text="Sélection des persos : marquer le curseur du bot et les cases...",
                      command=self._open_marker).pack(pady=(10, 4))

        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(pady=4)
        ctk.CTkLabel(row, text="Le bot prend :").pack(side="left", padx=4)
        self.choice_menu = ctk.CTkOptionMenu(row, values=self._choice_values(), command=self._set_choice, width=200)
        self.choice_menu.set(self.settings.char_choice or "garder le même")
        self.choice_menu.pack(side="left", padx=4)
        ctk.CTkButton(row, text="Tester : nouvelle partie maintenant", command=self._test_menus).pack(side="left", padx=8)

        self.menus_msg = ctk.CTkLabel(tab, text="", text_color=GREY, justify="left", wraplength=640)
        self.menus_msg.pack(fill="x", pady=6)
        self._menus_status()

    def _choice_values(self) -> list:
        return ["aleatoire"] + sorted(k for k in self.menus.tiles if k != "aleatoire") + ["garder le même"]

    def _set_choice(self, value: str) -> None:
        self._set("char_choice", "" if value == "garder le même" else value)

    def _menus_status(self, extra: str = "") -> None:
        k = self.menus
        names = {"resultats": "résultats", "selection": "sélection", "autre_A": "autre (A)",
                 "autre_START": "autre (+)", "autre_B": "autre (B)"}
        lines = [
            "Écrans appris : " + (", ".join(names.get(n, n) for n in k.screens) or "aucun"),
            "Curseur du bot : " + ("appris" if k.cursor_rgb else "à marquer"),
            "Cases : " + (", ".join(k.tiles) or "aucune (marque au moins la case « ? »)"),
            ("Prêt : le bot naviguera seul dans les menus." if k.ready() and k.cursor_rgb and k.tiles
             else "Pas encore prêt : il faut au moins les résultats, la sélection, le curseur et une case."),
        ]
        self.menus_msg.configure(text="\n".join(lines) + (f"\n\n{extra}" if extra else ""))

    def _teach_screen(self, name: str) -> None:
        from . import screen as vision
        img = vision.capture()
        if img is None:
            self._menus_status("Fenêtre Ryujinx introuvable : ouvre le jeu et laisse sa fenêtre visible.")
            return
        self.menus.screens[name] = vision.signature(img)
        self.menus.save(user_dir() / MENUS_FILE)
        self._menus_status(f"Écran « {name} » appris.")

    def _open_marker(self) -> None:
        """Capture de la sélection des persos : tu cliques sur le curseur du bot et sur les cases."""
        from PIL import ImageTk
        from . import screen as vision
        img = vision.capture()
        if img is None:
            self._menus_status("Fenêtre Ryujinx introuvable : va sur la sélection des persos, fenêtre visible.")
            return
        win = ctk.CTkToplevel(self)
        win.title("Marque le curseur du bot et les cases")
        win.attributes("-topmost", True)
        w = 960
        h = int(img.height * w / img.width)
        photo = ImageTk.PhotoImage(img.resize((w, h)))
        mode = ctk.StringVar(value="curseur")
        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", padx=6, pady=4)
        ctk.CTkSegmentedButton(bar, variable=mode, values=["curseur", "case ?", "perso nommé"]).pack(side="left")
        name = ctk.CTkEntry(bar, placeholder_text="nom du perso (ex : Mario)", width=180)
        name.pack(side="left", padx=6)
        info = ctk.CTkLabel(bar, text="1) « curseur » : clique sur le BOUT DU DOIGT du curseur du bot.  "
                                       "2) « case ? » : clique sur la case aléatoire.")
        info.pack(side="left", padx=6)
        canvas = ctk.CTkCanvas(win, width=w, height=h, highlightthickness=0)
        canvas.pack()
        canvas.create_image(0, 0, image=photo, anchor="nw")
        canvas.image = photo

        def click(ev) -> None:
            fx, fy = ev.x / w, ev.y / h
            m = mode.get()
            if m == "curseur":
                ok = self.menus.teach_cursor(img, fx, fy)
                info.configure(text="Curseur appris." if ok else
                               "Couleur du curseur pas trouvée : clique au milieu de la partie colorée du curseur.")
            elif m == "case ?":
                self.menus.tiles["aleatoire"] = [fx, fy]
                info.configure(text="Case « ? » apprise.")
            else:
                label = name.get().strip()
                if not label:
                    info.configure(text="Tape d'abord le nom du perso.")
                    return
                self.menus.tiles[label] = [fx, fy]
                info.configure(text=f"Case « {label} » apprise.")
            canvas.create_oval(ev.x - 6, ev.y - 6, ev.x + 6, ev.y + 6, outline="#ff3355", width=3)
            self.menus.save(user_dir() / MENUS_FILE)
            self.choice_menu.configure(values=self._choice_values())
            self._menus_status()
        canvas.bind("<Button-1>", click)

    def _test_menus(self) -> None:
        if self.runner.status.running:
            self._menus_status("Arrête d'abord le bot : en combat, c'est lui qui tient la manette.")
            return
        pilot = self._menu_pilot()
        pilot.log = lambda m: self._ui_queue.put(lambda m=m: self._menus_status(m))
        choice = self.settings.char_choice
        threading.Thread(target=lambda: pilot.navigate(self.menus, choice, lambda: False, timeout=25, once=True),
                         daemon=True).start()

    def _join(self) -> None:
        def run() -> None:
            self.gamepad.press_raw("LEFT_SHOULDER", "RIGHT_SHOULDER")
            time.sleep(0.15)
            self.gamepad.release()
        threading.Thread(target=run, daemon=True).start()

    # ================================================================ onglet Bilan
    def _build_report(self, tab) -> None:
        self.progress = ctk.CTkLabel(tab, text="", anchor="w", justify="left", font=("Segoe UI", 13, "bold"))
        self.progress.pack(fill="x", pady=(0, 6))
        ctk.CTkButton(tab, text="Voir le cerveau du bot (ce qu'il a appris)", command=self._open_brain).pack(pady=(0, 8))
        self._refresh_progress()
        self.report_box = ctk.CTkTextbox(tab, font=("Consolas", 13), wrap="word")
        self.report_box.pack(fill="both", expand=True)
        self.report_box.insert("end", "Le bilan s'affiche ici à la fin de chaque match.")
        self.report_box.configure(state="disabled")
        ctk.CTkButton(tab, text="📂 Ouvrir le dossier des bilans", command=self._open_reports).pack(pady=6)

    def _open_brain(self) -> None:
        db = getattr(self.runner, "db", None)
        if db is None:
            self.progress.configure(text="Base de données indisponible : impossible d'afficher le cerveau.")
            return
        from .brainmap import open_brain
        try:
            open_brain(db, user_dir())
        except Exception:
            log_error("page du cerveau")
            self.progress.configure(text="Erreur en créant la page du cerveau (voir erreurs.log).")

    def _refresh_progress(self) -> None:
        db = getattr(self.runner, "db", None)
        if db is None:
            self.progress.configure(text="Base de données indisponible (apprentissage en fichiers JSON)")
            return
        s = db.summary()
        self.progress.configure(text=(
            f"Progression du bot : {s['matchs']} matchs  ·  bot {s['victoires_bot']} - {s['victoires_toi']} toi  ·  "
            f"{s['attaques']} attaques connues  ·  {s['essais']} décisions apprises"
            + (f"\nÉtat : {self.runner.status.learning_state}" if self.runner.status.learning_state else "")))

    def _report_ready(self, report: str) -> None:
        self._report_pending = report     # appelé depuis le thread du bot : affiché par _tick

    def _open_reports(self) -> None:
        folder = user_dir() / REPORTS_DIR
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)  # type: ignore[attr-defined]

    # ================================================================ onglet Aide
    def _build_help(self, tab) -> None:
        text = (
            "1. Onglet Vérifications : tout doit être vert (bouton Réparer sinon).\n"
            "2. Dans Ryujinx, la manette du joueur du bot = « XInput Controller ».\n"
            "3. Lance un combat (case du bot sur Joueur, pas ORD).\n"
            "4. Clique sur DÉMARRER : le bot trouve tout seul quel joueur il est.\n\n"
            "Modes :\n"
            "• God Mode : réaction 0 frame, aucune erreur.\n"
            "• Human-Like : réagit comme un bon joueur (12-18 frames).\n"
            "• Coaching adaptatif : s'ajuste pour rester juste un peu\n"
            "  meilleur que toi, et apprend ce qui marche contre toi.\n"
            "• Entraînement : il ne fait qu'une chose pour te faire progresser.\n\n"
            "Raccourcis (même en jeu) :\n" + HELP.replace("   ", "\n")
        )
        ctk.CTkLabel(tab, text=text, justify="left", anchor="nw", font=("Segoe UI", 13)).pack(fill="both")

    # ================================================================ rafraîchissement
    def _handle_hotkeys(self) -> None:
        if not self.hotkeys:
            return
        while not self.hotkeys.events.empty():
            event = self.hotkeys.events.get()
            if event == "pause":
                self.runner.toggle_pause()
            elif event == "intangible":
                self._set("intangible", not self.settings.intangible)
                self._intangible_var.set(self.settings.intangible)
            elif event == "overlay":
                self._toggle_overlay()
            elif event == "startstop":
                self._toggle_run()

            elif event.startswith("level:"):
                self.settings.mode = "niveau"
                self._set("level", event.split(":")[1])
                self.mode_row.menu.set(MODES["niveau"])
            elif event.startswith("mode:"):
                self._set("mode", event.split(":")[1])
                self.mode_row.menu.set(MODES[self.settings.mode])

    def _tick(self) -> None:
        while not self._ui_queue.empty():
            self._ui_queue.get()()
        self._handle_hotkeys()
        if time.monotonic() > self._next_check:     # Ryujinx a pu être réglé entre-temps
            self._next_check = time.monotonic() + 10
            self._refresh_checks()
        st = self.runner.status
        if st.running and st.paused:
            pill, color = "  PAUSE  ", ORANGE
        elif st.running and st.message == "En combat":
            pill, color = "  EN COMBAT  ", GREEN
        elif st.running:
            pill, color = "  EN ATTENTE  ", ORANGE
        else:
            pill, color = "  ARRÊTÉ  ", GREY
        set_if_changed(self.pill, text=pill, fg_color=color)
        set_if_changed(self.start_btn, text="■  ARRÊTER" if st.running else "▶  DÉMARRER",
                       fg_color=RED if st.running else GREEN,
                       hover_color="#c0392b" if st.running else "#27ae60")
        set_if_changed(self.pause_btn, text="▶ Reprendre" if st.paused else "⏸ Pause")

        lines = [f"⚠ {c.name} : NON - {c.detail}" for c in self._failed_checks]
        lines += [f"Manette : {self.gamepad.message}", f"État    : {st.message}"]
        if st.running and st.message == "En combat":
            lines += [
                f"Niveau  : {st.level_label}",
                f"Action  : {st.doing}",
                f"Bot (J{st.bot_player}) : {st.bot_char:<14} {st.bot_percent:5.0f}%  {'●' * st.bot_stocks}",
                f"Toi       : {st.opp_char:<14} {st.opp_percent:5.0f}%  {'●' * st.opp_stocks}",
                f"Habitudes repérées : {st.opponent_habits}",
                f"Apprentissage : {st.learned} essais analysés   |   {st.attacks_known} attaques connues"
                f"   |   {st.fps:4.1f} images/s",
            ]
        set_if_changed(self.live, text="\n".join(lines))

        if self._report_pending:
            report, self._report_pending = self._report_pending, None
            self.report_box.configure(state="normal")
            self.report_box.delete("1.0", "end")
            self.report_box.insert("end", report)
            self.report_box.configure(state="disabled")
            self.tabs.set("Bilan")              # le bilan s'affiche tout seul à la fin du match
            self._refresh_progress()

        self._update_overlay(st)
        self.after(100, self._tick)

    def _toggle_overlay(self) -> None:
        self._overlay_visible = not self._overlay_visible
        self._set("overlay", self._overlay_visible)

    def _cycle_mode(self) -> None:
        keys = list(MODES)
        nxt = keys[(keys.index(self.settings.mode) + 1) % len(keys)] if self.settings.mode in keys else keys[0]
        self._set("mode", nxt)
        self.mode_row.menu.set(MODES[nxt])

    def _update_overlay(self, st) -> None:
        want = self._overlay_visible
        if want and self.overlay is None:
            self.overlay = Overlay(self)
        elif not want and self.overlay is not None:
            self.overlay.destroy()
            self.overlay = None
        if self.overlay is not None:
            if st.paused:
                text = "🤖 Bot en pause  (Ctrl+Maj+P)"
            elif st.message == "En combat":
                text = (f"🤖 {st.level_label}  ·  {st.doing}  ·  "
                        f"bot {st.bot_percent:.0f}% {'●' * st.bot_stocks}  vs  toi {st.opp_percent:.0f}% "
                        f"{'●' * st.opp_stocks}")
            elif not st.running:
                text = "Bot arrêté - ▶ pour démarrer (Ctrl+Maj+S)"
            else:
                text = f"{st.message}"
            short = {"god": "God Mode", "humain": "Human-Like", "coaching": "Coaching",
                     "niveau": "Niveau", "entrainement": "Entraînement"}.get(self.settings.mode, "Mode")
            self.overlay.show(text, st.running, short, self.settings.intangible)

    def _on_ui_error(self, exc_type, exc, tb) -> None:
        """Une erreur dans un bouton ne ferme pas la fenêtre : on la note et on la montre."""
        import traceback
        try:
            with (user_dir() / ERRORS_FILE).open("a", encoding="utf-8") as f:
                f.write("\n===== interface =====\n" + "".join(traceback.format_exception(exc_type, exc, tb)))
        except OSError:
            pass
        show_error(f"{exc_type.__name__}: {exc}\n\nLa fenêtre reste ouverte. Détails dans :\n"
                   f"{user_dir() / ERRORS_FILE}")

    def _close(self) -> None:
        from tkinter import messagebox
        from .checks import ryujinx_exe
        if ryujinx_exe() and not messagebox.askyesno(
                "Fermer le bot ?",
                "Ryujinx est ouvert. Fermer le bot débranche sa manette virtuelle, "
                "ce qui peut faire planter Ryujinx 1.4.\n\nFerme plutôt Ryujinx d'abord.\n\n"
                "Fermer le bot quand même ?"):
            return
        self.runner.stop()
        if self.hotkeys:
            self.hotkeys.close()
        self.gamepad.release()
        self.destroy()


def run_gui() -> None:
    App().mainloop()
