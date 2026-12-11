# Construit la version .exe (aucune installation de Python necessaire pour l'utiliser).
# Resultat : dist\BotSSBU\BotSSBU.exe et dist\BotSSBU-windows.zip
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

uv sync
uv run --with pyinstaller pyinstaller --noconfirm --clean --windowed --name BotSSBU `
    --collect-data customtkinter `
    --collect-binaries vgamepad --collect-data vgamepad `
    --add-data "plugin\prebuilt;plugin\prebuilt" `
    --add-data "plugin\install_plugin.ps1;plugin" `
    --add-data "README.md;." `
    scripts\launch.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller a echoue" }

Copy-Item -Force README.md dist\BotSSBU\LISEZMOI.md
$zip = Join-Path $Root "dist\BotSSBU-windows.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path dist\BotSSBU\* -DestinationPath $zip
Write-Host "OK : $zip" -ForegroundColor Green
