"""La recherche du plugin ne lit que la mémoire réellement utilisée (pas les Go réservés et vides)."""

import ctypes
import os
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="lecture mémoire Windows")


def test_only_resident_pages_are_read():
    import pymem
    from bot.ryujinx import RyujinxReader
    from bot.telemetry import TELEMETRY_MAGIC

    r = RyujinxReader()
    r.pm = pymem.Pymem()
    r.pm.open_process_from_id(os.getpid())
    k32 = ctypes.WinDLL("kernel32")
    k32.VirtualAlloc.restype = ctypes.c_void_p
    k32.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong]
    size = 1 << 30
    base = k32.VirtualAlloc(None, ctypes.c_size_t(size), 0x3000, 0x04)    # 1 Go réservé, jamais touché
    try:
        spot = base + 700_000_000
        ctypes.memmove(spot, TELEMETRY_MAGIC, len(TELEMETRY_MAGIC))      # une seule page touchée
        runs = list(r._resident(base, size))
        assert sum(s for _, s in runs) <= 2 * 4096
        assert any(b <= spot < b + s for b, s in runs)
    finally:
        k32.VirtualFree(base, 0, 0x8000)
