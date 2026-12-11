"""
Données par personnage.

Les identifiants viennent de FIGHTER_KIND_* (skyline-smash, lua_const.rs), c'est ce que le
plugin écrit dans `fighter_kind`. Le nombre de sauts est lu directement en RAM ; ici on
ajoute ce que la RAM ne dit pas : la qualité de la remontée (portée du haut+B).
"""

from __future__ import annotations

from dataclasses import dataclass

NAMES = {
    0: "Mario", 1: "Donkey Kong", 2: "Link", 3: "Samus", 4: "Samus sombre", 5: "Yoshi",
    6: "Kirby", 7: "Fox", 8: "Pikachu", 9: "Luigi", 10: "Ness", 11: "Captain Falcon",
    12: "Rondoudou", 13: "Peach", 14: "Daisy", 15: "Bowser", 16: "Sheik", 17: "Zelda",
    18: "Dr. Mario", 19: "Pichu", 20: "Falco", 21: "Marth", 22: "Lucina", 23: "Link enfant",
    24: "Ganondorf", 25: "Mewtwo", 26: "Roy", 27: "Chrom", 28: "Mr. Game & Watch",
    29: "Meta Knight", 30: "Pit", 31: "Pit maléfique", 32: "Samus sans armure", 33: "Wario",
    34: "Snake", 35: "Ike", 36: "Carapuce", 37: "Herbizarre", 38: "Dracaufeu", 39: "Diddy Kong",
    40: "Lucas", 41: "Sonic", 42: "King Dadidou", 43: "Olimar", 44: "Lucario", 45: "R.O.B.",
    46: "Link cartoon", 47: "Wolf", 48: "Villageois", 49: "Mega Man", 50: "Entraîneuse Wii Fit",
    51: "Harmonie & Luma", 52: "Little Mac", 53: "Amphinobi", 54: "Palutena", 55: "Pac-Man",
    56: "Daraen", 57: "Shulk", 58: "Bowser Jr.", 59: "Duo Duck Hunt", 60: "Ryu", 61: "Ken",
    62: "Cloud", 63: "Corrin", 64: "Bayonetta", 65: "Inkling", 66: "Ridley", 67: "Simon",
    68: "Richter", 69: "King K. Rool", 70: "Marie", 71: "Félinferno", 72: "Boxeur Mii",
    73: "Épéiste Mii", 74: "Tireur Mii", 75: "Ice Climbers", 81: "Plante Piranha", 82: "Joker",
    83: "Héros", 84: "Banjo & Kazooie", 85: "Terry", 86: "Byleth", 87: "Min Min", 88: "Steve",
    89: "Sephiroth", 90: "Pyra", 91: "Mythra", 92: "Kazuya", 93: "Sora",
    76: "Ice Climbers (Nana)", 112: "Herbizarre", 113: "Dracaufeu", 111: "Carapuce",
    114: "Dresseur de Pokémon",
}

# multiplicateur de la portée de remontée (1.0 = moyenne)
EXCELLENT_RECOVERY = {6, 12, 13, 14, 17, 25, 29, 30, 31, 33, 34, 45, 48, 51, 54, 55, 65, 70, 28,
                      41, 84, 93, 88}   # 88 : Steve (élytres + blocs)
POOR_RECOVERY = {11, 18, 24, 26, 27, 52, 60, 61, 62, 67, 68, 71, 75, 85, 92, 2, 23, 46}
# Spécial côté qui fait avancer en l'air : sert à revenir de loin horizontalement.
# Fox, Pikachu, Luigi, Captain Falcon, Falco, Ike, Diddy Kong, Sonic, Wolf, Little Mac, Pichu, Joker, Steve
SIDE_B_RECOVERY = {7, 8, 9, 11, 20, 35, 39, 41, 47, 52, 19, 82}   # pas Steve : son wagonnet tombe dans le vide


@dataclass(frozen=True)
class CharacterProfile:
    kind: int
    name: str
    recovery: float   # multiplicateur de portée du haut+B
    side_b: bool = False   # le spécial côté aide à revenir horizontalement


def profile(kind: int) -> CharacterProfile:
    if kind in EXCELLENT_RECOVERY:
        rec = 1.5
    elif kind in POOR_RECOVERY:
        rec = 0.7
    else:
        rec = 1.0
    return CharacterProfile(kind, NAMES.get(kind, f"Perso #{kind}"), rec, kind in SIDE_B_RECOVERY)
