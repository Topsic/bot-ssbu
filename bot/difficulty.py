"""
Niveaux de difficulté.

Tous les niveaux utilisent le même cerveau ; ce qui change, c'est la vitesse de réaction,
la fréquence des décisions et la probabilité de réussir chaque technique.
Le niveau "Parfait" réagit dès la frame où l'information apparaît en RAM, ne rate aucune
technique et choisit toujours l'option la plus rentable que le cerveau connaît.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Difficulty:
    key: str
    label: str
    reaction_min: int          # frames de retard sur ce que fait l'adversaire (60 = 1 s)
    reaction_max: int
    decision_interval: int     # le bot re-réfléchit en neutre toutes les N frames
    mistake_rate: float        # proba de choisir une action au hasard en neutre
    defend_chance: float       # proba de se protéger d'une attaque qui arrive
    tech_chance: float         # proba de tech au sol
    di_quality: float          # proba de faire la bonne DI
    punish_chance: float       # proba de punir une ouverture
    edgeguard_chance: float    # proba de garder le rebord / punir la remontée
    recovery_skill: float      # proba de bien remonter (sinon remontée maladroite)
    aggression: float          # 0 = attend, 1 = fonce
    stick_noise: float         # imprécision du stick
    reads_habits: bool         # anticipe les habitudes de l'adversaire
    parry: bool                # tente les parades parfaites
    lookahead: int             # frames de prédiction (compense la latence d'entrée)
    mash_rate: float           # proba d'appuyer à chaque frame pour sortir d'une chope


LEVELS = {
    "debutant": Difficulty("debutant", "1 - Débutant", 32, 45, 24, 0.45, 0.10, 0.05, 0.10,
                           0.20, 0.00, 0.60, 0.30, 0.25, False, False, 0, 0.15),
    "facile": Difficulty("facile", "2 - Facile", 22, 32, 14, 0.30, 0.25, 0.20, 0.30,
                         0.40, 0.10, 0.80, 0.45, 0.15, False, False, 0, 0.30),
    "moyen": Difficulty("moyen", "3 - Moyen", 16, 22, 9, 0.18, 0.45, 0.45, 0.50,
                        0.60, 0.30, 0.90, 0.55, 0.08, False, False, 1, 0.50),
    "difficile": Difficulty("difficile", "4 - Difficile", 11, 15, 5, 0.08, 0.70, 0.70, 0.75,
                            0.80, 0.60, 0.97, 0.65, 0.04, True, False, 2, 0.70),
    "expert": Difficulty("expert", "5 - Expert", 6, 9, 3, 0.03, 0.88, 0.90, 0.90,
                         0.93, 0.85, 1.00, 0.70, 0.01, True, False, 2, 0.90),
    "parfait": Difficulty("parfait", "6 - Parfait (0 erreur)", 0, 0, 1, 0.00, 1.00, 1.00,
                          1.00, 1.00, 1.00, 1.00, 0.75, 0.00, True, True, 3, 1.00),
}

DEFAULT_LEVEL = "moyen"


def get_level(key: str) -> Difficulty:
    key = key.lower().strip()
    if key in LEVELS:
        return LEVELS[key]
    for level in LEVELS.values():  # accepte aussi "6", "Parfait"...
        if key in (level.label.lower(), level.label.split(" ")[0]):
            return level
    raise KeyError(f"Difficulté inconnue : {key!r}. Choix : {', '.join(LEVELS)}")
