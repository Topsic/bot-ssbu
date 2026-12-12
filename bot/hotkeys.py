"""
Raccourcis clavier globaux (marchent même quand Ryujinx a le focus).

Ctrl+Maj+1..6  niveau Débutant..Parfait     Ctrl+Maj+H  Human-Like
Ctrl+Maj+A     Coaching adaptatif           Ctrl+Maj+G  God Mode
Ctrl+Maj+P     pause / reprise              Ctrl+Maj+O  afficher / cacher l'overlay
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import queue
import sys
import threading
from typing import Dict

MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x2, 0x4, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012

BINDINGS: Dict[str, str] = {
    "1": "level:debutant", "2": "level:facile", "3": "level:moyen",
    "4": "level:difficile", "5": "level:expert", "6": "level:parfait",
    "H": "mode:humain", "A": "mode:coaching", "G": "mode:god",
    "P": "pause", "O": "overlay", "I": "intangible", "S": "startstop",
}
HELP = ("Ctrl+Maj+1..6 : niveau   Ctrl+Maj+G : God   Ctrl+Maj+H : Human-Like   "
        "Ctrl+Maj+A : Coaching   Ctrl+Maj+I : intouchable   Ctrl+Maj+S : démarrer/arrêter   "
        "Ctrl+Maj+P : pause   Ctrl+Maj+O : overlay")


class GlobalHotkeys:
    """Les commandes reçues arrivent dans `self.events` (à lire depuis le thread de l'interface)."""

    def __init__(self) -> None:
        self.events: "queue.Queue[str]" = queue.Queue()
        self._thread_id = 0
        self.failed: list[str] = []
        self._thread = None
        if sys.platform == "win32":
            self._thread = threading.Thread(target=self._run, daemon=True, name="hotkeys")
            self._thread.start()

    def _run(self) -> None:
        user32 = ctypes.WinDLL("user32")
        self._thread_id = ctypes.WinDLL("kernel32").GetCurrentThreadId()
        actions = {}
        for i, (key, action) in enumerate(BINDINGS.items(), start=1):
            if user32.RegisterHotKey(None, i, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord(key)):
                actions[i] = action
            else:
                self.failed.append(key)     # déjà pris par un autre programme
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in actions:
                self.events.put(actions[msg.wParam])
        for i in actions:
            user32.UnregisterHotKey(None, i)

    def close(self) -> None:
        if self._thread_id:
            ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
