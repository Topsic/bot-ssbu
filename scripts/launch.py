"""Point d'entrée de la version .exe (PyInstaller)."""

from bot.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
