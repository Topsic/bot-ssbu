"""
Convertisseur officiel ELF64 (AArch64) -> Nintendo Switch NRO0 (conforme à linkle::format::nxo).
Ne nécessite aucun compilateur C externe ni cargo-skyline.
"""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

PT_LOAD = 1
SHT_NOTE = 7
EM_AARCH64 = 183


def align_up(buf: bytearray, mask: int = 0xFFF) -> None:
    rem = (len(buf) + mask) & ~mask
    if rem > len(buf):
        buf.extend(b"\x00" * (rem - len(buf)))


def pad_to_vaddr(prev_buf: bytearray, base_offset: int, target_vaddr: int) -> None:
    supposed = base_offset + len(prev_buf)
    if target_vaddr > supposed:
        prev_buf.extend(b"\x00" * (target_vaddr - supposed))


def convert_elf_to_nro(elf_path: Path, nro_path: Path) -> None:
    elf = elf_path.read_bytes()
    if elf[:4] != b"\x7fELF" or elf[4] != 2 or elf[5] != 1:
        raise ValueError("Fichier ELF64 Little-Endian invalide.")

    (
        _e_type,
        e_machine,
        _e_version,
        _e_entry,
        e_phoff,
        e_shoff,
        _e_flags,
        _e_ehsize,
        e_phentsize,
        e_phnum,
        e_shentsize,
        e_shnum,
        e_shstrndx,
    ) = struct.unpack_from("<HHIQQQIHHHHHH", elf, 0x10)

    if e_machine != EM_AARCH64:
        raise ValueError(f"Architecture ELF attendue EM_AARCH64 (183), reçu {e_machine}.")

    # Lecture des Program Headers (PT_LOAD)
    load_segments = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags, p_offset, p_vaddr, _p_paddr, p_filesz, p_memsz, _p_align = (
            struct.unpack_from("<IIQQQQQQ", elf, off)
        )
        if p_type == PT_LOAD:
            load_segments.append((p_flags, p_offset, p_vaddr, p_filesz, p_memsz))

    if len(load_segments) < 3:
        raise ValueError(f"Attendu au moins 3 segments PT_LOAD (.text, .rodata, .data), trouvé {len(load_segments)}.")

    text_seg, ro_seg, data_seg = load_segments[0], load_segments[1], load_segments[2]
    bss_seg = load_segments[3] if len(load_segments) >= 4 else None

    # Lecture des Section Headers (.dynamic, .dynstr, .dynsym, .eh_frame_hdr)
    shstr_off = struct.unpack_from("<Q", elf, e_shoff + e_shstrndx * e_shentsize + 24)[0]
    shstr_sz = struct.unpack_from("<Q", elf, e_shoff + e_shstrndx * e_shentsize + 32)[0]
    shstrtab = elf[shstr_off : shstr_off + shstr_sz]

    sections = {}
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        sh_name_idx, sh_type, _sh_flags, sh_addr, sh_offset, sh_size = struct.unpack_from(
            "<IIQQQQ", elf, off
        )
        end = shstrtab.find(b"\x00", sh_name_idx)
        name = shstrtab[sh_name_idx:end].decode("ascii", errors="ignore")
        sections[name] = (sh_type, sh_addr, sh_offset, sh_size)

    code = bytearray(elf[text_seg[1] : text_seg[1] + text_seg[3]])
    rodata = bytearray(elf[ro_seg[1] : ro_seg[1] + ro_seg[3]])
    data = bytearray(elf[data_seg[1] : data_seg[1] + data_seg[3]])

    align_up(code, 0xFFF)
    align_up(rodata, 0xFFF)
    align_up(data, 0xFFF)

    pad_to_vaddr(code, 0, ro_seg[2])
    pad_to_vaddr(rodata, len(code), data_seg[2])
    if bss_seg is not None:
        pad_to_vaddr(data, len(code) + len(rodata), bss_seg[2])

    code_size = len(code)
    ro_size = len(rodata)
    data_size = len(data)
    total_len = code_size + ro_size + data_size

    if bss_seg is not None:
        bss_size = (bss_seg[4] + 0xFFF) & ~0xFFF
    else:
        data_aligned = (data_seg[3] + 0xFFF) & ~0xFFF
        bss_size = ((data_seg[4] - data_aligned) + 0xFFF) & ~0xFFF if data_seg[4] > data_aligned else 0

    # Vérification du pointeur MOD0 à code[4..8]
    mod0_offset = struct.unpack_from("<I", code, 4)[0]
    full_img = bytearray(code + rodata + data)
    if full_img[mod0_offset : mod0_offset + 4] != b"MOD0":
        raise ValueError(
            f"Signature MOD0 introuvable à l'offset 0x{mod0_offset:X} "
            f"(lu: {full_img[mod0_offset:mod0_offset+4]!r})"
        )

    build_id = hashlib.sha256(full_img).digest()[:0x20]
    dynstr_addr, dynstr_sz = (
        (sections[".dynstr"][1], sections[".dynstr"][3]) if ".dynstr" in sections else (0, 0)
    )
    dynsym_addr, dynsym_sz = (
        (sections[".dynsym"][1], sections[".dynsym"][3]) if ".dynsym" in sections else (0, 0)
    )

    # Construction de l'en-tête NRO0 (0x80 = 128 octets)
    header = bytearray()
    header.extend(code[:0x10])  # 0x00..0x10 (_start=0, mod0_offset, 0, 0)
    header.extend(b"NRO0")      # 0x10..0x14
    header.extend(struct.pack("<III", 0, total_len, 0))  # version=0, total_size, flags=0
    header.extend(struct.pack("<II", 0, code_size))
    header.extend(struct.pack("<II", code_size, ro_size))
    header.extend(struct.pack("<II", code_size + ro_size, data_size))
    header.extend(struct.pack("<II", bss_size, 0))
    header.extend(build_id)     # 0x40..0x60 (32 octets)
    header.extend(struct.pack("<IIQ", 0, 0, 0))  # 0x60..0x70
    header.extend(struct.pack("<IIII", dynstr_addr, dynstr_sz, dynsym_addr, dynsym_sz))  # 0x70..0x80

    assert len(header) == 0x80, f"Taille header NRO invalide : {len(header)}"
    full_img[:0x80] = header

    nro_path.parent.mkdir(parents=True, exist_ok=True)
    nro_path.write_bytes(full_img)
    print(
        f"[elf_to_nro] NRO0 généré avec succès : {nro_path} "
        f"({len(full_img):,} octets, MOD0=0x{mod0_offset:X}, BSS=0x{bss_size:X})"
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python elf_to_nro.py <input.elf> <output.nro>")
    convert_elf_to_nro(Path(sys.argv[1]), Path(sys.argv[2]))
