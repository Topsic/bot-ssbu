"""
Point d'entrée principal de l'Interface Graphique PyQt6 du Bot IA SSBU (Ryujinx 60 FPS).
Lancement :
    uv run python main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from src.gui.main_window import SSBUAiMainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("SSBU Ultimate RL Bot - Ryujinx 60 FPS")

    project_root = Path(__file__).resolve().parent
    window = SSBUAiMainWindow(project_root=project_root)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
