@echo off
chcp 65001 >nul
title SSBU Ultimate AI Bot - Ryujinx 60 FPS
cd /d "%~dp0"

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [Premiere utilisation detectee] Lancement de l'installation automatique Windows 11...
    call "%~dp01_INSTALLER_PREMIERE_FOIS.bat"
)

"%~dp0.venv\Scripts\python.exe" "%~dp0main.py"
if errorlevel 1 (
    echo.
    echo [!] Une erreur est survenue au lancement. Essayez de relancer 1_INSTALLER_PREMIERE_FOIS.bat.
    pause
)
