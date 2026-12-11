# ==============================================================================
# Installateur Automatique Clé-en-Main Windows 11 — SSBU Ultimate RL Bot
# Ne nécessite ni Python préinstallé, ni Rust, ni compilateur C !
# ==============================================================================

$BotRoot = Split-Path -Parent $PSScriptRoot
Set-Location $BotRoot

Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host "   INSTALLATION AUTOMATIQUE DU BOT IA SSBU (WINDOWS 11)           " -ForegroundColor Cyan
Write-Host "==================================================================" -ForegroundColor Cyan
Write-Host ""

# ------------------------------------------------------------------------------
# ÉTAPE 1 : GESTIONNAIRE PYTHON RAPIDE 'uv' (AUTO-INSTALL SI ABSENT)
# ------------------------------------------------------------------------------
function Find-UvExe {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($candidate in @(
        (Join-Path $env:USERPROFILE ".local\bin\uv.exe"),
        (Join-Path $env:USERPROFILE ".cargo\bin\uv.exe"),
        (Join-Path $env:LOCALAPPDATA "uv\uv.exe")
    )) {
        if (Test-Path $candidate) { return $candidate }
    }
    return $null
}

$UvExe = Find-UvExe
if (-not $UvExe) {
    Write-Host "[1/4] Installation automatique de 'uv' (gestionnaire Python autonome)..." -ForegroundColor Yellow
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $UvExe = Find-UvExe
    if (-not $UvExe) {
        throw "Impossible de localiser uv.exe après l'installation. Redémarrez le terminal et relancez."
    }
}
Write-Host "[1/4] Gestionnaire uv détecté : $UvExe" -ForegroundColor Green

# ------------------------------------------------------------------------------
# ÉTAPE 2 : CRÉATION DE L'ENVIRONNEMENT PYTHON 3.12 + DÉPENDANCES IA
# ------------------------------------------------------------------------------
Write-Host "[2/4] Téléchargement automatique de Python + PyTorch + PPO + PyQt6 (.venv)..." -ForegroundColor Yellow
$ErrorActionPreference = "Continue"
& $UvExe sync --python 3.12 --no-install-project
if ($LASTEXITCODE -ne 0) {
    & $UvExe sync
    if ($LASTEXITCODE -ne 0) {
        throw "Échec de la création de l'environnement Python (.venv)."
    }
}
Write-Host "[2/4] Environnement Python IA (.venv) installé avec succès !" -ForegroundColor Green

# Vérification automatique de compatibilité Blackwell sm_120 (RTX 5050 / RTX 5060 / 5070 / 5080 / 5090)
$VenvPyCheck = Join-Path $BotRoot ".venv\Scripts\python.exe"
$NeedsCu128Upgrade = & $VenvPyCheck -c "import torch; print('UPGRADE' if (torch.cuda.is_available() and torch.cuda.get_device_properties(0).major >= 12 and 'sm_120' not in torch.cuda.get_arch_list()) else 'OK')" 2>$null
if ($NeedsCu128Upgrade -match "UPGRADE") {
    Write-Host "      -> GPU NVIDIA Blackwell RTX 50xx (sm_120) détecté : mise à niveau vers PyTorch CUDA 12.8 (cu128)..." -ForegroundColor Yellow
    & $UvExe pip install --python $VenvPyCheck --reinstall torch --index-url https://download.pytorch.org/whl/cu128
}

# ------------------------------------------------------------------------------
# ÉTAPE 3 : PILOTE WINDOWS MANETTE VIRTUELLE ViGEmBus (REQUIS PAR vgamepad)
# ------------------------------------------------------------------------------
Write-Host "[3/4] Vérification du pilote de manette virtuelle Xbox 360 (ViGEmBus)..." -ForegroundColor Yellow
$VigemDevice = Get-PnpDevice -FriendlyName "*ViGEm*" -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq "OK" }

if ($VigemDevice) {
    Write-Host "[3/4] Pilote ViGEmBus déjà installé et actif !" -ForegroundColor Green
} else {
    Write-Host "      -> ViGEmBus absent : lancement de l'installation automatique..." -ForegroundColor Yellow
    $InstalledVigem = $false
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Start-Process -FilePath "winget" -ArgumentList "install --id Nefarius.ViGEmBus -e --accept-package-agreements --accept-source-agreements" -Verb RunAs -Wait
        if ($?) { $InstalledVigem = $true }
    }
    if (-not $InstalledVigem) {
        $VigemExe = Join-Path $env:TEMP "ViGEmBus_Setup.exe"
        Invoke-WebRequest -Uri "https://github.com/nefarius/ViGEmBus/releases/download/v1.22.0/ViGEmBus_1.22.0_x64_x86_arm64.exe" -OutFile $VigemExe
        Start-Process -FilePath $VigemExe -Verb RunAs -Wait
    }
    Write-Host "[3/4] Installation de ViGEmBus terminée (redémarrez Windows si la manette virtuelle n'est pas détectée)." -ForegroundColor Green
}

# ------------------------------------------------------------------------------
# ÉTAPE 4 : DÉPLOIEMENT DU PLUGIN SKYLINE RAM 60 FPS DANS RYUJINX
# ------------------------------------------------------------------------------
Write-Host "[4/4] Déploiement hors-ligne du plugin Skyline RAM 60 FPS dans Ryujinx..." -ForegroundColor Yellow
$DefaultRyuDir = Join-Path $env:APPDATA "Ryujinx"
$DeployScript  = Join-Path $BotRoot "skyline_telemetry_plugin\install_plugin.ps1"

if (Test-Path $DefaultRyuDir) {
    & powershell -ExecutionPolicy Bypass -File $DeployScript -RyujinxDataDir $DefaultRyuDir
} else {
    Write-Host "      -> Dossier standard %APPDATA%\Ryujinx non trouvé (Ryujinx pas encore lancé ou en mode Portable)." -ForegroundColor Yellow
    Write-Host "      -> Création préventive dans $DefaultRyuDir (vous pourrez aussi choisir un dossier Portable depuis le bouton de l'interface du Bot !)." -ForegroundColor Yellow
    & powershell -ExecutionPolicy Bypass -File $DeployScript -RyujinxDataDir $DefaultRyuDir
}

# Vérification finale de santé Python + Profil Matériel NVIDIA RTX
$VenvPy = Join-Path $BotRoot ".venv\Scripts\python.exe"
& $VenvPy -c "from src.brain.rtx_gpu_optimizer import get_optimal_rtx_profile; p = get_optimal_rtx_profile('auto'); print('[AUTO-TEST OK]', p.short_label, '|', p.diagnostic_note)"

Write-Host ""
Write-Host "==================================================================" -ForegroundColor Green
Write-Host " INSTALLATION TERMINÉE ! Double-cliquez sur 2_LANCER_LE_BOT.bat   " -ForegroundColor Green
Write-Host "==================================================================" -ForegroundColor Green
