"""
Boucle temps réel : lit une frame dans Ryujinx -> le cerveau décide -> la manette appuie.
Tourne dans un thread pour que l'interface reste fluide.

Gère aussi : les modes (God / Human-Like / Coaching / niveau fixe / entraînement), le DDA,
l'apprentissage en direct, la détection automatique du joueur du bot et les bilans de match.
"""

from __future__ import annotations

import collections
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .brain import Brain
from .physics import PhysicsTracker
from .dda import DifficultyController
from .difficulty import HUMAN, LEVELS, get_level, interpolate
from .gamepad import NEUTRAL, Pad, VirtualGamepad
from .learner import OptionLearner
from collections import Counter

from .attackbook import AttackBook
from .database import open_database
from .paths import MENUS_FILE
from .paths import ATTACKS_FILE, LEARNER_FILE, REPORTS_DIR, TRACE_FILE, log_error, user_dir
from .settings import Settings
from .stats import MatchStats

try:
    from ._build import VERSION      # écrit par scripts/build_exe.ps1
except ImportError:
    VERSION = "dev"


@dataclass
class Status:
    running: bool = False
    paused: bool = False
    message: str = "Arrêté"
    fps: float = 0.0
    doing: str = ""
    level_label: str = ""
    bot_percent: float = 0.0
    opp_percent: float = 0.0
    bot_stocks: int = 0
    opp_stocks: int = 0
    bot_char: str = ""
    opp_char: str = ""
    bot_player: int = 0
    bot_resources: str = ""      # Steve : ses ressources, lues par le plugin
    opponent_habits: str = ""
    learned: int = 0
    attacks_known: int = 0
    learning_state: str = ""
    last_report: str = ""
    frames: int = 0


def resources_text(materials) -> str:
    """Ressources de Steve, en court : de quoi faire des blocs d'abord, c'est ce qui le fait remonter."""
    if not materials:
        return ""
    blocks = materials.get("terre", 0) + materials.get("bois", 0) + materials.get("pierre", 0)
    parts = [f"blocs {blocks}", f"fer {materials.get('fer', 0)}"]
    parts += [f"{k} {materials[k]}" for k in ("or", "diamant") if materials.get(k)]
    return " · ".join(parts)


def level_for(settings: Settings, skill: float):
    if settings.mode == "god":
        return LEVELS["parfait"]
    if settings.mode == "humain":
        return HUMAN
    if settings.mode == "coaching":
        return interpolate(skill)
    if settings.mode == "entrainement":
        return LEVELS["difficile"]
    return get_level(settings.level)


MATCH_GONE = 45.0     # s sans combat sans qu'aucune dernière vie soit tombée : temps écoulé ou abandon


