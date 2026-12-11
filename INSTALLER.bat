@echo off
title Installation du bot SSBU
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\installer.ps1"
echo.
pause
