@echo off
chcp 65001 >nul
title Installation Automatique Windows 11 - SSBU Ultimate AI Bot
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup_windows11.ps1"
echo.
pause
