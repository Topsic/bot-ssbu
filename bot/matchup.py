"""
Ce que le bot sait de chaque perso AVANT de jouer : sa remontée, son poids, sa façon de jouer.

La physique exacte (gravité, hauteur du haut+B...) est mesurée en jouant (physics.py). Ici, ce que
la RAM ne dit pas : le GENRE de remontée (grappin, téléportation, charge, PK Thunder...), donc comment
la contrer, et le profil du perso (poids, projectiles, épée) pour adapter le plan de jeu au matchup.

Les identifiants sont ceux de characters.NAMES (FIGHTER_KIND_*).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

# ------------------------------------------------------------------ remontées
# vertical  : haut+B qui monte (presque) droit, prévisible : on peut aller le chercher bas
# faible    : remontée courte ET prévisible : sortir le chercher est très rentable
# grappin   : s'accroche au rebord de loin (chope en l'air) : tenir le rebord / 2-frame
# teleport  : réapparaît où il veut, souvent sur la scène : attendre son atterrissage (gros lag)
# charge    : se charge sur place avant de partir (Fox, Falco, Wolf...) : le frapper pendant la charge
# thunder   : PK Thunder, il pilote une boule qui le lance : le frapper pendant qu'il la pilote
# multi     : plusieurs sauts / plane / vole longtemps : ne pas le poursuivre loin, garder le rebord
# long      : remontée très longue (vol, ballons, véhicule) : garder le rebord, punir l'arrivée
RECOVERY: Dict[int, str] = {
    0: "vertical", 1: "vertical", 2: "faible", 3: "grappin", 4: "grappin", 5: "multi", 6: "multi",
    7: "charge", 8: "teleport", 9: "vertical", 10: "thunder", 11: "faible", 12: "multi", 13: "multi",
    14: "multi", 15: "vertical", 16: "teleport", 17: "teleport", 18: "vertical", 19: "teleport",
    20: "charge", 21: "vertical", 22: "vertical", 23: "grappin", 24: "faible", 25: "teleport",
    26: "vertical", 27: "faible", 28: "vertical", 29: "multi", 30: "multi", 31: "multi", 32: "grappin",
    33: "long", 34: "long", 35: "vertical", 36: "vertical", 37: "grappin", 38: "multi", 39: "charge",
    40: "thunder", 41: "vertical", 42: "multi", 43: "long", 44: "charge", 45: "long", 46: "grappin",
    47: "charge", 48: "long", 49: "vertical", 50: "vertical", 51: "long", 52: "faible", 53: "long",
    54: "teleport", 55: "grappin", 56: "vertical", 57: "grappin", 58: "long", 59: "long",
    60: "faible", 61: "faible", 62: "vertical", 63: "long", 64: "multi", 65: "vertical", 66: "multi",
    67: "faible", 68: "faible", 69: "long", 70: "long", 71: "faible", 72: "vertical", 73: "vertical",
    74: "vertical", 75: "faible", 81: "long", 82: "grappin", 83: "long", 84: "vertical", 85: "faible",
    86: "grappin", 87: "grappin", 88: "long", 89: "long", 90: "faible", 91: "vertical", 92: "faible",
    93: "multi", 76: "faible", 111: "vertical", 112: "grappin", 113: "multi", 114: "vertical",
}

# Comment le contrer quand il revient (lu par la garde du rebord du cerveau)
EDGEGUARD = {
    "vertical": "aller_bas",      # il remonte droit sous le rebord : aérien bas ou smash bas
    "faible": "aller_loin",       # il revient de près et mal : sortir le chercher
    "grappin": "tenir_rebord",    # grappin = s'accrocher : 2-frame au moment où il s'accroche
    "teleport": "attendre",       # il arrive sur la scène : punir l'atterrissage
    "charge": "frapper_charge",   # il se charge sur place : c'est le moment de le frapper
    "thunder": "frapper_charge",  # il pilote sa boule, immobile : idem
    "multi": "attendre",          # trop de sauts : on ne le poursuit pas loin
    "long": "tenir_rebord",       # il reviendra : on l'attend au rebord
}

# ------------------------------------------------------------------ poids (Ultimate)
WEIGHT: Dict[int, float] = {
    0: 98, 1: 127, 2: 104, 3: 108, 4: 108, 5: 104, 6: 79, 7: 77, 8: 79, 9: 97, 10: 94, 11: 104,
    12: 68, 13: 89, 14: 89, 15: 135, 16: 78, 17: 85, 18: 98, 19: 62, 20: 82, 21: 90, 22: 90,
    23: 88, 24: 118, 25: 79, 26: 95, 27: 95, 28: 75, 29: 80, 30: 96, 31: 96, 32: 75, 33: 107,
    34: 106, 35: 107, 36: 65, 37: 84, 38: 116, 39: 90, 40: 94, 41: 94, 42: 127, 43: 79, 44: 92,
    45: 106, 46: 91, 47: 92, 48: 92, 49: 102, 50: 96, 51: 82, 52: 87, 53: 88, 54: 91, 55: 95,
    56: 95, 57: 97, 58: 108, 59: 86, 60: 103, 61: 101, 62: 100, 63: 98, 64: 81, 65: 94, 66: 107,
    67: 107, 68: 107, 69: 133, 70: 88, 71: 116, 72: 94, 73: 100, 74: 95, 75: 88, 81: 112, 82: 93,
    83: 101, 84: 106, 85: 108, 86: 97, 87: 104, 88: 92, 89: 79, 90: 98, 91: 92, 92: 113, 93: 85,
}

# lance des projectiles (zoneur) : on ne le laisse pas tirer de loin, on va au contact
ZONERS = {3, 4, 2, 23, 46, 34, 48, 49, 59, 55, 67, 68, 70, 74, 83, 87, 20, 7, 47, 8, 19, 56, 16, 43,
          51, 69, 81, 10, 40, 44, 65, 63}
# épée / grande portée : on reste juste hors de sa portée et on punit ses coups dans le vide
SWORDS = {21, 22, 26, 27, 35, 62, 57, 63, 86, 89, 90, 91, 73, 2, 23, 46, 31, 30, 29, 87, 83}
# lourds qui punissent fort chaque erreur : on prend moins de risques
HEAVY_HITTERS = {15, 69, 1, 24, 42, 66, 71, 92, 38, 35, 81}
# corps-à-corps rapides : ils veulent venir au contact, le bouclier et le recul paient
RUSHDOWN = {7, 20, 11, 16, 41, 65, 82, 85, 60, 61, 47, 8, 19, 52, 29, 89}


@dataclass(frozen=True)
class Matchup:
    opp_recovery: str = "vertical"   # genre de remontée de l'adversaire
    own_recovery: str = "vertical"   # genre de remontée du bot
    edgeguard: str = "aller_bas"     # tactique de garde du rebord contre lui
    kill_factor: float = 1.0         # > 1 : il est lourd, il meurt plus tard
    aggression: float = 0.0          # à ajouter à l'agressivité du niveau
    chase: float = 1.0               # envie d'aller le chercher hors de la scène
    summary: str = ""


def recovery_of(kind: int) -> str:
    return RECOVERY.get(kind, "vertical")


def plan(bot_kind: int, opp_kind: int) -> Matchup:
    """Le plan de jeu pour CE perso contre CE perso."""
    opp_rec, own_rec = recovery_of(opp_kind), recovery_of(bot_kind)
    w_opp = WEIGHT.get(opp_kind, 98.0)
    w_bot = WEIGHT.get(bot_kind, 98.0)
    kill = max(0.8, min(1.25, (w_opp / 98.0) ** 0.6))
    aggr, notes = 0.0, []
    if opp_kind in ZONERS:
        aggr += 0.15
        notes.append("il zone : contact")
    if opp_kind in SWORDS:
        aggr -= 0.05
        notes.append("épée : hors de portée, punit")
    if opp_kind in RUSHDOWN:
        aggr -= 0.05
        notes.append("rushdown : bouclier, recul")
    if opp_kind in HEAVY_HITTERS and w_bot < 90:
        aggr -= 0.08
        notes.append("il tue tôt : prudent")
    if w_opp >= 110:
        aggr += 0.05      # un lourd est une grosse cible : on combote
    chase = {"faible": 1.4, "vertical": 1.15, "charge": 1.2, "thunder": 1.2, "grappin": 0.9,
             "teleport": 0.6, "multi": 0.5, "long": 0.7}.get(opp_rec, 1.0)
    if own_rec in ("faible",):
        chase *= 0.7      # sa propre remontée est mauvaise : il ne s'éloigne pas trop de la scène
    elif own_rec in ("multi", "long"):
        chase *= 1.2
    notes.insert(0, f"sa remontée : {opp_rec} -> {EDGEGUARD.get(opp_rec, 'aller_bas').replace('_', ' ')}")
    return Matchup(opp_rec, own_rec, EDGEGUARD.get(opp_rec, "aller_bas"), kill, aggr, chase,
                   " · ".join(notes))
