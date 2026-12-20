"""Réglages de l'utilisateur, sauvegardés entre deux lancements."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from typing import Optional

from .paths import SETTINGS_FILE, user_dir

MODES = {
    "god": "God Mode (parfait, 0 erreur)",
    "humain": "Human-Like (réaliste)",
    "coaching": "Coaching adaptatif (apprend + s'adapte)",
    "niveau": "Niveau fixe",
    "entrainement": "Entraînement ciblé",
}


@dataclass
class Settings:
    mode: str = "coaching"
    level: str = "moyen"           # pour le mode "niveau"
    style: str = "equilibre"
    drill: Optional[str] = "remontee"
    slot: str = "auto"             # "auto", "1" ou "2"
    layout: str = "nintendo"
    taunt: bool = True             # t-bag après avoir pris une vie
    punish_tbag: bool = True       # t-bag de l'adversaire -> furie (parfait + intouchable)
    auto_rematch: bool = True      # relance une partie tout seul à la fin du match
    skip_results: bool = True      # appuie sur A sur l'écran des résultats (même sans relancer)
    char_choice: str = "aleatoire" # case prise par le bot dans la sélection (vision) ; "" = garder
    random_char: bool = True       # choisit un perso au hasard avant chaque partie
    random_path: list = field(default_factory=list)   # trajet du curseur vers la case « aléatoire »
    intangible: bool = False       # Intouchable : le plugin rend le bot intangible (les coups le traversent)
    projectiles: bool = False      # expérimental : le plugin lit les projectiles (désactivable si le jeu plante)
    learning: bool = True          # apprentissage en direct (God Mode et Coaching)
    overlay: bool = True
    hotkeys: bool = True
    ryujinx_dir: str = ""          # vide = détection automatique

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads((user_dir() / SETTINGS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self) -> None:
        (user_dir() / SETTINGS_FILE).write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False),
                                                encoding="utf-8")
