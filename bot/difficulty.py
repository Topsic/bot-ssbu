"""
Niveaux de difficulté et modes de comportement.

Tous les niveaux utilisent le même cerveau ; ce qui change, c'est la vitesse de réaction,
la fréquence des décisions et la probabilité de réussir chaque technique.

Modes (cahier des charges) :
- God Mode        = niveau "parfait" : réaction 0 frame, aucune erreur d'exécution.
- Human-Like      = niveau "humain"  : réaction 12-18 frames, erreurs de spacing, combos sous-optimaux.
- Coaching adapt. = niveau calculé en continu par le DDA (voir dda.py) + apprentissage en direct.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace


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
    stick_noise: float         # imprécision du stick (erreurs de spacing)
    reads_habits: bool         # anticipe les habitudes de l'adversaire
    parry: bool                # tente les parades parfaites
    lookahead: int             # frames de prédiction (compense la latence d'entrée)
    mash_rate: float           # proba d'appuyer à chaque frame pour sortir d'une chope
    combo_quality: float       # proba de choisir LA meilleure punition (sinon une correcte)


LEVELS = {
    "debutant": Difficulty("debutant", "1 - Débutant", 32, 45, 24, 0.45, 0.10, 0.05, 0.10,
                           0.20, 0.00, 0.60, 0.30, 0.25, False, False, 0, 0.15, 0.20),
    "facile": Difficulty("facile", "2 - Facile", 22, 32, 14, 0.30, 0.25, 0.20, 0.30,
                         0.40, 0.10, 0.80, 0.45, 0.15, False, False, 0, 0.30, 0.40),
    "moyen": Difficulty("moyen", "3 - Moyen", 16, 22, 9, 0.18, 0.45, 0.45, 0.50,
                        0.60, 0.30, 0.90, 0.55, 0.08, False, False, 1, 0.50, 0.60),
    "difficile": Difficulty("difficile", "4 - Difficile", 11, 15, 5, 0.08, 0.70, 0.70, 0.75,
                            0.80, 0.60, 0.97, 0.65, 0.04, True, False, 2, 0.70, 0.80),
    "expert": Difficulty("expert", "5 - Expert", 6, 9, 3, 0.03, 0.88, 0.90, 0.90,
                         0.93, 0.85, 1.00, 0.70, 0.01, True, False, 2, 0.90, 0.95),
    "parfait": Difficulty("parfait", "6 - Parfait / God Mode", 0, 0, 1, 0.00, 1.00, 1.00,
                          1.00, 1.00, 1.00, 1.00, 0.75, 0.00, True, True, 3, 1.00, 1.00),
}

# Human-Like : un bon joueur humain (réaction 200-300 ms, imprécis, combos pas toujours optimaux)
HUMAN = Difficulty("humain", "Human-Like (12-18 frames)", 12, 18, 6, 0.10, 0.60, 0.72, 0.65,
                   0.75, 0.45, 0.95, 0.60, 0.11, True, False, 1, 0.60, 0.55)

ORDER = list(LEVELS)
DEFAULT_LEVEL = "moyen"


def get_level(key: str) -> Difficulty:
    key = key.lower().strip()
    if key in LEVELS:
        return LEVELS[key]
    if key in ("humain", "human", "human-like"):
        return HUMAN
    if key in ("god", "godmode", "god mode"):
        return LEVELS["parfait"]
    for level in LEVELS.values():  # accepte aussi "6", "Parfait"...
        if key in (level.label.lower(), level.label.split(" ")[0]):
            return level
    raise KeyError(f"Difficulté inconnue : {key!r}. Choix : {', '.join(LEVELS)}, humain")


def interpolate(skill: float) -> Difficulty:
    """Niveau continu : 0.0 = Débutant, 1.0 = Parfait. Utilisé par le coaching adaptatif."""
    skill = max(0.0, min(1.0, skill))
    pos = skill * (len(ORDER) - 1)
    i = min(int(pos), len(ORDER) - 2)
    t = pos - i
    lo, hi = LEVELS[ORDER[i]], LEVELS[ORDER[i + 1]]
    values = {}
    for f in fields(Difficulty):
        a, b = getattr(lo, f.name), getattr(hi, f.name)
        if isinstance(a, bool):
            values[f.name] = b if t >= 0.5 else a
        elif isinstance(a, int):
            values[f.name] = round(a + (b - a) * t)
        elif isinstance(a, float):
            values[f.name] = a + (b - a) * t
    return replace(lo, key="adaptatif", label=f"Adaptatif ({skill:.0%})", **values)
