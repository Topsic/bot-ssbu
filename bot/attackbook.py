"""
Mémoire des attaques : le bot apprend chaque attaque de chaque perso en la regardant.

Le plugin donne les hitboxes exactes à chaque frame. Pour chaque (perso, attaque), on retient :
- la frame de l'animation où la première hitbox sort (« startup ») ;
- sa portée devant / derrière / en haut / en bas, mesurée par rapport au perso et à son orientation ;
- ses dégâts.

Ensuite, dès la 1re frame d'une attaque déjà vue, le bot sait si elle va le toucher et dans combien de
frames : il esquive ou bouclier AVANT que la hitbox apparaisse, au lieu de réagir après coup.
Tout est sauvegardé (%APPDATA%\\BotSSBU\\attaques.json) : plus vous jouez, plus il connaît le roster.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Optional

from . import constants as S
from .telemetry import Fighter

# Une attaque smash chargée est la même attaque que sa version relâchée.
_SMASH_OF = {S.ATTACK_S4_START: S.ATTACK_S4, S.ATTACK_S4_HOLD: S.ATTACK_S4,
             S.ATTACK_LW4_START: S.ATTACK_LW4, S.ATTACK_LW4_HOLD: S.ATTACK_LW4,
             S.ATTACK_HI4_START: S.ATTACK_HI4, S.ATTACK_HI4_HOLD: S.ATTACK_HI4}


@dataclass
class AttackInfo:
    startup: float          # frame de l'animation où la 1re hitbox sort
    front: float            # portée devant le perso
    back: float             # portée derrière
    up: float               # portée au-dessus des pieds
    down: float             # portée sous les pieds (négatif = sous le sol)
    damage: float
    seen: int = 1


def _key(kind: int, status: int) -> str:
    return f"{kind}:{_SMASH_OF.get(status, status)}"


class AttackBook:
    def __init__(self) -> None:
        self.attacks: Dict[str, AttackInfo] = {}

    def __len__(self) -> int:
        return len(self.attacks)

    # ------------------------------------------------------------ apprentissage
    def observe(self, f: Fighter) -> None:
        if not f.hitboxes or f.status in S.NOT_IN_PLAY:
            return
        key = _key(f.kind, f.status)
        face = f.facing or 1.0
        front = max(max((h.x1 - f.x) * face, (h.x2 - f.x) * face) + h.radius for h in f.hitboxes)
        back = max(max(-(h.x1 - f.x) * face, -(h.x2 - f.x) * face) + h.radius for h in f.hitboxes)
        up = max(max(h.y1, h.y2) - f.y + h.radius for h in f.hitboxes)
        down = min(min(h.y1, h.y2) - f.y - h.radius for h in f.hitboxes)
        dmg = max(h.damage for h in f.hitboxes)
        info = self.attacks.get(key)
        if info is None:
            self.attacks[key] = AttackInfo(f.action_frame, front, back, up, down, dmg)
            return
        info.startup = min(info.startup, f.action_frame)
        info.front, info.back = max(info.front, front), max(info.back, back)
        info.up, info.down = max(info.up, up), min(info.down, down)
        info.damage = max(info.damage, dmg)
        info.seen += 1

    # ------------------------------------------------------------ prédiction
    def get(self, kind: int, status: int) -> Optional[AttackInfo]:
        return self.attacks.get(_key(kind, status))

    def reach(self, kind: int, status: int) -> Optional[float]:
        """Portée réelle d'un coup (épée comprise : c'est la hitbox, pas le corps, qui compte)."""
        info = self.get(kind, status)
        return info.front if info is not None else None

    def poke_range(self, kind: int, max_startup: int = 14) -> Optional[float]:
        """Jusqu'où ce perso peut frapper vite au sol : la zone où il ne faut pas rester.

        C'est ce qui rend le disjoint dangereux : Marth, Cloud, Byleth touchent bien plus loin
        que leur corps. On ne compte que les coups assez rapides pour punir quelqu'un qui marche."""
        prefix = f"{kind}:"
        quick = (S.ATTACK, S.ATTACK_S3, S.ATTACK_LW3, S.ATTACK_HI3, S.ATTACK_DASH, S.ATTACK_S4)
        best = None
        for key, info in self.attacks.items():
            if not key.startswith(prefix) or int(key.split(":")[1]) not in quick:
                continue
            if info.startup <= max_startup and info.seen >= 2 and info.down < 12:
                best = info.front if best is None else max(best, info.front)
        return best

    def will_hit(self, bot: Fighter, opp: Fighter) -> Optional[bool]:
        """Ce coup va-t-il toucher le bot ? True / False si le coup est connu, None si jamais vu."""
        if self.get(opp.kind, opp.status) is None:
            return None
        return self.threat(bot, opp) is not None

    def threat(self, bot: Fighter, opp: Fighter, margin: float = 5.0) -> Optional[int]:
        """Frames avant que l'attaque en cours de l'adversaire touche le bot (None = pas de danger)."""
        info = self.get(opp.kind, opp.status)
        if info is None:
            return None
        charging = opp.status in S.SMASH_CHARGE
        if not charging and opp.action_frame > info.startup + 2:
            return None                     # la partie dangereuse est passée (ou en cours : vue en direct)
        face = opp.facing or 1.0
        # pendant le démarrage, l'adversaire peut encore avancer (attaque en course, etc.)
        frames = 0 if charging else max(0, int(info.startup - opp.action_frame))
        # où sera le bot quand le coup sortira (s'il court, il peut entrer dans le coup... ou en sortir)
        rel = (bot.x + bot.vx * frames - opp.x) * face     # > 0 : le bot est devant l'adversaire
        drift = abs(opp.vx) * frames
        hb_front, hb_back = info.front + margin + drift, info.back + margin
        if not (-hb_back <= rel <= hb_front):
            return None
        dy = bot.y - opp.y
        if not (info.down - margin <= dy + 2 and dy <= info.up + margin):
            return None
        return frames if not charging else 4   # smash chargé : il peut partir n'importe quand

    # ------------------------------------------------------------ fichier
    def save(self, path: Path) -> None:
        data = {k: asdict(v) for k, v in self.attacks.items()}
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "AttackBook":
        book = cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            book.attacks = {k: AttackInfo(**v) for k, v in data.items()}
        except (OSError, ValueError, TypeError):
            pass
        return book
