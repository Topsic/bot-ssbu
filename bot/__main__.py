"""
Lancement :
    python -m bot                          -> fenêtre graphique
    python -m bot --console -m god         -> sans fenêtre, God Mode
    python -m bot --console -m niveau -d 4 -> sans fenêtre, niveau Difficile
    python -m bot --diagnostic             -> affiche ce que le plugin lit en RAM
"""

from __future__ import annotations

import argparse
import time

from .settings import MODES, Settings


def main() -> int:
    parser = argparse.ArgumentParser(prog="bot", description="Bot Smash Bros. Ultimate pour Ryujinx")
    parser.add_argument("-m", "--mode", choices=list(MODES), help="mode de jeu")
    parser.add_argument("-d", "--difficulte", help="niveau pour le mode 'niveau' (1-6 ou nom)")
    parser.add_argument("-j", "--joueur", choices=("auto", "1", "2"), help="joueur du bot")
    parser.add_argument("--boutons", choices=("nintendo", "xbox"))
    parser.add_argument("--console", action="store_true", help="sans fenêtre graphique")
    parser.add_argument("--diagnostic", action="store_true", help="affiche les données lues en RAM")
    args = parser.parse_args()

    settings = Settings.load()
    if args.mode:
        settings.mode = args.mode
    if args.difficulte:
        from .difficulty import get_level
        settings.level = get_level(args.difficulte).key
        settings.mode = args.mode or "niveau"
    if args.joueur:
        settings.slot = args.joueur
    if args.boutons:
        settings.layout = args.boutons

    if args.diagnostic:
        return diagnostic(1 if settings.slot != "1" else 0)
    if not args.console:
        settings.save()
        try:
            from .gui import run_gui
            run_gui()
        except Exception as exc:
            from .paths import log_error, show_error
            path = log_error("interface")
            show_error(f"Le bot a planté :\n\n{type(exc).__name__}: {exc}\n\n"
                       f"Les détails sont dans :\n{path}\n\nEnvoie ce fichier pour qu'on corrige.")
            return 1
        return 0

    from .gamepad import VirtualGamepad
    from .runner import BotRunner

    pad = VirtualGamepad(settings.layout)
    print(pad.message)
    runner = BotRunner(settings, pad, on_report=lambda r: print("\n" + r))
    runner.start()
    print(f"Bot lancé : {MODES[settings.mode]}. Ctrl+C pour arrêter.")
    try:
        while True:
            st = runner.status
            print(f"\r{st.message[:34]:34} | {st.level_label[:22]:22} | {st.doing[:26]:26}", end="", flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        print("\nArrêté.")
    return 0


def diagnostic(bot_index: int) -> int:
    from .characters import profile
    from .ryujinx import RyujinxReader

    reader = RyujinxReader(bot_index)
    if not reader.attach():
        print("Ryujinx n'est pas lancé.")
        return 1
    print("Ryujinx trouvé. Recherche du plugin en mémoire (lance un combat)...")
    if not reader.find_packet(progress=print):
        print("Plugin introuvable. Vérifie l'installation (INSTALLER.bat) et que le mod skyline est coché.")
        return 1
    print("Plugin trouvé ! Ctrl+C pour arrêter.")
    try:
        while True:
            s = reader.wait_next_frame(1.0)
            if s and s.frame % 30 == 0:
                b, o = s.bot, s.opp
                print(f"frame {s.frame:7d} | J{bot_index + 1} {profile(b.kind).name:12} x={b.x:7.1f} y={b.y:6.1f} "
                      f"{b.percent:5.1f}% st=0x{b.status:X} | adv {profile(o.kind).name:12} x={o.x:7.1f} "
                      f"y={o.y:6.1f} {o.percent:5.1f}% st=0x{o.status:X} hitbox={len(o.hitboxes)}")
    except KeyboardInterrupt:
        pass
    finally:
        reader.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
