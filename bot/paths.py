"""Emplacements des fichiers (fonctionne aussi dans la version .exe)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def app_root() -> Path:
    """Dossier des ressources livrées (plugin/, README...)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def user_dir() -> Path:
    """Dossier des données perso : réglages, apprentissage, bilans de match."""
    base = Path(os.environ.get("APPDATA", Path.home())) / "BotSSBU"
    base.mkdir(parents=True, exist_ok=True)
    return base


SETTINGS_FILE = "reglages.json"
LEARNER_FILE = "apprentissage.json"
MENUS_FILE = "menus.json"
ATTACKS_FILE = "attaques.json"
REPORTS_DIR = "bilans"
ERRORS_FILE = "erreurs.log"
TRACE_FILE = "trace.csv"


def log_error(where: str) -> Path:
    """Ajoute l'exception en cours (avec la trace complète) au journal des erreurs et renvoie son chemin."""
    import datetime
    import traceback

    path = user_dir() / ERRORS_FILE
    try:
        with path.open("a", encoding="utf-8") as f:
            f.write(f"\n===== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} - {where} =====\n")
            f.write(traceback.format_exc())
    except OSError:
        pass
    return path


def show_error(message: str) -> None:
    """Boîte de dialogue Windows (marche même sans console ni Tk)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "Bot SSBU - erreur", 0x10)
    else:
        print(message, file=sys.stderr)
