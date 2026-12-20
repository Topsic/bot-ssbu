"""
Format du paquet 'SSBUAI_V' écrit à chaque frame par le plugin Skyline (plugin/src/lib.rs)
et conversion en objets Python simples.

Ce module ne dépend ni de Windows ni de pymem : il est testable partout.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import constants as S

TELEMETRY_MAGIC = b"SSBUAI_V"
TELEMETRY_VERSION = 3          # 3 : projectiles à la fin du paquet
STEVE_TELEMETRY_VERSION = 2    # 2 : ressources et blocs de Steve (pas de projectiles)
OLD_TELEMETRY_VERSION = 1      # plugin pas encore mis à jour : tout marche, sauf Steve et les projectiles
MAX_PROJECTILES = 4            # par joueur
COMMAND_READ_PROJECTILES = 0x04   # bit de `commands` : le plugin lit les projectiles
MAX_HITBOXES = 4
MAX_PLATFORMS = 6
MAX_BLOCKS = 8
MATERIALS = ("bois", "pierre", "fer", "or", "redstone", "diamant", "terre")


# ---------------------------------------------------------------------------
# Structures C : DOIVENT rester identiques à plugin/src/lib.rs (repr(C, packed))
# ---------------------------------------------------------------------------

class RawHitbox(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [
        ("active", ctypes.c_uint8), ("id", ctypes.c_uint8), ("_pad", ctypes.c_uint16),
        ("damage", ctypes.c_float), ("angle", ctypes.c_float), ("kbg", ctypes.c_float),
        ("bkb", ctypes.c_float), ("radius", ctypes.c_float),
        ("x1", ctypes.c_float), ("y1", ctypes.c_float),
        ("x2", ctypes.c_float), ("y2", ctypes.c_float),
    ]


class RawHurtbox(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [("x_min", ctypes.c_float), ("y_min", ctypes.c_float),
                ("x_max", ctypes.c_float), ("y_max", ctypes.c_float)]


class RawPlatform(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [("active", ctypes.c_uint8), ("is_passthrough", ctypes.c_uint8),
                ("_pad", ctypes.c_uint16), ("x_min", ctypes.c_float),
                ("x_max", ctypes.c_float), ("y", ctypes.c_float)]


class RawStage(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [
        ("stage_id", ctypes.c_uint32),
        ("blastzone_left", ctypes.c_float), ("blastzone_right", ctypes.c_float),
        ("blastzone_top", ctypes.c_float), ("blastzone_bottom", ctypes.c_float),
        ("ledge_left_x", ctypes.c_float), ("ledge_left_y", ctypes.c_float),
        ("ledge_right_x", ctypes.c_float), ("ledge_right_y", ctypes.c_float),
        ("platforms", RawPlatform * MAX_PLATFORMS),
    ]


class RawFighter(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [
        ("fighter_kind", ctypes.c_int32),
        ("pos_x", ctypes.c_float), ("pos_y", ctypes.c_float),
        ("vel_x", ctypes.c_float), ("vel_y", ctypes.c_float),
        ("facing", ctypes.c_float), ("percent", ctypes.c_float),
        ("shield_hp", ctypes.c_float),
        ("stocks", ctypes.c_uint8), ("is_grounded", ctypes.c_uint8),
        ("is_on_ledge", ctypes.c_uint8), ("is_in_hitstun", ctypes.c_uint8),
        ("is_helpless", ctypes.c_uint8), ("is_shielding", ctypes.c_uint8),
        ("jumps_used", ctypes.c_uint8), ("max_jumps", ctypes.c_uint8),
        ("up_b_available", ctypes.c_uint8), ("airdodge_available", ctypes.c_uint8),
        ("can_tech_now", ctypes.c_uint8), ("armor_type", ctypes.c_uint8),
        ("status_kind", ctypes.c_int32), ("motion_kind_hash", ctypes.c_uint64),
        ("action_frame", ctypes.c_float), ("faf", ctypes.c_float),
        ("hitstun_frames_left", ctypes.c_float), ("shieldstun_frames_left", ctypes.c_float),
        ("invincibility_frames", ctypes.c_uint16), ("ledge_two_frame_vuln", ctypes.c_uint8),
        ("_pad_align", ctypes.c_uint8), ("armor_threshold", ctypes.c_float),
        ("hurtbox", RawHurtbox),
        ("hitboxes", RawHitbox * MAX_HITBOXES),
    ]


class RawBlock(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [("active", ctypes.c_uint8), ("_pad", ctypes.c_uint8 * 3),
                ("x", ctypes.c_float), ("y", ctypes.c_float)]


class RawPickel(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [("materials", ctypes.c_uint8 * len(MATERIALS)), ("block_count", ctypes.c_uint8),
                ("blocks", RawBlock * MAX_BLOCKS)]


class RawPacketV1(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [
        ("magic", ctypes.c_char * 8), ("version", ctypes.c_uint32),
        ("frame_count", ctypes.c_uint32), ("is_in_match", ctypes.c_uint8),
        ("is_training_mode", ctypes.c_uint8), ("player_count", ctypes.c_uint8),
        ("commands", ctypes.c_uint8),       # écrit par le bot : bit N = joueur N+1 intangible
        ("stage", RawStage),
        ("fighters", RawFighter * 2),
    ]


class RawPacketV2(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = RawPacketV1._fields_ + [("pickel", RawPickel * 2)]


class RawProjectile(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [("active", ctypes.c_uint8), ("article", ctypes.c_uint8), ("_pad", ctypes.c_uint16),
                ("x", ctypes.c_float), ("y", ctypes.c_float), ("vx", ctypes.c_float), ("vy", ctypes.c_float),
                ("radius", ctypes.c_float), ("damage", ctypes.c_float)]


class RawProjectiles(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = [("count", ctypes.c_uint8), ("_pad", ctypes.c_uint8 * 3),
                ("items", RawProjectile * MAX_PROJECTILES)]


class RawPacket(ctypes.LittleEndianStructure):
    _pack_ = 1
    _fields_ = RawPacketV2._fields_ + [("projectiles", RawProjectiles * 2)]


PACKET_SIZE = ctypes.sizeof(RawPacket)
PACKET_V2_SIZE = ctypes.sizeof(RawPacketV2)
PACKET_V1_SIZE = ctypes.sizeof(RawPacketV1)
FRAME_COUNT_OFFSET = RawPacket.frame_count.offset
COMMANDS_OFFSET = RawPacket.commands.offset


# ---------------------------------------------------------------------------
# Objets Python consommés par le cerveau
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class Hitbox:
    damage: float
    angle: float
    radius: float
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(slots=True)
class Fighter:
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    facing: float = 1.0
    percent: float = 0.0
    shield_hp: float = 50.0
    stocks: int = 3
    grounded: bool = True
    on_ledge: bool = False
    in_hitstun: bool = False
    helpless: bool = False
    shielding: bool = False
    jumps_left: int = 1
    up_b_available: bool = True
    airdodge_available: bool = True
    status: int = S.WAIT
    action_frame: float = 0.0
    end_frame: float = 0.0
    hitstun_left: float = 0.0
    invincible: bool = False
    two_frame: bool = False
    kind: int = 0
    hitboxes: List[Hitbox] = field(default_factory=list)
    # Steve : ressources lues par le plugin (None = inconnu : autre perso ou ancien plugin)
    materials: Optional[Dict[str, int]] = None
    blocks: List[Tuple[float, float]] = field(default_factory=list)   # ses blocs posés (x, y)

    # -- petits raccourcis lisibles --------------------------------------
    @property
    def center_y(self) -> float:
        return self.y + 7.0

    @property
    def attacking(self) -> bool:
        return self.status in S.ATTACKS or bool(self.hitboxes)

    @property
    def can_act(self) -> bool:
        return not (self.in_hitstun or self.status == S.THROWN or self.status in S.CAPTURED
                    or self.status in S.STUNNED or self.status in S.NOT_IN_PLAY)

    @property
    def frames_left_in_move(self) -> float:
        if self.end_frame <= 0:
            return 0.0
        return max(0.0, self.end_frame - self.action_frame)


@dataclass(slots=True)
class Projectile:
    """Un objet lancé qui peut toucher (boule de feu, flèche, bombe...) : sa plus grosse hitbox."""
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    radius: float = 3.0
    damage: float = 0.0
    article: int = 0


@dataclass(slots=True)
class GameState:
    frame: int
    in_match: bool
    bot: Fighter
    opp: Fighter
    opp_projectiles: List[Projectile] = field(default_factory=list)
    bot_projectiles: List[Projectile] = field(default_factory=list)


def _fighter(raw: RawFighter, pickel: Optional[RawPickel] = None) -> Fighter:
    hitboxes = [
        Hitbox(h.damage, h.angle, h.radius, h.x1, h.y1, h.x2, h.y2)
        for h in raw.hitboxes if h.active
    ]
    f = Fighter(
        x=raw.pos_x, y=raw.pos_y, vx=raw.vel_x, vy=raw.vel_y,
        facing=1.0 if raw.facing >= 0 else -1.0,
        percent=raw.percent, shield_hp=raw.shield_hp, stocks=raw.stocks,
        grounded=bool(raw.is_grounded), on_ledge=bool(raw.is_on_ledge),
        in_hitstun=bool(raw.is_in_hitstun), helpless=bool(raw.is_helpless),
        shielding=bool(raw.is_shielding),
        jumps_left=max(0, int(raw.max_jumps) - int(raw.jumps_used)),
        up_b_available=bool(raw.up_b_available),
        airdodge_available=bool(raw.airdodge_available),
        status=int(raw.status_kind), action_frame=raw.action_frame, end_frame=raw.faf,
        hitstun_left=raw.hitstun_frames_left,
        invincible=raw.invincibility_frames > 0,
        two_frame=raw.ledge_two_frame_vuln > 0,
        kind=int(raw.fighter_kind), hitboxes=hitboxes,
        materials=_materials(pickel), blocks=_blocks(pickel),
    )
    _steve_status(f)
    return f


def _steve_status(f: Fighter) -> None:
    """Steve a ses propres statuts de haut+B : le plugin ne voit pas qu'il a déjà utilisé ses élytres."""
    if f.kind != S.PICKEL_KIND:
        return
    if f.status in S.PICKEL_UP_B_FALL:
        f.up_b_available = False
        f.helpless = f.helpless or f.status == 0x20F

