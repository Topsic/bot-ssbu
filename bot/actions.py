"""
Bibliothèque d'actions : chaque action est une suite d'états de manette, une par frame.

`d` est toujours la direction horizontale visée (+1 = droite, -1 = gauche).
Contrôles SSBU par défaut : A attaque, B spécial, X saut, R chope, ZR bouclier,
stick C = attaques smash au sol / aériennes en l'air.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from .gamepad import NEUTRAL, Pad


@dataclass
class Action:
    name: str
    frames: List[Pad] = field(default_factory=list)
    interruptible: bool = True   # une défense urgente peut l'annuler
    index: int = 0

    @property
    def done(self) -> bool:
        return self.index >= len(self.frames)

    def next_pad(self) -> Pad:
        pad = self.frames[self.index]
        self.index += 1
        return pad


def _seq(*parts) -> List[Pad]:
    out: List[Pad] = []
    for pad, count in parts:
        out.extend([pad] * count)
    return out


# --- déplacements -----------------------------------------------------------
def idle(n: int = 1) -> Action:
    return Action("attente", _seq((NEUTRAL, n)))


def walk(d: float, n: int = 6) -> Action:
    return Action("marche", _seq((Pad(lx=0.55 * d), n)))


def dash(d: float, n: int = 8) -> Action:
    return Action("course", _seq((Pad(lx=d), n)))


def jump(d: float = 0.0, full: bool = True) -> Action:
    hold = 6 if full else 1
    return Action("saut", _seq((Pad(jump=True, lx=0.6 * d), hold), (Pad(lx=0.6 * d), 4)))


def double_jump(d: float) -> Action:
    # relâcher puis réappuyer : le jeu exige un nouvel appui
    return Action("double saut", _seq((Pad(lx=d), 1), (Pad(jump=True, lx=d), 3), (Pad(lx=d), 3)),
                  interruptible=False)


def fast_fall() -> Action:
    return Action("fast fall", _seq((Pad(ly=-1.0), 2), (NEUTRAL, 1)))


def jump_to_platform(d: float, dy: float, drift: float = 1.0) -> Action:
    """Monter sur une plateforme dy plus haut : saut court, saut complet ou saut + double saut."""
    lx = drift * d
    if dy <= 16:
        frames = _seq((Pad(jump=True, lx=lx), 1), (Pad(lx=lx), 22))
    elif dy <= 34:
        frames = _seq((Pad(jump=True, lx=lx), 6), (Pad(lx=lx), 24))
    else:
        frames = _seq((Pad(jump=True, lx=lx), 6), (Pad(lx=lx), 10), (Pad(lx=lx), 1),
                      (Pad(jump=True, lx=lx), 3), (Pad(lx=lx), 22))
    return Action("monte sur la plateforme", frames)


def platform_drop() -> Action:
    """Traverser une plateforme fine (bas rapide)."""
    return Action("descend de la plateforme", _seq((Pad(ly=-1.0), 3), (NEUTRAL, 4)))


def drift(d: float, n: int = 1) -> Action:
    return Action("dérive", _seq((Pad(lx=d), n)))


# --- attaques au sol ----------------------------------------------------------
def jab() -> Action:
    return Action("jab", _seq((Pad(a=True), 2), (NEUTRAL, 2)))


def ftilt(d: float) -> Action:
    return Action("tilt avant", _seq((Pad(lx=0.5 * d, a=True), 2), (NEUTRAL, 2)))


def utilt() -> Action:
    return Action("tilt haut", _seq((Pad(ly=0.5, a=True), 2), (NEUTRAL, 2)))


def dtilt(d: float) -> Action:
    return Action("tilt bas", _seq((Pad(lx=0.2 * d, ly=-0.6), 1), (Pad(lx=0.2 * d, ly=-0.6, a=True), 2),
                                    (NEUTRAL, 2)))


# Smash : stick « claqué » à fond + A dans la même frame (marche quel que soit le réglage du stick C).
# Garder A enfoncé charge le smash (jusqu'à ~60 frames dans le jeu).
def fsmash(d: float, charge: int = 0) -> Action:
    return Action("smash avant" + (" chargé" if charge else ""),
                  _seq((NEUTRAL, 1), (Pad(lx=d, a=True), 2 + charge), (NEUTRAL, 2)), interruptible=False)


def usmash(charge: int = 0) -> Action:
    # vers le haut, le stick ferait sauter (saut au stick) : on passe par le stick C, A tenu pour charger
    return Action("smash haut" + (" chargé" if charge else ""),
                  _seq((Pad(cy=1.0), 3), (Pad(cy=1.0, a=bool(charge)), charge), (NEUTRAL, 2)),
                  interruptible=False)


def dsmash(charge: int = 0) -> Action:
    return Action("smash bas" + (" chargé" if charge else ""),
                  _seq((NEUTRAL, 1), (Pad(ly=-1.0, a=True), 2 + charge), (NEUTRAL, 2)), interruptible=False)


def dash_attack(d: float, run: int = 5) -> Action:
    return Action("attaque en course", _seq((Pad(lx=d), run), (Pad(lx=d, a=True), 2), (NEUTRAL, 2)),
                  interruptible=False)


def grab() -> Action:
    return Action("chope", _seq((Pad(grab=True), 2), (NEUTRAL, 2)), interruptible=False)


def dash_grab(d: float, run: int = 5) -> Action:
    return Action("chope en course", _seq((Pad(lx=d), run), (Pad(lx=d, grab=True), 2), (NEUTRAL, 2)),
                  interruptible=False)


def throw(dx: float, dy: float) -> Action:
    return Action("projection", _seq((Pad(lx=dx, ly=dy), 3), (NEUTRAL, 2)), interruptible=False)


def pummel() -> Action:
    return Action("coup en chope", _seq((Pad(a=True), 1), (NEUTRAL, 3)), interruptible=False)


# --- aériens ------------------------------------------------------------------
def _aerial_stick(kind: str, d: float, facing: float):
    """kind = nair | uair | dair | toward (fair ou bair selon le sens, vers la cible d)."""
    if kind == "toward":
        return ("fair" if d * facing > 0 else "bair"), d, 0.0
    return kind, 0.0, {"nair": 0.0, "uair": 1.0, "dair": -1.0}[kind]


def aerial(kind: str, d: float, facing: float, short: bool = True, drift_dir: float = 0.0,
           fastfall: bool = True) -> Action:
    """Saut (court ou complet) + aérien au stick C."""
    kind, sx, sy = _aerial_stick(kind, d, facing)
    hold = 1 if short else 6
    frames = _seq((Pad(jump=True), hold), (Pad(lx=drift_dir), 4 - min(hold, 3)))
    if kind == "nair":
        frames += _seq((Pad(lx=drift_dir, a=True), 1))
    else:
        frames += _seq((Pad(lx=drift_dir, cx=sx, cy=sy), 2))
    frames += _seq((Pad(lx=drift_dir), 8 if short else 16))
    if fastfall:
        frames += _seq((Pad(lx=drift_dir, ly=-1.0), 2))
    frames += _seq((Pad(lx=drift_dir), 4))
    return Action(f"{'saut court' if short else 'saut'} + {kind}", frames, interruptible=False)


def air_attack(kind: str, d: float, facing: float = 1.0) -> Action:
    """Aérien déjà en l'air (pas de saut)."""
    kind, sx, sy = _aerial_stick(kind, d, facing)
    if kind == "nair":
        return Action("nair", _seq((Pad(a=True), 1), (NEUTRAL, 3)), interruptible=False)
    return Action(kind, _seq((Pad(cx=sx, cy=sy), 2), (NEUTRAL, 2)), interruptible=False)


