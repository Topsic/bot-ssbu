"""
Lecture de l'état du jeu dans la RAM de Ryujinx (Windows uniquement).

Le plugin Skyline écrit un paquet 'SSBUAI_V' en mémoire invitée ; on le cherche une
fois dans l'espace mémoire de Ryujinx, puis on le relit à chaque nouvelle frame.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import time
from typing import Callable, Iterator, Optional, Tuple

from .telemetry import (COMMANDS_OFFSET, FRAME_COUNT_OFFSET, PACKET_SIZE, TELEMETRY_MAGIC, GameState,
                        parse_packet)

PROCESS_NAMES = ("Ryujinx.exe", "Ryujinx.Ava.exe", "Ryujinx")
MEM_COMMIT = 0x1000
READWRITE = {0x04, 0x08, 0x40, 0x80}  # RW, WRITECOPY, EXECUTE_RW, EXECUTE_WRITECOPY
CHUNK = 16 * 1024 * 1024


class _MBI(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_ulonglong), ("AllocationBase", ctypes.c_ulonglong),
        ("AllocationProtect", wt.DWORD), ("__align1", wt.DWORD),
        ("RegionSize", ctypes.c_ulonglong), ("State", wt.DWORD),
        ("Protect", wt.DWORD), ("Type", wt.DWORD), ("__align2", wt.DWORD),
    ]


class RyujinxReader:
    def __init__(self, bot_index: int = 1) -> None:
        if sys.platform != "win32":
            raise OSError("La lecture de Ryujinx ne fonctionne que sous Windows.")
        import pymem  # import tardif : le reste du bot reste testable sans pymem

        self._pymem = pymem
        self.bot_index = bot_index
        self.pm = None
        self.address: Optional[int] = None
        self._last_frame = -1
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p,
                                             ctypes.POINTER(_MBI), ctypes.c_size_t]
        self._k32.VirtualQueryEx.restype = ctypes.c_size_t
        ctypes.WinDLL("winmm").timeBeginPeriod(1)  # sleeps précis à la milliseconde

    # -- connexion --------------------------------------------------------
    def attach(self) -> bool:
        for name in PROCESS_NAMES:
            try:
                self.pm = self._pymem.Pymem(name)
                return True
            except self._pymem.exception.ProcessNotFound:
                continue
            except self._pymem.exception.CouldNotOpenProcess as exc:
                raise PermissionError(
                    "Impossible d'ouvrir Ryujinx : lance le bot en administrateur "
                    "si Ryujinx tourne en administrateur."
                ) from exc
        return False

    def _regions(self) -> Iterator[Tuple[int, int]]:
        mbi = _MBI()
        address = 0
        handle = self.pm.process_handle
        while address < 0x7FFFFFFFFFFF:
            if not self._k32.VirtualQueryEx(handle, ctypes.c_void_p(address),
                                            ctypes.byref(mbi), ctypes.sizeof(mbi)):
                break
            if mbi.State == MEM_COMMIT and mbi.Protect in READWRITE:
                yield mbi.BaseAddress, mbi.RegionSize
            nxt = mbi.BaseAddress + mbi.RegionSize
            if nxt <= address:
                break
            address = nxt

    def find_packet(self, progress: Optional[Callable[[str], None]] = None) -> bool:
        """Cherche le paquet du plugin dans toute la mémoire de Ryujinx (quelques secondes)."""
        if self.pm is None and not self.attach():
            return False
        scanned = 0
        next_report = 512 * 2**20
        for base, size in self._regions():
            offset = 0
            while offset < size:
                length = min(CHUNK, size - offset)
                try:
                    buf = self.pm.read_bytes(base + offset, length)
                except Exception:
                    offset += length
                    continue
                pos = buf.find(TELEMETRY_MAGIC)
                while pos != -1:
                    addr = base + offset + pos
                    if self._valid(addr):
                        self.address = addr
                        return True
                    pos = buf.find(TELEMETRY_MAGIC, pos + 1)
                scanned += length
                if progress and scanned >= next_report:
                    next_report += 512 * 2**20
                    progress(f"Recherche du plugin en mémoire... {scanned // 2**20} Mo lus")
                if offset + length >= size:
                    break
                offset += length - len(TELEMETRY_MAGIC)  # chevauchement : magic coupé en deux
        return False

    def _valid(self, addr: int) -> bool:
        try:
            data = self.pm.read_bytes(addr, PACKET_SIZE)
        except Exception:
            return False
        return parse_packet(data, self.bot_index) is not None

    # -- lecture -----------------------------------------------------------
    def read(self) -> Optional[GameState]:
        if self.address is None:
            return None
        try:
            data = self.pm.read_bytes(self.address, PACKET_SIZE)
        except Exception:
            self.address = None
            return None
        state = parse_packet(data, self.bot_index)
        if state is None:  # le jeu a été relancé : il faudra rechercher le paquet
            self.address = None
        return state

    def set_intangible(self, player_index: int, on: bool) -> bool:
        """Demande au plugin de rendre le joueur intangible (les coups le traversent). Renvoie True si écrit."""
        if self.address is None or self.pm is None:
            return False
        addr = self.address + COMMANDS_OFFSET
        try:
            current = self.pm.read_bytes(addr, 1)[0]
            bit = 1 << player_index
            value = (current | bit) if on else (current & ~bit & 0xFF)
            if value != current:
                self.pm.write_bytes(addr, bytes([value]), 1)
            return True
        except Exception:
            return False

    def wait_next_frame(self, timeout: float = 0.25) -> Optional[GameState]:
        """Attend que le jeu passe à la frame suivante, puis renvoie l'état."""
        if self.address is None:
            return None
        deadline = time.perf_counter() + timeout
        frame_addr = self.address + FRAME_COUNT_OFFSET
        while time.perf_counter() < deadline:
            try:
                frame = self.pm.read_uint(frame_addr)
            except Exception:
                self.address = None
                return None
            if frame != self._last_frame:
                self._last_frame = frame
                return self.read()
            time.sleep(0.0005)
        return None

    def close(self) -> None:
        if self.pm is not None:
            try:
                self.pm.close_process()
            except Exception:
                pass
            self.pm = None