def _materials(pickel: Optional[RawPickel]) -> Optional[Dict[str, int]]:
    if pickel is None or pickel.materials[0] == 0xFF:
        return None
    return {name: int(pickel.materials[i]) for i, name in enumerate(MATERIALS)}


def _blocks(pickel: Optional[RawPickel]) -> List[Tuple[float, float]]:
    if pickel is None:
        return []
    n = min(int(pickel.block_count), MAX_BLOCKS)
    return [(b.x, b.y) for b in pickel.blocks[:n] if b.active]


def parse_packet(data: bytes, bot_index: int) -> Optional[GameState]:
    """Convertit les octets lus en RAM. Retourne None si ce n'est pas un paquet valide."""
    if len(data) < PACKET_V1_SIZE:
        return None
    head = RawPacketV1.from_buffer_copy(data[:PACKET_V1_SIZE])
    if head.magic != TELEMETRY_MAGIC:
        return None
    shots: List[List[Projectile]] = [[], []]
    if head.version == TELEMETRY_VERSION and len(data) >= PACKET_SIZE:
        pkt = RawPacket.from_buffer_copy(data[:PACKET_SIZE])
        pickel = [pkt.pickel[0], pkt.pickel[1]]
        shots = [_projectiles(pkt.projectiles[0]), _projectiles(pkt.projectiles[1])]
    elif head.version == STEVE_TELEMETRY_VERSION and len(data) >= PACKET_V2_SIZE:
        pkt = RawPacketV2.from_buffer_copy(data[:PACKET_V2_SIZE])
        pickel = [pkt.pickel[0], pkt.pickel[1]]
    elif head.version == OLD_TELEMETRY_VERSION:
        pkt, pickel = head, [None, None]
    else:
        return None
    return GameState(
        frame=int(pkt.frame_count),
        in_match=bool(pkt.is_in_match),
        bot=_fighter(pkt.fighters[bot_index], pickel[bot_index]),
        opp=_fighter(pkt.fighters[1 - bot_index], pickel[1 - bot_index]),
        opp_projectiles=shots[1 - bot_index],
        bot_projectiles=shots[bot_index],
    )


