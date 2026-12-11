@echo off
title Bot SSBU
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
    echo Premiere utilisation : installation...
    call "%~dp0INSTALLER.bat"
)
start "" "%~dp0.venv\Scripts\pythonw.exe" -m bot
