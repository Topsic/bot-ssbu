@echo off
chcp 65001 >nul
title Ligue d'Entrainement Pro - SSBU Ultimate AI Bot
cd /d "%~dp0"

if not exist "%~dp0.venv\Scripts\python.exe" (
    call "%~dp01_INSTALLER_PREMIERE_FOIS.bat"
)

echo ====================================================================
echo   ENTRAINEMENT GPU NVIDIA RTX (AUTO-CALIBRE RTX 20xx/3050/40xx/5060)
echo ====================================================================
echo   [1] Rapide / Echauffement   (~32 768 frames   - ~15s RTX 3050 / ~6s RTX 5060)
echo   [2] Pro Recommande          (~90 112 frames   - ~40s RTX 3050 / ~18s RTX 5060)
echo   [3] Elite Intensif          (~295 000 frames  - ~2m RTX 3050  / ~55s RTX 5060)
echo   [4] Monstre Competitif      (~1 230 000 frames - ~8m RTX 3050  / ~3.5m RTX 5060)
echo ====================================================================
set /p choice="Votre choix (1/2/3/4, Entree = 2) : "

set PRESET=pro
if "%choice%"=="1" set PRESET=quick
if "%choice%"=="2" set PRESET=pro
if "%choice%"=="3" set PRESET=elite
if "%choice%"=="4" set PRESET=overnight

echo.
"%~dp0.venv\Scripts\python.exe" "%~dp0train_pro_league.py" --preset %PRESET%
echo.
pause
