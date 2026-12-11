"""
Les yeux du bot dans les menus.

En combat, le plugin donne tout au bot (positions, états...). Dans les menus, il ne donne rien :
le bot regarde donc l'image de la fenêtre Ryujinx, comme toi.

- Reconnaître un écran : tu lui montres une fois chaque écran (résultats, sélection des persos...)
  et il garde une miniature. Ensuite il compare l'image du moment à ces miniatures.
- Trouver son curseur : tu cliques une fois sur son curseur dans une capture ; il retient sa
  couleur et repère ensuite la tache de cette couleur à l'écran.
- Aller sur une case : il pousse le stick vers la case, regarde où est le curseur, corrige...
  jusqu'à être dessus (boucle fermée : ça marche même si le jeu ralentit).

Les positions sont en fractions de la fenêtre (0..1) : redimensionner Ryujinx ne casse rien.
"""

from __future__ import annotations

import ctypes
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    from PIL import Image, ImageGrab
except ImportError:                       # sans Pillow, pas de vision : on retombe sur l'aveugle
    Image = ImageGrab = None

SIG_SIZE = (48, 27)        # miniature 16:9 en niveaux de gris
SAME_SCREEN = 22.0         # écart moyen (0-255) en dessous duquel deux écrans sont « les mêmes »
CURSOR_TOLERANCE = 45.0    # écart de couleur accepté pour le curseur
SEARCH_BOTTOM = 0.78       # on ne cherche pas le curseur dans les panneaux des joueurs en bas

SCREEN_ACTIONS = {         # écran appris -> touche à presser dessus
    "resultats": "A",
    "selection": "PICK",   # choisir le perso puis lancer
    "autre_A": "A",
    "autre_START": "START",
    "autre_B": "B",
}


# ---------------------------------------------------------------- fenêtre Ryujinx
def _set_dpi_aware() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


CONSOLE_CLASSES = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow")


def is_game_window(title: str, window_class: str) -> bool:
    """La fenêtre du jeu, pas la console de Ryujinx (« Ryujinx Console 1.4.0 ») qui porte aussi son nom."""
    return "console" not in title.lower() and window_class not in CONSOLE_CLASSES


def pick_game_window(found: List[Tuple[int, str]]) -> int:
    """Parmi les fenêtres Ryujinx : celle où un jeu tourne (son titre contient le nom du jeu)."""
    for hwnd, title in found:
        if " - " in title or "smash" in title.lower():
            return hwnd
    return found[0][0]


def ryujinx_rect() -> Optional[Tuple[int, int, int, int]]:
    """Zone de l'image du jeu (fenêtre Ryujinx sans le cadre), en pixels écran."""
    if sys.platform != "win32":
        return None
    _set_dpi_aware()
    user32 = ctypes.windll.user32
    found: List[Tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            if buf.value.startswith("Ryujinx") and is_game_window(buf.value, cls.value):
                found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        return None
    hwnd = pick_game_window(found)

    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    rc, pt = RECT(), POINT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    if rc.r < 100 or rc.b < 100:
        return None
    return pt.x, pt.y, pt.x + rc.r, pt.y + rc.b


def capture():
    """Image de la fenêtre Ryujinx (PIL), ou None. Ryujinx doit être visible (pas caché derrière)."""
    if ImageGrab is None:
        return None
    rect = ryujinx_rect()
    if rect is None:
        return None
    try:
        return ImageGrab.grab(bbox=rect, all_screens=True).convert("RGB")
    except Exception:
        return None


# ---------------------------------------------------------------- reconnaissance
def signature(img) -> List[int]:
    return list(img.convert("L").resize(SIG_SIZE, Image.BILINEAR).getdata())


def distance(a: List[int], b: List[int]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))


