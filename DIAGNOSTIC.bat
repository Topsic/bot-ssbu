@echo off
title Diagnostic du bot SSBU
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -m bot --diagnostic --joueur 2
pause
