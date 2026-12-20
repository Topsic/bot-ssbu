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
from array import array
from typing import Callable, Iterator, Optional, Tuple

from .telemetry import (COMMANDS_OFFSET, FRAME_COUNT_OFFSET, PACKET_SIZE, PACKET_V1_SIZE, PACKET_V2_SIZE,
                        TELEMETRY_MAGIC, COMMAND_READ_PROJECTILES,
                        GameState, parse_packet)

PROCESS_NAMES = ("Ryujinx.exe", "Ryujinx.Ava.exe", "Ryujinx")
MEM_COMMIT = 0x1000
READWRITE = {0x04, 0x08, 0x40, 0x80}  # RW, WRITECOPY, EXECUTE_RW, EXECUTE_WRITECOPY
CHUNK = 16 * 1024 * 1024
PAGE = 4096
WS_BATCH = 65536          # pages interrogées par appel (256 Mo de mémoire)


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
        self._k32.K32QueryWorkingSetEx.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]
        self._k32.K32QueryWorkingSetEx.restype = wt.BOOL
        self._hint: Optional[int] = None      # où le paquet était la dernière fois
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

    def _resident(self, base: int, size: int) -> Iterator[Tuple[int, int]]:
        """Morceaux de [base, base+size) réellement présents en RAM.

        Ryujinx réserve des dizaines de Go qu'il ne touche jamais. Les lire coûte très cher et force
        Windows à leur donner de la vraie mémoire. Le paquet du plugin est réécrit à chaque frame :
        il est forcément dans une page présente en RAM, donc on ne lit que celles-là."""
        handle = self.pm.process_handle
        pages = size // PAGE
        start = 0
        while start < pages:
            n = min(WS_BATCH, pages - start)
            info = array("Q", bytes(16 * n))
            first = base + start * PAGE
            info[0::2] = array("Q", range(first, first + n * PAGE, PAGE))
            if not self._k32.K32QueryWorkingSetEx(handle, info.buffer_info()[0], 16 * n):
                yield first, n * PAGE          # impossible de savoir : on lit tout ce morceau
                start += n
                continue
            flags = info[1::2]
            k = 0
            while k < n:
                if not flags[k] & 1:
                    k += 1
                    continue
                run = k
                while k < n and flags[k] & 1:
                    k += 1
                yield first + run * PAGE, (k - run) * PAGE
            start += n

    def _scan(self, base: int, size: int) -> Optional[int]:
        offset = 0
        while offset < size:
            length = min(CHUNK, size - offset)
            try:
                buf = self.pm.read_bytes(base + offset, length)
            except Exception:
                buf = b""
            pos = buf.find(TELEMETRY_MAGIC)
            while pos != -1:
                addr = base + offset + pos
                if self._valid(addr):
                    return addr
                pos = buf.find(TELEMETRY_MAGIC, pos + 1)
            self._scanned += length
            if offset + length >= size:
                break
            offset += length - len(TELEMETRY_MAGIC)  # chevauchement : magic coupé en deux
        return None

    def find_packet(self, progress: Optional[Callable[[str], None]] = None) -> bool:
        """Cherche le paquet du plugin dans la mémoire utilisée par Ryujinx."""
        if self.pm is None and not self.attach():
            return False
        if self._hint is not None and self._valid(self._hint):     # même partie, même endroit
            self.address = self._hint
            return True
        self._scanned = 0
        next_report = 512 * 2**20
        for base, size in self._regions():
            for b, sz in self._resident(base, size):
                addr = self._scan(b, sz)
                if addr is not None:
                    self.address = self._hint = addr
                    return True
                if progress and self._scanned >= next_report:
                    next_report += 512 * 2**20
                    progress(f"Recherche du plugin en mémoire... {self._scanned // 2**20} Mo lus "
                             "(lance un combat)")
        return False

    def _read_packet(self, addr: int) -> bytes:
        """Le paquet complet ; un ancien plugin a un paquet plus court (on ne lit pas au-delà s'il le faut)."""
        for size in (PACKET_SIZE, PACKET_V2_SIZE):
            try:
                return self.pm.read_bytes(addr, size)
            except Exception:
                pass
        return self.pm.read_bytes(addr, PACKET_V1_SIZE)

    def _valid(self, addr: int) -> bool:
        try:
            data = self._read_packet(addr)
        except Exception:
            return False
        return parse_packet(data, self.bot_index) is not None

    # -- lecture -----------------------------------------------------------
    def read(self) -> Optional[GameState]:
        if self.address is None:
            return None
        try:
            data = self._read_packet(self.address)
        except Exception:
            self.address = None
            return None
        state = parse_packet(data, self.bot_index)
        if state is None:  # le jeu a été relancé : il faudra rechercher le paquet
            self.address = None
        return state

    def set_intangible(self, player_index: int, on: bool) -> bool:
        """Demande au plugin de rendre le joueur intangible (les coups le traversent). Renvoie True si écrit."""
        return self._set_command(1 << player_index, on)

    def set_read_projectiles(self, on: bool) -> bool:
        """Demande au plugin de lire les projectiles (option expérimentale). Renvoie True si écrit."""
        return self._set_command(COMMAND_READ_PROJECTILES, on)

    def _set_command(self, bit: int, on: bool) -> bool:
        if self.address is None or self.pm is None:
            return False
        addr = self.address + COMMANDS_OFFSET
        try:
            current = self.pm.read_bytes(addr, 1)[0]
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