def find_color(img, rgb: Tuple[int, int, int], tol: float = CURSOR_TOLERANCE) -> Optional[Tuple[float, float]]:
    """Centre (fractions 0..1) de la plus grosse tache de cette couleur, ou None."""
    small = img.resize((256, 144), Image.NEAREST)
    w, h = small.size
    px = small.load()
    cell = 8
    counts: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
    r0, g0, b0 = rgb
    for y in range(int(h * SEARCH_BOTTOM)):
        for x in range(w):
            r, g, b = px[x, y]
            if abs(r - r0) + abs(g - g0) + abs(b - b0) < tol:
                counts.setdefault((x // cell, y // cell), []).append((x, y))
    if not counts:
        return None
    best = max(counts, key=lambda k: len(counts[k]))
    pts = [p for (cx, cy), ps in counts.items() if abs(cx - best[0]) <= 2 and abs(cy - best[1]) <= 2 for p in ps]
    if len(pts) < 4:
        return None
    return sum(p[0] for p in pts) / len(pts) / w, sum(p[1] for p in pts) / len(pts) / h


def find_blobs(img, rgb: Tuple[int, int, int], tol: float = CURSOR_TOLERANCE,
               min_pixels: int = 4) -> List[Tuple[float, float, int]]:
    """Toutes les taches de cette couleur : (x, y, nombre de pixels), de la plus grosse à la plus petite.

    Le curseur du bot n'est pas seul de sa couleur : son jeton « P2 » posé sur un perso est du même bleu."""
    small = img.resize((256, 144), Image.NEAREST)
    w, h = small.size
    px = small.load()
    cell = 8
    cells: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}
    r0, g0, b0 = rgb
    for y in range(int(h * SEARCH_BOTTOM)):
        for x in range(w):
            r, g, b = px[x, y]
            if abs(r - r0) + abs(g - g0) + abs(b - b0) < tol:
                cells.setdefault((x // cell, y // cell), []).append((x, y))
    blobs = []
    seen = set()
    for start in cells:
        if start in seen:
            continue
        stack, pts = [start], []
        seen.add(start)
        while stack:
            cx, cy = stack.pop()
            pts.extend(cells[(cx, cy)])
            for nx in (cx - 1, cx, cx + 1):
                for ny in (cy - 1, cy, cy + 1):
                    if (nx, ny) in cells and (nx, ny) not in seen:
                        seen.add((nx, ny))
                        stack.append((nx, ny))
        if len(pts) >= min_pixels:
            blobs.append((sum(p[0] for p in pts) / len(pts) / w, sum(p[1] for p in pts) / len(pts) / h, len(pts)))
    blobs.sort(key=lambda b: -b[2])
    return blobs


def sample_color(img, fx: float, fy: float, radius: int = 3) -> Tuple[int, int, int]:
    w, h = img.size
    cx, cy = int(fx * w), int(fy * h)
    pts = [img.getpixel((min(w - 1, max(0, x)), min(h - 1, max(0, y))))
           for x in range(cx - radius, cx + radius + 1) for y in range(cy - radius, cy + radius + 1)]
    return tuple(int(sum(p[i] for p in pts) / len(pts)) for i in range(3))


# ---------------------------------------------------------------- ce que le bot a appris des menus
@dataclass
class MenuKnowledge:
    screens: Dict[str, List[int]] = field(default_factory=dict)        # nom -> miniature
    cursor_rgb: Optional[List[int]] = None
    cursor_offset: List[float] = field(default_factory=lambda: [0.0, 0.0])   # tache -> bout du doigt
    tiles: Dict[str, List[float]] = field(default_factory=dict)        # "aleatoire", "Mario"... -> (x, y)

    def classify(self, img) -> Tuple[Optional[str], float]:
        if not self.screens or img is None:
            return None, 999.0
        sig = signature(img)
        name, dist = min(((n, distance(sig, s)) for n, s in self.screens.items()), key=lambda t: t[1])
        return (name if dist < SAME_SCREEN else None), dist

    def cursor(self, img) -> Optional[Tuple[float, float]]:
        if self.cursor_rgb is None or img is None:
            return None
        spot = find_color(img, tuple(self.cursor_rgb))
        if spot is None:
            return None
        return spot[0] + self.cursor_offset[0], spot[1] + self.cursor_offset[1]

    def cursor_candidates(self, img) -> List[Tuple[float, float]]:
        """Tout ce qui a la couleur du curseur (la main ET le jeton), décalage du doigt compris."""
        if self.cursor_rgb is None or img is None:
            return []
        ox, oy = self.cursor_offset
        return [(x + ox, y + oy) for x, y, _n in find_blobs(img, tuple(self.cursor_rgb))]

    def teach_cursor(self, img, fx: float, fy: float) -> bool:
        """Tu as cliqué sur le bout du doigt du curseur du bot : on retient sa couleur et le décalage."""
        self.cursor_rgb = list(sample_color(img, fx, fy))
        spot = find_color(img, tuple(self.cursor_rgb))
        if spot is None:
            return False
        self.cursor_offset = [fx - spot[0], fy - spot[1]]
        return True

    def ready(self) -> bool:
        return "resultats" in self.screens and "selection" in self.screens

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.__dict__), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "MenuKnowledge":
        try:
            return cls(**json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return cls()