# --- spéciaux / remontée --------------------------------------------------------
def up_b(d: float, angle: float = 0.45) -> Action:
    """angle : part horizontale du stick (0 = tout droit vers le haut, 1 = presque à l'horizontale).
    Beaucoup de haut+B s'orientent (Fox, Pikachu, Mewtwo, Sheik...) : on vise le rebord."""
    angle = max(0.0, min(1.0, angle))
    return Action("remontée (haut+B)",
                  _seq((Pad(lx=angle * d, ly=1.0, b=True), 2), (Pad(lx=d, ly=1.0 - 0.7 * angle), 6),
                       (Pad(lx=d), 6)),
                  interruptible=False)


def side_b_recovery(d: float) -> Action:
    return Action("remontée (spécial côté)", _seq((Pad(lx=d, b=True), 2), (Pad(lx=d), 12)),
                  interruptible=False)


def side_b(d: float) -> Action:
    return Action("spécial côté", _seq((Pad(lx=d, b=True), 2), (Pad(lx=d), 4)), interruptible=False)


def neutral_b() -> Action:
    return Action("spécial neutre", _seq((Pad(b=True), 2), (NEUTRAL, 4)), interruptible=False)


def down_b() -> Action:
    """Steve : pose un bloc (sous lui en l'air, devant lui au sol)."""
    return Action("pose un bloc", _seq((Pad(ly=-1.0, b=True), 2), (NEUTRAL, 4)), interruptible=False)


