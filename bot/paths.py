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
REPORTS_DIR = "bilans"