def _projectiles(raw: RawProjectiles) -> List[Projectile]:
    n = min(int(raw.count), MAX_PROJECTILES)
    return [Projectile(p.x, p.y, p.vx, p.vy, max(1.0, p.radius), p.damage, int(p.article))
            for p in raw.items[:n] if p.active]


def build_packet(frame: int, fighters: Tuple[dict, dict], in_match: bool = True,
                 steve: Tuple[Optional[dict], Optional[dict]] = (None, None),
                 projectiles: Tuple[list, list] = ([], [])) -> bytes:
    """Fabrique un paquet binaire (utile pour les tests et le mode démo).
    steve[i] : {"materials": {...}, "blocks": [(x, y), ...]} pour un Steve."""
    pkt = RawPacket()
    for i in range(2):
        p = pkt.pickel[i]
        info = steve[i]
        for k in range(len(MATERIALS)):
            p.materials[k] = 0xFF if info is None else int((info.get("materials") or {}).get(MATERIALS[k], 0))
        blocks = [] if info is None else list(info.get("blocks", []))[:MAX_BLOCKS]
        p.block_count = len(blocks)
        for k, (x, y) in enumerate(blocks):
            p.blocks[k].active, p.blocks[k].x, p.blocks[k].y = 1, x, y
    for i in range(2):
        shots = list(projectiles[i])[:MAX_PROJECTILES]
        pkt.projectiles[i].count = len(shots)
        for k, p in enumerate(shots):
            item = pkt.projectiles[i].items[k]
            item.active = 1
            for key, value in p.items():
                setattr(item, key, value)
    pkt.magic = TELEMETRY_MAGIC
    pkt.version = TELEMETRY_VERSION
    pkt.frame_count = frame
    pkt.is_in_match = int(in_match)
    pkt.player_count = 2
    for i, values in enumerate(fighters):
        raw = pkt.fighters[i]
        raw.facing = 1.0
        raw.max_jumps = 2
        raw.shield_hp = 50.0
        for key, value in values.items():
            setattr(raw, key, value)
    return bytes(pkt)