def mine(frames: int = 36) -> Action:
    """Steve : mine (B maintenu) pour récupérer bois, pierre, fer..."""
    return Action("mine", _seq((Pad(b=True), frames), (NEUTRAL, 2)), interruptible=True)


def minecart(d: float) -> Action:
    """Steve : wagonnet (spécial côté), lancé vers l'adversaire."""
    return Action("wagonnet", _seq((Pad(lx=d, b=True), 2), (Pad(lx=d), 20)), interruptible=False)


def air_dodge(dx: float, dy: float) -> Action:
    return Action("esquive aérienne", _seq((Pad(lx=dx, ly=dy, shield=True), 2), (Pad(lx=dx, ly=dy), 3)),
                  interruptible=False)


# --- défense --------------------------------------------------------------------
def shield(n: int = 1) -> Action:
    return Action("bouclier", _seq((Pad(shield=True), n)))


def parry() -> Action:
    """Relâcher le bouclier juste avant l'impact = parade parfaite (Ultimate)."""
    return Action("parade parfaite", _seq((NEUTRAL, 3)), interruptible=False)


def spot_dodge() -> Action:
    return Action("esquive sur place", _seq((Pad(shield=True, ly=-1.0), 2), (NEUTRAL, 2)),
                  interruptible=False)


def roll(d: float) -> Action:
    return Action("roulade", _seq((Pad(shield=True, lx=d), 2), (NEUTRAL, 2)), interruptible=False)


def oos_aerial(kind: str, d: float, facing: float) -> Action:
    """Hors bouclier : saut (annule le bouclier, pas de lag) puis aérien."""
    act = aerial(kind, d, facing, short=True, drift_dir=0.0, fastfall=False)
    act.frames[0] = act.frames[0].copy(shield=True)
    act.name = "hors bouclier : " + act.name
    return act


def oos_grab() -> Action:
    """Chope hors bouclier (R pendant le bouclier)."""
    return Action("hors bouclier : chope", _seq((Pad(shield=True, grab=True), 2), (NEUTRAL, 2)),
                  interruptible=False)


def oos_up_b() -> Action:
    return Action("hors bouclier : haut+B", _seq((Pad(shield=True, ly=1.0, b=True), 2), (NEUTRAL, 6)),
                  interruptible=False)


def tech(d: float = 0.0) -> Action:
    return Action("tech", _seq((Pad(shield=True, lx=d), 2), (Pad(lx=d), 2)), interruptible=False)


def mash(step: int) -> Pad:
    side = 1.0 if step % 2 else -1.0
    return Pad(lx=side, a=step % 2 == 0, b=step % 2 == 1)


# --- rebord ---------------------------------------------------------------------
def ledge_getup(d: float) -> Action:
    return Action("remontée normale", _seq((Pad(lx=d), 2), (NEUTRAL, 2)), interruptible=False)


