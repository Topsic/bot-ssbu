"""
Vérifications automatiques de l'installation, avec réparation en un clic quand c'est possible.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .paths import app_root

TITLE_ID = "01006a800016e000"
PROCESS_PREFIX = "ryujinx"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fix: Optional[str] = None     # identifiant de la réparation possible ("plugin", "vigem")


# ---------------------------------------------------------------- Ryujinx
def ryujinx_exe() -> Optional[Path]:
    """Chemin de Ryujinx.exe s'il tourne (sans dépendance externe)."""
    if sys.platform != "win32":
        return None
    psapi = ctypes.WinDLL("psapi")
    k32 = ctypes.WinDLL("kernel32")
    pids = (ctypes.c_ulong * 4096)()
    needed = ctypes.c_ulong()
    if not psapi.EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids), ctypes.byref(needed)):
        return None
    for pid in pids[: needed.value // ctypes.sizeof(ctypes.c_ulong)]:
        handle = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            continue
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(len(buf))
            if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                path = Path(buf.value)
                if path.name.lower().startswith(PROCESS_PREFIX):
                    return path
        finally:
            k32.CloseHandle(handle)
    return None


def ryujinx_data_dir(override: str = "") -> Path:
    if override:
        return Path(override)
    exe = ryujinx_exe()
    if exe and (exe.parent / "portable").is_dir():
        return exe.parent / "portable"
    return Path(os.environ.get("APPDATA", Path.home())) / "Ryujinx"


def plugin_installed(data_dir: Path) -> bool:
    mod = data_dir / "mods" / "contents" / TITLE_ID / "skyline"
    return ((mod / "exefs" / "subsdk9").is_file()
            and (mod / "romfs" / "skyline" / "plugins" / "libssbu_ai_telemetry.nro").is_file())


def plugin_up_to_date(data_dir: Path) -> Optional[bool]:
    """Le plugin installé est-il celui livré avec cette version du bot ? None si on ne peut pas comparer."""
    shipped = app_root() / "plugin" / "prebuilt" / "plugins" / "libssbu_ai_telemetry.nro"
    installed = (data_dir / "mods" / "contents" / TITLE_ID / "skyline" / "romfs" / "skyline" / "plugins"
                 / "libssbu_ai_telemetry.nro")
    try:
        return shipped.read_bytes() == installed.read_bytes()
    except OSError:
        return None


def player_configured(data_dir: Path, player: int) -> Optional[bool]:
    """True si le joueur N utilise une manette dans Ryujinx, None si on ne peut pas savoir."""
    try:
        cfg = json.loads((data_dir / "Config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    for entry in cfg.get("input_config", []) or []:
        if str(entry.get("player_index", "")).lower() == f"player{player}":
            return "keyboard" not in str(entry.get("backend", "")).lower()
    return False


# ---------------------------------------------------------------- bilan
def run_checks(gamepad_active: bool, data_dir_override: str = "", bot_player: Optional[int] = 2) -> List[Check]:
    checks = [Check("Manette virtuelle (ViGEmBus)", gamepad_active,
                    "active" if gamepad_active else "pilote absent : clique sur Réparer puis redémarre le PC",
                    None if gamepad_active else "vigem")]
    exe = ryujinx_exe()
    checks.append(Check("Ryujinx lancé", exe is not None,
                        str(exe) if exe else "lance Ryujinx (et Smash) pour jouer"))
    data_dir = ryujinx_data_dir(data_dir_override)
    installed = plugin_installed(data_dir)
    current = plugin_up_to_date(data_dir) if installed else None
    if installed and current is False:
        checks.append(Check("Plugin du bot installé", False,
                            "ancienne version : clique sur Réparer pour le mettre à jour, puis relance Smash",
                            "plugin"))
    else:
        checks.append(Check("Plugin du bot installé", installed,
                            str(data_dir) if installed else f"absent de {data_dir}",
                            None if installed else "plugin"))
    if bot_player:
        conf = player_configured(data_dir, bot_player)
        detail = {True: "une manette est assignée",
                  False: f"dans Ryujinx : Paramètres > Entrées > Joueur {bot_player} > XInput Controller",
                  None: "impossible à vérifier (Config.json introuvable)"}[conf]
        checks.append(Check(f"Joueur {bot_player} configuré dans Ryujinx", conf is not False, detail))
    return checks


# ---------------------------------------------------------------- réparations
def fix(kind: str, data_dir_override: str = "") -> str:
    if kind == "plugin":
        script = app_root() / "plugin" / "install_plugin.ps1"
        args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        if data_dir_override:
            args += ["-RyujinxDataDir", data_dir_override]
        res = subprocess.run(args, capture_output=True, text=True, creationflags=0x08000000)
        return "Plugin installé." if res.returncode == 0 else f"Échec : {res.stderr.strip()[-300:]}"
    if kind == "vigem":
        try:
            subprocess.Popen(["powershell", "-NoProfile", "-Command",
                              "Start-Process winget -Verb RunAs -Wait -ArgumentList "
                              "'install --id ViGEm.ViGEmBus -e --accept-package-agreements "
                              "--accept-source-agreements'"], creationflags=0x08000000)
            return "Installation lancée : accepte la fenêtre administrateur, puis redémarre le PC."
        except OSError as exc:
            return f"Impossible de lancer winget : {exc}"
    return "Rien à réparer."
