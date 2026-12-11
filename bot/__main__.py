"""
Lancement :
    python -m bot                       -> fenêtre graphique
    python -m bot --console -d parfait  -> sans fenêtre, niveau Parfait
    python -m bot --diagnostic          -> affiche ce que le plugin lit en RAM
"""

from __future__ import annotations

import argparse
import time

from .difficulty import DEFAULT_LEVEL, LEVELS, get_level


def main() -> int:
    parser = argparse.ArgumentParser(prog="bot", description="Bot Smash Bros. Ultimate pour Ryujinx")
    parser.add_argument("-d", "--difficulte", default=DEFAULT_LEVEL,
                        help=f"niveau : {', '.join(LEVELS)} (défaut : {DEFAULT_LEVEL})")
    parser.add_argument("-j", "--joueur", type=int, choices=(1, 2), default=2,
                        help="numéro de joueur du bot dans le jeu (défaut : 2)")
    parser.add_argument("--boutons", choices=("nintendo", "xbox"), default="nintendo",
                        help="inverse A/B si l'attaque et le spécial sont échangés")
    parser.add_argument("--console", action="store_true", help="sans fenêtre graphique")
    parser.add_argument("--diagnostic", action="store_true", help="affiche les données lues en RAM")
    args = parser.parse_args()
    level = get_level(args.difficulte)

    if args.diagnostic:
        return diagnostic(args.joueur - 1)
    if not args.console:
        from .gui import run_gui
        run_gui(level.key, args.joueur, args.boutons)
        return 0

    from .gamepad import VirtualGamepad
    from .runner import BotRunner

    pad = VirtualGamepad(args.boutons)
    print(pad.message)
    runner = BotRunner(level, args.joueur - 1, pad)
    runner.start()
    print(f"Bot lancé en {level.label} (joueur {args.joueur}). Ctrl+C pour arrêter.")
    try:
        while True:
            st = runner.status
            print(f"\r{st.message[:40]:40} | {st.fps:4.1f} fps | {st.doing[:30]:30}", end="", flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        print("\nArrêté.")
    return 0


def diagnostic(bot_index: int) -> int:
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
                print(f"frame {s.frame:7d} | bot x={b.x:7.1f} y={b.y:6.1f} {b.percent:5.1f}% status=0x{b.status:X}"
                      f" | adv x={o.x:7.1f} y={o.y:6.1f} {o.percent:5.1f}% status=0x{o.status:X}"
                      f" hitboxes={len(o.hitboxes)}")
    except KeyboardInterrupt:
        pass
    finally:
        reader.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