class BotRunner:
    def __init__(self, settings: Settings, gamepad: VirtualGamepad,
                 reader_factory: Optional[Callable[[int], object]] = None,
                 on_report: Optional[Callable[[str], None]] = None) -> None:
        self.settings = settings
        self.gamepad = gamepad
        self.status = Status()
        self.dda = DifficultyController()
        # tout ce que le bot apprend vit dans une base SQLite (repli sur les fichiers JSON si elle échoue)
        self.db = open_database(user_dir())
        if self.db is not None:
            self.db.import_json(user_dir() / LEARNER_FILE, user_dir() / ATTACKS_FILE)
            self.learner = self.db.load_learner()
            self.attacks = self.db.load_attacks()
        else:
            self.learner = OptionLearner.load(user_dir() / LEARNER_FILE)
            self.attacks = AttackBook.load(user_dir() / ATTACKS_FILE)
        physics = None
        if self.db is not None:
            try:
                physics = PhysicsTracker(self.db.load_physics())
            except Exception:
                log_error("lecture de la physique des persos")
        self.brain = Brain(level_for(settings, self.dda.skill), attacks=self.attacks, physics=physics)
        self._seed_habits()
        if self.db is not None:
            self.brain.memory_loader = self.db.matchup_memory
        self._adapt_learning()
        self.apply_settings()
        self.stats = MatchStats()
        self._reader_factory = reader_factory
        self._on_report = on_report
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.bot_index = 1 if settings.slot != "1" else 0
        self._slot_known = settings.slot in ("1", "2")
        # « boîte noire » : les 2 dernières minutes de ce que le bot voit et fait, pour comprendre un bug
        self._trace: "collections.deque[str]" = collections.deque(maxlen=7200)
        self._commands_sent: Optional[tuple] = None
        self._post_match = False     # match fini, le jeu envoie encore « GAME! » : frames ignorées

    # ------------------------------------------------------------ réglages
    def apply_settings(self) -> None:
        s = self.settings
        self.brain.set_level(level_for(s, self.dda.skill))
        self.brain.style = s.style
        self.brain.drill = s.drill if s.mode == "entrainement" else None
        self.brain.taunt = s.taunt
        if not self.brain.rage:
            self.brain.intangible = s.intangible
        self.brain.punish_tbag = s.punish_tbag
        # il apprend dans tous les modes (le Coaching garde son équilibrage, mais apprend quand même)
        self.brain.learner = self.learner if s.learning else None
        self.status.level_label = self.brain.level.label

    def toggle_pause(self) -> None:
        self.status.paused = not self.status.paused
        if self.status.paused:
            self.gamepad.release()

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
        self._save_learning()
        self.save_trace()
        self.status.running = False
        self.status.message = "Arrêté"

    def _adapt_learning(self, your_char: Optional[str] = None) -> None:
        if self.db is None:
            return
        results = [r[3] for r in self.db.recent_matches(5, your_char)]   # contre CE perso d'abord
        if len(results) < 3:
            results = [r[3] for r in self.db.recent_matches(5)]
        self.status.learning_state = self.learner.adapt(results)

    def _seed_habits(self) -> None:
        if self.db is not None:
            self.brain.habit_seed = self.db.load_habits()
            self.brain.profile.ledge.clear()
            self.brain.profile.defense.clear()
            self.brain.profile.ledge.update(self.brain.habit_seed.get("rebord", {}))
            self.brain.profile.defense.update(self.brain.habit_seed.get("defense", {}))

    def _save_learning(self) -> None:
        if self.db is not None:
            try:
                self.db.save_learner(self.learner)
                self.db.save_attacks(self.attacks)
                self.db.save_physics(self.brain.physics.export())
                return
            except Exception:
                log_error("sauvegarde dans la base")
        try:
            self.learner.save(user_dir() / LEARNER_FILE)
            self.attacks.save(user_dir() / ATTACKS_FILE)
        except OSError:
            pass

    # ------------------------------------------------------------ boucle
    def _make_reader(self):
        if self._reader_factory:
            return self._reader_factory(self.bot_index)
        from .ryujinx import RyujinxReader
        return RyujinxReader(self.bot_index)

    def _detect_slot(self, reader) -> None:
        """Bouge le stick de la manette virtuelle et regarde quel perso réagit."""
        st = self.status
        st.message = "Détection du joueur du bot..."
        score = 0.0
        for direction in (1.0, -1.0, 1.0, -1.0):
            start = reader.wait_next_frame(timeout=0.5)
            if start is None:
                return
            for _ in range(12):
                self.gamepad.send(Pad(lx=direction))
                last = reader.wait_next_frame(timeout=0.5)
                if last is None:
                    return
            self.gamepad.send(NEUTRAL)
            # bot_index actuel : last.bot ; l'autre : last.opp
            score += direction * ((last.bot.x - start.bot.x) - (last.opp.x - start.opp.x))
        if abs(score) < 4:
            return  # personne n'a bougé (pause ? menu ?) : on réessaiera
        if score < 0:
            self.bot_index = 1 - self.bot_index
            reader.bot_index = self.bot_index
        self._slot_known = True
        st.bot_player = self.bot_index + 1
        self.brain.reset()

    def _loop(self) -> None:
        st = self.status
        st.running = True
        st.bot_player = self.bot_index + 1 if self._slot_known else 0
        try:
            reader = self._make_reader()
        except Exception as exc:
            log_error("connexion à Ryujinx")
            st.message = f"Erreur : {exc}"
            st.running = False
            return

        last_combat_time = time.monotonic()
        last_fps_time = time.perf_counter()
        frames_since = 0
        idle_sent = False
        last_save = time.perf_counter()
        try:
            while not self._stop.is_set():
                if getattr(reader, "address", 1) is None:
                    st.message = "Recherche du plugin... (lance un combat)"
                    self.gamepad.release()
                    try:
                        if not reader.find_packet(progress=lambda m: setattr(st, "message", m)):
                            st.message = ("Plugin introuvable : Ryujinx lancé ? mod skyline coché ? "
                                          "combat en cours ?")
                            self._stop.wait(2.0)
                            continue
                    except PermissionError as exc:
                        st.message = str(exc)
                        self._stop.wait(3.0)
                        continue
                    self.brain.reset()

                state = reader.wait_next_frame(timeout=0.25)
                if state is None or not state.in_match:
                    self._post_match = False          # le combat fini a bien quitté l'écran
                    quiet = time.monotonic() - last_combat_time
                    # plus de frames (ou plus « en combat ») : fin du match... ou simple pause.
                    # Fin seulement si une dernière vie est tombée, ou après une longue absence
                    # (temps écoulé, abandon) : une pause ne coupe plus le match en deux.
                    if self.stats.frames > 0 and ((quiet > 2.5 and self.stats.looks_over()) or quiet > MATCH_GONE):
                        if self._end_match():
                            self._after_match(reader)
                        continue
                elif self._post_match:
                    # « GAME! » : le jeu envoie encore quelques frames du match fini ; on ne les compte pas
                    if self._stocks_reset(state):
                        self._post_match = False
                    else:
                        self.gamepad.send(NEUTRAL)
                        continue
                elif self.stats.frames > 600 and self._stocks_reset(state):
                    # nouveau match sans écran entre les deux (revanche rapide) : on clôt l'ancien
                    self._end_match()
                if state is None or st.paused:
                    if not idle_sent:
                        self.gamepad.send(NEUTRAL)
                        idle_sent = True
                    if state is None:
                        st.message = "En attente du jeu (pause / menu)"
                    else:
                        st.message = "En pause (Ctrl+Maj+P pour reprendre)"
                    continue
                idle_sent = False

                if not state.in_match:
                    st.message = "Hors combat (pause ?)"
                    continue
                last_combat_time = time.monotonic()
                if not self._slot_known:
                    self._detect_slot(reader)
                    continue

                if self.settings.mode == "coaching" and self.dda.update(state.bot, state.opp):
                    self.brain.set_level(interpolate(self.dda.skill))
                self._sync_commands(reader, state.frame)
                pad = self.brain.step(state)
                self.gamepad.send(pad)
                self._record(state, pad)
                self.stats.observe(state)
                if self.stats.finished:
                    self._post_match = True
                    if self._end_match():
                        self._after_match(reader)

                frames_since += 1
                st.frames += 1
                now = time.perf_counter()
                if now - last_fps_time >= 0.5:
                    st.fps = frames_since / (now - last_fps_time)
                    frames_since = 0
                    last_fps_time = now
                if now - last_save > 60:
                    self._save_learning()
                    last_save = now
                st.message = "En combat"
                st.doing = self.brain.doing
                st.level_label = self.brain.level.label
                st.bot_percent, st.opp_percent = state.bot.percent, state.opp.percent
                st.bot_stocks, st.opp_stocks = state.bot.stocks, state.opp.stocks
                st.bot_char, st.opp_char = self.brain.char.name, self.brain.opp_char.name
                st.bot_player = self.bot_index + 1
                st.bot_resources = resources_text(state.bot.materials)
                plan = " · ".join(x for x in (self.brain.stage.name, self.brain.matchup.summary) if x)
                habits = self.brain.profile.summary()
                st.opponent_habits = " | ".join(x for x in (plan, habits) if x)
                st.learned = self.learner.updates
                st.attacks_known = len(self.attacks)
        except Exception as exc:  # on affiche l'erreur au lieu de planter en silence
            log_error("boucle du bot")
            st.message = f"Erreur : {type(exc).__name__}: {exc}  (détails : %APPDATA%\\BotSSBU\\erreurs.log)"
        finally:
            self.gamepad.release()
            self._save_learning()
            try:
                for i in (0, 1):
                    reader.set_intangible(i, False)    # on rend le bot normal en quittant
            except Exception:
                pass
            try:
                reader.close()
            except Exception:
                pass
            st.running = False

    def _sync_commands(self, reader, frame: int) -> None:
        """Envoie au plugin l'ordre « intangible » pour le bot (et jamais pour toi), et la lecture des projectiles."""
        want = (self.bot_index, (self.settings.intangible or self.brain.rage) and self._slot_known,
                bool(self.settings.projectiles))
        # on réécrit aussi toutes les 2 s : le jeu a pu être relancé entre-temps
        if want == self._commands_sent and frame % 120:
            return
        setter = getattr(reader, "set_intangible", None)
        if setter is None:
            return
        ok = setter(self.bot_index, want[1]) and setter(1 - self.bot_index, False)
        shots = getattr(reader, "set_read_projectiles", None)
        if shots is not None:
            ok = shots(want[2]) and ok
        self._commands_sent = want if ok else None

    def _record(self, state, pad: Pad) -> None:
        b, o, st = state.bot, state.opp, self.brain.stage
        self._trace.append(
            f"{state.frame};{self.bot_index + 1};{b.x:.1f};{b.y:.1f};{b.vx:.2f};{b.vy:.2f};{int(b.grounded)};"
            f"{int(b.on_ledge)};{int(b.helpless)};{b.jumps_left};{int(b.up_b_available)};0x{b.status:X};"
            f"{b.percent:.0f};{o.x:.1f};{o.y:.1f};0x{o.status:X};{st.edge:.1f};{st.floor:.1f};"
            f"{int(st.offstage(b))};{self.brain.doing};{pad.lx:.2f};{pad.ly:.2f};{int(pad.a)};{int(pad.b)};"
            f"{int(pad.jump)};{int(pad.shield)};{int(pad.grab)}")

    def save_trace(self) -> Optional[Path]:
        """Écrit la boîte noire dans %APPDATA%\\BotSSBU\\trace.csv (ouvrable dans Excel)."""
        if not self._trace:
            return None
        path = user_dir() / TRACE_FILE
        header = ("frame;joueur_bot;x;y;vx;vy;au_sol;rebord;chute_libre;sauts;haut_b;status;pourcent;"
                  "adv_x;adv_y;adv_status;bord_scene;sol;hors_scene;action;stick_x;stick_y;A;B;saut;"
                  "bouclier;grab")
        try:
            path.write_text(header + "\n" + "\n".join(self._trace) + "\n", encoding="utf-8")
        except OSError:
            return None
        return path

    def _after_match(self, reader) -> None:
        """Après le match : passe l'écran des résultats (A), puis nouvelle partie si l'option est cochée."""
        from .menus import MenuPilot
        from .screen import MenuKnowledge
        last = reader.read()
        end_frame = last.frame if last else -1

        def new_match_started() -> bool:
            s = reader.read()
            return s is not None and s.in_match and s.frame > end_frame + 5

        pilot = MenuPilot(self.gamepad, self._stop.is_set, lambda m: setattr(self.status, "message", m))
        knowledge = MenuKnowledge.load(user_dir() / MENUS_FILE)
        if not self.settings.auto_rematch:
            if self.settings.skip_results:
                pilot.leave_results(knowledge, new_match_started)
                if getattr(pilot, "learned", False):
                    knowledge.save(user_dir() / MENUS_FILE)
            return
        if knowledge.ready():
            # il a appris les menus : il regarde l'écran et sait où il est
            pilot.leave_results(knowledge, new_match_started)
            if getattr(pilot, "learned", False):
                knowledge.save(user_dir() / MENUS_FILE)
            pilot.navigate(knowledge, self.settings.char_choice, new_match_started)
            return
        if self.settings.char_choice:
            self.status.message = ("Il garde son perso : montre-lui les menus (onglet Menus) "
                                   "pour qu'il choisisse le sien")
        path = self.settings.random_path if self.settings.random_char else []
        pilot.new_game(path, new_match_started)

    def _stocks_reset(self, state) -> bool:
        """Les vies sont revenues au départ alors que des vies étaient tombées : c'est un nouveau match."""
        st = self.stats
        if not st.start_stocks or st.bot.stocks_lost + st.you.stocks_lost == 0:
            return False
        return state.bot.stocks >= st.start_stocks and state.opp.stocks >= st.start_stocks and (
            st._prev is None or st._prev.bot.stocks + st._prev.opp.stocks < 2 * st.start_stocks)

    def _end_match(self) -> bool:
        """Termine le match en cours : bilan, apprentissage. Renvoie True si c'était un vrai match."""
        if self.stats.frames < 600:      # moins de 10 s : pas un vrai match
            self.stats = MatchStats()
            return False
        self.stats.finish()
        self.save_trace()
        report = self.stats.report()
        try:
            self.stats.save(user_dir() / REPORTS_DIR)
        except OSError:
            pass
        if self.db is not None:
            try:
                bot_kind, opp_kind = self.brain.char.kind, self.brain.opp_char.kind
                match_id = self.db.add_match(self.stats, report, self.brain.level.label, bot_kind, opp_kind,
                                             VERSION)
                self.db.add_journal(match_id, self.brain.journal)
                prof, seed = self.brain.profile, self.brain.habit_seed
                self.db.add_habits("rebord", prof.ledge - Counter(seed.get("rebord", {})), opp_kind)
                self.db.add_habits("defense", prof.defense - Counter(seed.get("defense", {})), opp_kind)
                self._seed_habits()
                self.brain._memory_key = None        # relira la mémoire du matchup, à jour, au prochain match
                self._adapt_learning(self.stats.your_char)
            except Exception:
                log_error("enregistrement du match")
        self.brain.new_journal()
        self.status.last_report = report
        if self._on_report:
            self._on_report(report)
        self.stats = MatchStats()
        self._save_learning()
        if self.settings.slot == "auto":
            self._slot_known = False      # au prochain match, on revérifie qui est le bot
        return True
