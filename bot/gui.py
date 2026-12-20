"""Fenêtre de contrôle du bot (CustomTkinter) + overlay par-dessus le jeu."""

from __future__ import annotations

import os
import queue
import threading
import time
from typing import Dict, List

import customtkinter as ctk

from . import theme

from .brain import DRILLS, STYLE_LABELS
from .checks import fix, run_checks
from .difficulty import LEVELS
from .gamepad import NEUTRAL, Pad, VirtualGamepad
from .hotkeys import HELP, GlobalHotkeys
from .paths import ERRORS_FILE, MENUS_FILE, REPORTS_DIR, log_error, show_error, user_dir
from .runner import BotRunner
from .settings import MODES, Settings

GREEN, RED, ORANGE, GREY = theme.GOOD, theme.BAD, theme.WARN, theme.TEXT_2
STOPPED = "#3a404a"
WARN_BTN = "#f0a23a"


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
        self.configure(fg_color=theme.BG)
        self.geometry(f"+{self.winfo_screenwidth() // 2 - 330}+8")
        bar = ctk.CTkFrame(self, fg_color=theme.PANEL, border_width=1, border_color=theme.LINE, corner_radius=10)
        bar.pack(padx=4, pady=4)
        self.run_btn = ctk.CTkButton(bar, text="▶", width=44, height=32, font=("Segoe UI", 16, "bold"),
                                     fg_color=GREEN, hover_color=theme.GOOD_HOVER, command=app._toggle_run)
        self.run_btn.pack(side="left", padx=(4, 2))
        self.mode_btn = ctk.CTkButton(bar, text="", width=120, height=32, fg_color=theme.PANEL_2,
                                      hover_color=theme.LINE, command=app._cycle_mode)
        self.mode_btn.pack(side="left", padx=2)
        self.ghost_btn = ctk.CTkButton(bar, text="Intouchable", width=96, height=32,
                                       command=lambda: app._set("intangible", not app.settings.intangible))
        self.ghost_btn.pack(side="left", padx=2)
        self.label = ctk.CTkLabel(bar, text="", font=theme.body(14, "bold"), padx=10)
        self.label.pack(side="left")
        ctk.CTkButton(bar, text="✕", width=28, height=32, fg_color=theme.PANEL_2, hover_color=theme.LINE,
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
                       hover_color=theme.BAD_HOVER if running else theme.GOOD_HOVER)
        set_if_changed(self.mode_btn, text=mode)
        set_if_changed(self.ghost_btn, fg_color=theme.ACCENT if ghost else theme.PANEL_2)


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
        theme.install()
        super().__init__()
        try:
            from ._build import VERSION
        except ImportError:
            VERSION = "dev"
        self.title(f"Bot SSBU - Ryujinx  (version {VERSION})")
        self.geometry("660x800")
        self.minsize(600, 700)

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
        header.pack(fill="x", padx=22, pady=(18, 2))
        ctk.CTkLabel(header, text="Bot Smash Ultimate", font=theme.display(26)).pack(side="left")
        ctk.CTkLabel(header, text=f"version {VERSION}", text_color=GREY, font=theme.body(12)).pack(
            side="left", padx=(12, 0), pady=(8, 0))
        self.pill = ctk.CTkLabel(header, text="  ARRÊTÉ  ", fg_color=STOPPED, corner_radius=12,
                                 text_color="#ffffff", font=theme.body(12, "bold"))
        self.pill.pack(side="right")

        tabs = self.tabs = ctk.CTkTabview(self, fg_color=theme.BG, segmented_button_fg_color=theme.PANEL,
                                          border_width=0)
        tabs.pack(fill="both", expand=True, padx=14, pady=(4, 12))
        tabs._segmented_button.configure(font=theme.body(13, "bold"), height=34)
        self._build_play(tabs.add("Jouer"))
        self._build_report(tabs.add("Bilan"))
        self._build_menus(tabs.add("Menus"))
        self._build_checks(tabs.add("Vérifications"))
        self._build_help(tabs.add("Aide"))

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.report_callback_exception = self._on_ui_error
        self._sync_visibility()
        self._refresh_checks()
        self._tick()

    # =============================================================== onglet Jouer
    def _title(self, parent, text: str, hint: str = "") -> None:
        ctk.CTkLabel(parent, text=text, font=theme.display(17), anchor="w").pack(fill="x", padx=2, pady=(16, 0))
        if hint:
            ctk.CTkLabel(parent, text=hint, text_color=GREY, anchor="w", justify="left", wraplength=580,
                         font=theme.body(12)).pack(fill="x", padx=2, pady=(0, 6))

    def _row(self, parent, label: str, values: List[str], current: str, command) -> ctk.CTkFrame:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=4)
        ctk.CTkLabel(row, text=label, width=140, anchor="w", text_color=GREY).pack(side="left")
        menu = ctk.CTkOptionMenu(row, values=values, command=command, height=32, dynamic_resizing=False)
        menu.set(current)
        menu.pack(side="left", fill="x", expand=True)
        row.menu = menu
        return row

    def _build_play(self, tab) -> None:
        s = self.settings
        tab = ctk.CTkScrollableFrame(tab, fg_color="transparent")     # tout reste accessible en petite fenêtre
        tab.pack(fill="both", expand=True)
        # --- gros bouton d'abord : c'est l'action principale de l'appli
        buttons = ctk.CTkFrame(tab, fg_color="transparent")
        buttons.pack(fill="x", pady=(6, 0))
        self.start_btn = ctk.CTkButton(buttons, text="▶  DÉMARRER", height=52, font=theme.display(18),
                                       fg_color=GREEN, hover_color=theme.GOOD_HOVER, command=self._toggle_run)
        self.start_btn.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.pause_btn = ctk.CTkButton(buttons, text="Pause", height=52, width=110, fg_color=theme.PANEL_2,
                                       hover_color=theme.LINE, command=self.runner.toggle_pause)
        self.pause_btn.pack(side="left")

        # --- alerte : un réglage manque (sinon cachée)
        self.alert = ctk.CTkFrame(tab, fg_color="#2a2112", border_width=1, border_color="#5c4318")
        self.alert_text = ctk.CTkLabel(self.alert, text="", text_color="#f7c77d", anchor="w", justify="left",
                                       wraplength=440, font=theme.body(13))
        self.alert_text.pack(side="left", fill="x", expand=True, padx=12, pady=10)
        self._alert_tab = "Vérifications"
        self.alert_btn = ctk.CTkButton(self.alert, text="Voir et réparer", width=120, fg_color=WARN_BTN,
                                       hover_color="#d68a26", text_color="#1b1406",
                                       command=lambda: self.tabs.set(self._alert_tab))
        self.alert_btn.pack(side="right", padx=10)
        self._alert_after = buttons

        # --- état en direct
        self.status_panel = ctk.CTkFrame(tab, border_width=1, border_color=theme.LINE)
        self.status_panel.pack(fill="x", pady=(10, 0))
        self.status_panel.grid_columnconfigure(1, weight=1)
        self.status_rows: Dict[str, ctk.CTkLabel] = {}
        for r, key in enumerate(("État", "Manette", "Niveau", "Il fait", "Bot", "Toi", "Apprentissage")):
            ctk.CTkLabel(self.status_panel, text=key, text_color=GREY, anchor="w", width=110).grid(
                row=r, column=0, sticky="w", padx=(14, 6), pady=(8 if r == 0 else 1, 8 if r == 6 else 1))
            val = ctk.CTkLabel(self.status_panel, text="—", anchor="w", justify="left", wraplength=440)
            val.grid(row=r, column=1, sticky="w", padx=(0, 14), pady=(8 if r == 0 else 1, 8 if r == 6 else 1))
            self.status_rows[key] = val
        self._status_index = {k: r for r, k in enumerate(("État", "Manette", "Niveau", "Il fait", "Bot", "Toi",
                                                          "Apprentissage"))}

        # --- réglages
        self._title(tab, "Réglages")
        box = ctk.CTkFrame(tab, border_width=1, border_color=theme.LINE)
        box.pack(fill="x")
        ctk.CTkFrame(box, height=6, fg_color="transparent").pack()
        self.mode_row = self._row(box, "Mode", list(MODES.values()), MODES.get(s.mode, MODES["coaching"]),
                                  lambda v: self._set("mode", _inverse(MODES)[v]))
        level_labels = {k: lv.label for k, lv in LEVELS.items()}
        self.level_row = self._row(box, "Niveau", list(level_labels.values()),
                                   level_labels.get(s.level, level_labels["moyen"]),
                                   lambda v: self._set("level", _inverse(level_labels)[v]))
        drills = {k or "": v for k, v in DRILLS.items() if k}
        self.drill_row = self._row(box, "Entraînement", list(drills.values()),
                                   drills.get(s.drill or "remontee"),
                                   lambda v: self._set("drill", _inverse(drills)[v]))
        self._row(box, "Style de jeu", list(STYLE_LABELS.values()), STYLE_LABELS.get(s.style, "Équilibré"),
                  lambda v: self._set("style", _inverse(STYLE_LABELS)[v]))
        slots = {"auto": "Détection automatique", "1": "Joueur 1", "2": "Joueur 2"}
        self._row(box, "Le bot joue en", list(slots.values()), slots.get(s.slot, slots["auto"]),
                  lambda v: self._set("slot", _inverse(slots)[v]))
        layouts = {"nintendo": "Nintendo (par défaut)", "xbox": "Xbox (si A/B inversés)"}
        self._row(box, "Boutons", list(layouts.values()), layouts.get(s.layout),
                  lambda v: self._set("layout", _inverse(layouts)[v]))
        ctk.CTkFrame(box, height=6, fg_color="transparent").pack()

        # --- options, en deux groupes
        cols = ctk.CTkFrame(tab, fg_color="transparent")
        cols.pack(fill="x", pady=(4, 0))
        cols.grid_columnconfigure((0, 1), weight=1, uniform="c")
        groups = (("En combat", [("intangible", "Intouchable"), ("punish_tbag", "Furie si tu le t-bag"),
                                 ("taunt", "T-bag après une vie prise"), ("learning", "Apprend tes habitudes"),
                                 ("projectiles", "Voit les projectiles (expérimental)")]),
                  ("Confort", [("auto_rematch", "Nouvelle partie automatique"), ("overlay", "Barre en jeu"),
                               ("hotkeys", "Raccourcis clavier")]))
        for c, (title, items) in enumerate(groups):
            col = ctk.CTkFrame(cols, fg_color="transparent")
            col.grid(row=0, column=c, sticky="nsew", padx=(0, 8) if c == 0 else (8, 0))
            self._title(col, title)
            for key, text in items:
                var = ctk.BooleanVar(value=getattr(s, key))
                sw = ctk.CTkSwitch(col, text=text, variable=var, command=lambda k=key, v=var: self._set(k, v.get()))
                sw.pack(anchor="w", padx=2, pady=4)
                if key == "intangible":
                    self._intangible_var = var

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
    def _step(self, parent, number: int, title: str, hint: str):
        box = ctk.CTkFrame(parent, border_width=1, border_color=theme.LINE)
        box.pack(fill="x", pady=(10, 0))
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(head, text=f"{number}", width=26, height=26, corner_radius=13, fg_color=theme.PANEL_2,
                     font=theme.display(14)).pack(side="left")
        ctk.CTkLabel(head, text=title, font=theme.display(16), anchor="w").pack(side="left", padx=10)
        state = ctk.CTkLabel(head, text="", font=theme.body(12, "bold"))
        state.pack(side="right")
        ctk.CTkLabel(box, text=hint, text_color=GREY, anchor="w", justify="left", wraplength=560,
                     font=theme.body(12)).pack(fill="x", padx=14, pady=(4, 8))
        body = ctk.CTkFrame(box, fg_color="transparent")
        body.pack(fill="x", padx=14, pady=(0, 14))
        return body, state

    def _build_menus(self, tab) -> None:
        from .screen import MenuKnowledge
        self.menus = MenuKnowledge.load(user_dir() / MENUS_FILE)
        ctk.CTkLabel(tab, justify="left", anchor="w", wraplength=600, text_color=GREY, font=theme.body(13), text=(
            "Pour relancer les parties et choisir son perso, le bot regarde l'image de Ryujinx. "
            "Deux minutes suffisent : il trouve sa main tout seul (il la bouge et regarde ce qui bouge) "
            "et apprend l'écran des résultats en y appuyant sur A.")).pack(fill="x", pady=(8, 0))

        body, self.step1_state = self._step(
            tab, 1, "Va sur la sélection des persos",
            "Dans le jeu, ouvre l'écran où l'on choisit les persos, puis clique ici. "
            "Ryujinx doit rester visible (pas caché derrière cette fenêtre).")
        self.screen_btns = {}
        b = ctk.CTkButton(body, text="J'y suis : retiens cet écran", height=38,
                          command=lambda: self._teach_screen("selection"))
        b.pack(fill="x")
        self.screen_btns["selection"] = b
        more = ctk.CTkFrame(body, fg_color="transparent")
        more.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(more, text="Facultatif, si un écran le bloque :", text_color=GREY,
                     font=theme.body(12)).pack(anchor="w")
        row = ctk.CTkFrame(more, fg_color="transparent")
        row.pack(fill="x", pady=(2, 0))
        for name, text in [("resultats", "Résultats"), ("autre_A", "Autre → A"),
                           ("autre_START", "Autre → +"), ("autre_B", "Autre → B")]:
            b = ctk.CTkButton(row, text=text, height=30, width=120, fg_color=theme.PANEL_2,
                              hover_color=theme.LINE, command=lambda n=name: self._teach_screen(n))
            b.pack(side="left", padx=(0, 6))
            self.screen_btns[name] = b

        body, self.step2_state = self._step(
            tab, 2, "Montre-lui où sont les cases",
            "Ouvre la capture de la sélection des persos et clique sur la case « ? » (aléatoire). "
            "Pour lui imposer un perso : choisis-le dans la liste, puis clique sur sa case.")
        ctk.CTkButton(body, text="Ouvrir la capture", height=34, command=self._open_marker).pack(anchor="w")

        body, self.step3_state = self._step(tab, 3, "Choisis son perso et teste",
                                            "Le test part de l'écran actuel et va jusqu'au lancement de la partie.")
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text="Le bot prend", text_color=GREY).pack(side="left", padx=(0, 10))
        self.choice_menu = ctk.CTkOptionMenu(row, values=self._choice_values(), command=self._set_choice,
                                             width=200, height=32)
        self.choice_menu.set(self._choice_label(self.settings.char_choice))
        self.choice_menu.pack(side="left")
        ctk.CTkButton(row, text="Tester maintenant", height=32, fg_color=theme.PANEL_2, hover_color=theme.LINE,
                      command=self._test_menus).pack(side="right")
        skip = ctk.BooleanVar(value=self.settings.skip_results)
        ctk.CTkSwitch(body, text="Passer l'écran des résultats (appuie sur A)", variable=skip,
                      command=lambda: self._set("skip_results", skip.get())).pack(anchor="w", pady=(10, 0))

        diag = ctk.CTkFrame(tab, fg_color="transparent")
        diag.pack(fill="x", pady=(12, 0))
        ctk.CTkButton(diag, text="Ce que le bot voit", height=32, fg_color=theme.PANEL_2, hover_color=theme.LINE,
                      command=self._show_vision).pack(side="left")
        ctk.CTkLabel(diag, text="  si quelque chose ne marche pas : ouvre l'image de ce qu'il voit, à m'envoyer",
                     text_color=GREY, font=theme.body(12)).pack(side="left")

        self.menus_msg = ctk.CTkLabel(tab, text="", text_color=GREY, justify="left", anchor="w", wraplength=600)
        self.menus_msg.pack(fill="x", pady=(10, 0))
        self._menus_status()

    def _show_vision(self) -> None:
        """Capture ce que le bot voit de Ryujinx, avec ce qu'il y reconnaît dessiné dessus."""
        from PIL import ImageDraw
        from . import screen as vision
        img = vision.capture()
        if img is None:
            self.menus_msg.configure(text="Il ne voit pas Ryujinx : la fenêtre du jeu est fermée, réduite ou "
                                          "introuvable.", text_color=WARN_BTN)
            return
        k = self.menus
        name, dist = k.classify(img)
        hands = k.cursor_candidates(img)
        out = img.copy()
        d = ImageDraw.Draw(out)
        w, h = out.size
        for x, y in hands:
            d.ellipse((x * w - 14, y * h - 14, x * w + 14, y * h + 14), outline=(255, 60, 60), width=4)
        for label, (x, y) in k.tiles.items():
            d.rectangle((x * w - 10, y * h - 10, x * w + 10, y * h + 10), outline=(60, 255, 120), width=3)
            d.text((x * w + 12, y * h - 6), label, fill=(60, 255, 120))
        d.line((0, int(h * vision.SEARCH_BOTTOM), w, int(h * vision.SEARCH_BOTTOM)), fill=(255, 200, 0), width=2)
        path = user_dir() / "ce_que_voit_le_bot.png"
        out.save(path)
        try:
            os.startfile(path)
        except OSError:
            pass
        screen = {"resultats": "les résultats", "selection": "la sélection des persos"}.get(name or "", name)
        seen = (f"Écran reconnu : {screen} (écart {dist:.0f}, limite {vision.SAME_SCREEN:.0f})" if name
                else f"Écran PAS reconnu (le plus proche est à {dist:.0f}, limite {vision.SAME_SCREEN:.0f})")
        cur = ((f"sa main : trouvée (cercle rouge)" if hands else "sa main : PAS trouvée") if k.has_hand()
               else "sa main : pas encore vue (il la cherchera en la bougeant)")
        self.menus_msg.configure(text=f"{seen}\n{cur}\nImage : {path}", text_color=GREY)

    def _menus_can_pick(self) -> bool:
        k = self.menus
        return k.ready() and self.settings.char_choice in k.tiles

    @staticmethod
    def _choice_label(value: str) -> str:
        return {"aleatoire": "Aléatoire", "": "Garder le même"}.get(value, value)

    def _choice_values(self) -> list:
        return ["Aléatoire"] + sorted(k for k in self.menus.tiles if k != "aleatoire") + ["Garder le même"]

    def _set_choice(self, value: str) -> None:
        self._set("char_choice", {"Aléatoire": "aleatoire", "Garder le même": ""}.get(value, value))

    def _menus_status(self, extra: str = "") -> None:
        from .screen import samples
        k = self.menus
        done, todo = ("✓ fait", GREEN), ("à faire", WARN_BTN)
        for name, btn in self.screen_btns.items():
            base = btn.cget("text").removeprefix("✓ ").split(" (")[0]
            n = len(samples(k.screens.get(name)))
            btn.configure(text=base if not n else ("✓ " + base + (f" ({n})" if n > 1 else "")))
        s1 = done if k.ready() else todo
        s2 = done if "aleatoire" in k.tiles else todo
        s3 = ("prêt", GREEN) if s1 is done and s2 is done else ("en attente des étapes 1 et 2", GREY)
        for label, (text, color) in ((self.step1_state, s1), (self.step2_state, s2), (self.step3_state, s3)):
            label.configure(text=text, text_color=color)
        self.menus_msg.configure(text=extra)

    def _teach_screen(self, name: str) -> None:
        from . import screen as vision
        img = vision.capture()
        if img is None:
            self._menus_status("Fenêtre Ryujinx introuvable : ouvre le jeu et laisse sa fenêtre visible.")
            return
        n = self.menus.teach_screen(name, img)
        self.menus.save(user_dir() / MENUS_FILE)
        label = {"selection": "sélection des persos", "resultats": "résultats"}.get(name, name)
        self._menus_status(f"Écran « {label} » appris ({n} exemple{'s' if n > 1 else ''})."
                           + ("  Étape suivante : ouvre la capture." if name == "selection" else ""))

    def _open_marker(self) -> None:
        """Capture de la sélection des persos : tu cliques sur les cases (et, si tu veux, sur sa main)."""
        from PIL import ImageTk
        from . import screen as vision
        from .characters import NAMES
        img = vision.capture()
        if img is None:
            self._menus_status("Fenêtre Ryujinx introuvable : va sur la sélection des persos, fenêtre visible.")
            return
        win = ctk.CTkToplevel(self)
        win.title("Clique sur les cases")
        win.attributes("-topmost", True)
        w = 960
        h = int(img.height * w / img.width)
        photo = ImageTk.PhotoImage(img.resize((w, h)))
        mode = ctk.StringVar(value="case ?")
        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", padx=6, pady=4)
        ctk.CTkSegmentedButton(bar, variable=mode, values=["case ?", "un perso", "sa main (facultatif)"]).pack(side="left")
        names = sorted(set(NAMES.values()), key=str.lower)
        who = ctk.CTkOptionMenu(bar, values=names, width=190, command=lambda _v: mode.set("un perso"))
        who.set(names[0])
        who.pack(side="left", padx=6)
        info = ctk.CTkLabel(bar, text="Clique sur la case « ? ». Pour un perso : choisis-le dans la liste, "
                                       "puis clique sur sa case.")
        info.pack(side="left", padx=6)
        canvas = ctk.CTkCanvas(win, width=w, height=h, highlightthickness=0)
        canvas.pack()
        canvas.create_image(0, 0, image=photo, anchor="nw")
        canvas.image = photo
        for label, (x, y) in self.menus.tiles.items():      # ce qu'il sait déjà
            canvas.create_rectangle(x * w - 8, y * h - 8, x * w + 8, y * h + 8, outline="#3cff78", width=2)

        def click(ev) -> None:
            fx, fy = ev.x / w, ev.y / h
            m = mode.get()
            if m.startswith("sa main"):
                ok = self.menus.teach_cursor(img, fx, fy)
                info.configure(text="Main apprise." if ok else
                               "Main pas trouvée ici : clique sur le bout du doigt du gant « P2 ».")
            elif m == "case ?":
                self.menus.tiles["aleatoire"] = [fx, fy]
                info.configure(text="Case « ? » apprise. Ferme la fenêtre ou marque un perso.")
            else:
                label = who.get()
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
        top = ctk.CTkFrame(tab, border_width=1, border_color=theme.LINE)
        top.pack(fill="x", pady=(8, 0))
        self.score_lbl = ctk.CTkLabel(top, text="", font=theme.display(30), anchor="w")
        self.score_lbl.pack(side="left", padx=(16, 10), pady=12)
        self.progress = ctk.CTkLabel(top, text="", anchor="w", justify="left", text_color=GREY, wraplength=300)
        self.progress.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(top, text="Voir son cerveau", height=38, font=theme.body(13, "bold"),
                      command=self._open_brain).pack(side="right", padx=14)
        self._title(tab, "Dernier match")
        self._refresh_progress()
        self.report_box = ctk.CTkTextbox(tab, font=("Consolas", 13), wrap="word")
        self.report_box.pack(fill="both", expand=True)
        self.report_box.insert("end", "Le bilan s'affiche ici à la fin de chaque match.")
        self.report_box.configure(state="disabled")
        ctk.CTkButton(tab, text="Ouvrir le dossier des bilans", fg_color=theme.PANEL_2, hover_color=theme.LINE,
                      command=self._open_reports).pack(anchor="e", pady=8)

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
            self.score_lbl.configure(text="—")
            self.progress.configure(text="Base de données indisponible (apprentissage en fichiers JSON)")
            return
        s = db.summary()
        self.score_lbl.configure(text=f"{s['victoires_bot']} – {s['victoires_toi']}")
        self.progress.configure(text=(
            f"bot – toi sur {s['matchs']} matchs\n{s['attaques']} attaques mesurées · {s['essais']} décisions testées"
            + (f"\nIl {self.runner.status.learning_state}" if self.runner.status.learning_state else "")))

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
        set_if_changed(self.pill, text=pill, fg_color=STOPPED if color == GREY else color)
        set_if_changed(self.start_btn, text="■  ARRÊTER" if st.running else "▶  DÉMARRER",
                       fg_color=RED if st.running else GREEN,
                       hover_color=theme.BAD_HOVER if st.running else theme.GOOD_HOVER)
        set_if_changed(self.pause_btn, text="Reprendre" if st.paused else "Pause")

        combat = st.running and st.message == "En combat"
        dash = "—"
        values = {
            "État": st.message,
            "Manette": self.gamepad.message,
            "Niveau": st.level_label if combat else dash,
            "Il fait": st.doing if combat else dash,
            "Bot": (f"{st.bot_char}   {st.bot_percent:.0f} %   {'●' * st.bot_stocks}   (joueur {st.bot_player})"
                    + (f"   ·   {st.bot_resources}" if st.bot_resources else "")
                    if combat else dash),
            "Toi": f"{st.opp_char}   {st.opp_percent:.0f} %   {'●' * st.opp_stocks}" if combat else dash,
            "Apprentissage": (f"{st.learned} essais · {st.attacks_known} attaques connues"
                              + (f" · {st.fps:.0f} images/s" if combat else "")),
        }
        for key, value in values.items():
            set_if_changed(self.status_rows[key], text=value)
        if combat != getattr(self, "_combat_rows", None):
            self._combat_rows = combat
            for key in ("Niveau", "Il fait", "Bot", "Toi"):
                for w in self.status_panel.grid_slaves(row=self._status_index[key]):
                    (w.grid if combat else w.grid_remove)()
        problems = [c.name for c in self._failed_checks]
        alert, tab, btn = "", "Vérifications", "Voir et réparer"
        if problems:
            alert = "À régler avant de jouer : " + ", ".join(problems)
        elif self.settings.auto_rematch and self.settings.char_choice and not self._menus_can_pick():
            alert, tab, btn = ("Il ne peut pas encore choisir son perso : il garde le même tant que tu ne lui "
                               "as pas montré les menus."), "Menus", "Lui montrer"
        if alert != getattr(self, "_alert_shown", None):
            self._alert_shown = alert
            self._alert_tab = tab
            self.alert_btn.configure(text=btn)
            if alert:
                self.alert_text.configure(text=alert)
                self.alert.pack(fill="x", pady=(10, 0), after=self._alert_after)
            else:
                self.alert.pack_forget()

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
