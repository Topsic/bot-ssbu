# Installation du bot SSBU (Windows 10/11).
# 1) uv + Python 3.12 + dependances (pymem, vgamepad) dans .venv
# 2) pilote de manette virtuelle ViGEmBus
# 3) Skyline + plugin de telemetrie dans Ryujinx
# Fichier volontairement sans accents : PowerShell 5.1 lit mal l'UTF-8 sans BOM.

param([string]$RyujinxDataDir = "")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Ok($text)   { Write-Host "    OK : $text" -ForegroundColor Green }
function Warn($text) { Write-Host "    ATTENTION : $text" -ForegroundColor Yellow }

try {
    # ------------------------------------------------------------------ 1. Python
    Step "Python et dependances"
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    $uvPath = if ($uv) { $uv.Source } else { Join-Path $env:USERPROFILE ".local\bin\uv.exe" }
    if (-not (Test-Path $uvPath)) {
        Write-Host "    Installation de uv (gestionnaire Python)..."
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    }
    if (-not (Test-Path $uvPath)) { throw "uv introuvable apres installation. Redemarre le PC puis relance INSTALLER.bat." }
    & $uvPath sync --python 3.12
    if ($LASTEXITCODE -ne 0) { throw "uv sync a echoue (code $LASTEXITCODE). Verifie ta connexion internet." }
    Ok "environnement .venv pret"

    # ------------------------------------------------------------------ 2. ViGEmBus
    Step "Pilote de manette virtuelle (ViGEmBus)"
    $vigem = Get-PnpDevice -FriendlyName "*Virtual Gamepad Emulation Bus*" -ErrorAction SilentlyContinue |
        Where-Object { $_.Status -eq "OK" }
    if ($vigem) {
        Ok "deja installe"
    } elseif (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host "    Installation via winget (accepte la fenetre administrateur)..."
        Start-Process winget -ArgumentList "install --id ViGEm.ViGEmBus -e --accept-package-agreements --accept-source-agreements" -Verb RunAs -Wait
        Warn "si la manette n'est pas detectee au premier lancement, redemarre le PC"
    } else {
        Warn "winget absent : installe ViGEmBus a la main depuis https://github.com/nefarius/ViGEmBus/releases"
    }

    # ------------------------------------------------------------------ 3. Plugin
    Step "Plugin Skyline dans Ryujinx"
    & (Join-Path $Root "plugin\install_plugin.ps1") -RyujinxDataDir $RyujinxDataDir
    Ok "plugin installe"

    # ------------------------------------------------------------------ verification
    Step "Verification"
    & (Join-Path $Root ".venv\Scripts\python.exe") -c "import bot.brain, bot.gamepad; print('    import du bot : OK')"
    if ($LASTEXITCODE -ne 0) { throw "le bot ne se charge pas (voir le message ci-dessus)." }

    Write-Host "`nInstallation terminee. Lance LANCER_LE_BOT.bat" -ForegroundColor Green
    exit 0
} catch {
    Write-Host "`nERREUR D'INSTALLATION : $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Copie ce message si tu demandes de l'aide." -ForegroundColor Red
    exit 1
}