def ledge_jump() -> Action:
    return Action("saut du rebord", _seq((Pad(jump=True), 3), (NEUTRAL, 2)), interruptible=False)


def ledge_roll() -> Action:
    return Action("roulade du rebord", _seq((Pad(shield=True), 2), (NEUTRAL, 2)), interruptible=False)


def ledge_attack() -> Action:
    return Action("attaque du rebord", _seq((Pad(a=True), 2), (NEUTRAL, 2)), interruptible=False)


def ledge_drop_aerial(d: float, kind: str = "nair") -> Action:
    """Lâcher le rebord, double saut vers la scène, aérien."""
    frames = _seq((Pad(lx=-d), 2), (NEUTRAL, 1), (Pad(jump=True, lx=d), 2), (Pad(lx=d), 2))
    frames += air_attack(kind, d, d).frames
    return Action("lâcher + aérien", frames, interruptible=False)


# --- au sol après une chute -------------------------------------------------------
def getup_roll(d: float) -> Action:
    return Action("relevé roulade", _seq((Pad(lx=d), 2), (NEUTRAL, 2)), interruptible=False)


def getup_attack() -> Action:
    return Action("relevé attaque", _seq((Pad(a=True), 2), (NEUTRAL, 2)), interruptible=False)


def getup() -> Action:
    return Action("relevé", _seq((Pad(ly=1.0), 2), (NEUTRAL, 2)), interruptible=False)


# --- techniques « de fou » (style Fou) --------------------------------------------
def dash_dance(d: float, times: int = 3) -> Action:
    """Course avant / arrière très rapide : illisible pour l'adversaire."""
    frames: List[Pad] = []
    for i in range(times):
        frames += _seq((Pad(lx=d if i % 2 == 0 else -d), 4))
    return Action("dash dance", frames)


def rar_bair(d: float) -> Action:
    """RAR : on court à l'opposé, on se retourne en sautant et on frappe en arrière (bair) vers la cible."""
    frames = _seq((Pad(lx=-d), 5), (Pad(lx=d), 1), (Pad(jump=True, lx=d), 1), (Pad(lx=d), 3),
                  (Pad(lx=d, cx=d), 2), (Pad(lx=d), 10), (Pad(lx=d, ly=-1.0), 2), (NEUTRAL, 3))
    return Action("RAR bair", frames, interruptible=False)


def double_nair(drift_dir: float) -> Action:
    """Saut court + deux nairs avant de retomber."""
    frames = _seq((Pad(jump=True), 1), (Pad(lx=drift_dir), 2), (Pad(lx=drift_dir, a=True), 1),
                  (Pad(lx=drift_dir), 11), (Pad(lx=drift_dir, a=True), 1), (Pad(lx=drift_dir), 8),
                  (Pad(lx=drift_dir, ly=-1.0), 2), (NEUTRAL, 3))
    return Action("double nair", frames, interruptible=False)


def jc_usmash(d: float, run: int = 6) -> Action:
    """Course puis smash haut annulé par le saut (JC up smash) : le smash part en glissant."""
    frames = _seq((Pad(lx=d), run), (Pad(jump=True), 1), (Pad(cy=1.0), 3), (NEUTRAL, 2))
    return Action("JC smash haut", frames, interruptible=False)


def ff_dair(d: float) -> Action:
    """Saut complet, dair et fast fall : on s'écrase sur l'adversaire."""
    frames = _seq((Pad(jump=True, lx=0.5 * d), 6), (Pad(lx=0.5 * d), 6), (Pad(lx=0.3 * d, cy=-1.0), 2),
                  (Pad(lx=0.3 * d), 2), (Pad(lx=0.3 * d, ly=-1.0), 3), (Pad(lx=0.3 * d), 10), (NEUTRAL, 2))
    return Action("dair fast fall", frames, interruptible=False)


def taunt() -> Action:
    return Action("nargue", _seq((Pad(taunt=True), 2), (NEUTRAL, 2)), interruptible=False)
