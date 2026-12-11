# Script portable de déploiement (et recompilation optionnelle -Rebuild) du plugin Skyline RAM 60 FPS
# Fonctionne sur N'IMPORTE QUEL PC Windows 11 sans Rust installé grâce aux binaires prebuilt/ inclus !
param(
    [string]$RyujinxDataDir = "",
    [switch]$Rebuild = $false
)

$BotRoot     = Split-Path -Parent $PSScriptRoot
$PrebuiltExe = Join-Path $BotRoot "prebuilt\skyline_exefs"
$PrebuiltNro = Join-Path $BotRoot "prebuilt\plugins\libssbu_ai_telemetry.nro"

# Détection automatique du dossier de données Ryujinx (%APPDATA%\Ryujinx ou mode Portable)
if ([string]::IsNullOrWhiteSpace($RyujinxDataDir)) {
    $RyuProc = Get-Process Ryujinx* -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($RyuProc -and $RyuProc.Path) {
        $PortableCandidate = Join-Path (Split-Path -Parent $RyuProc.Path) "portable"
        if (Test-Path $PortableCandidate) {
            $RyujinxDataDir = $PortableCandidate
        }
    }
    if ([string]::IsNullOrWhiteSpace($RyujinxDataDir)) {
        $RyujinxDataDir = Join-Path $env:APPDATA "Ryujinx"
    }
}

$SkylineModDir = Join-Path $RyujinxDataDir "mods\contents\01006a800016e000\skyline"
$SkylineExefs  = Join-Path $SkylineModDir "exefs"
$PluginDestSd  = Join-Path $RyujinxDataDir "sdcard\atmosphere\contents\01006a800016e000\romfs\skyline\plugins"
$PluginDestMod = Join-Path $SkylineModDir "romfs\skyline\plugins"

Write-Host "=== Déploiement Skyline + Plugin Télémétrie RAM SSBU (Dossier: $RyujinxDataDir) ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $SkylineExefs, $PluginDestSd, $PluginDestMod | Out-Null

# 1. Installation du runtime Skyline ExeFS (hors-ligne depuis prebuilt/ ou téléchargement GitHub en secours)
if (Test-Path (Join-Path $PrebuiltExe "subsdk9")) {
    Copy-Item -Force (Join-Path $PrebuiltExe "*") $SkylineExefs
    Write-Host "[1/2] Runtime Skyline ExeFS installé hors-ligne depuis prebuilt/." -ForegroundColor Green
} elseif (-not (Test-Path (Join-Path $SkylineExefs "subsdk9"))) {
    Write-Host "[1/2] Téléchargement du runtime Skyline ExeFS..." -ForegroundColor Yellow
    $ZipTmp = Join-Path $env:TEMP "skyline_release.zip"
    Invoke-WebRequest -Uri "https://github.com/skyline-dev/skyline/releases/latest/download/skyline.zip" -OutFile $ZipTmp
    Expand-Archive -Path $ZipTmp -DestinationPath $SkylineModDir -Force
    Remove-Item $ZipTmp -Force -ErrorAction SilentlyContinue
}

# 2. Recompilation optionnelle uniquement si -Rebuild est demandé
if ($Rebuild) {
    $CargoCmd  = Get-Command cargo -ErrorAction SilentlyContinue
    $RustupCmd = Get-Command rustup -ErrorAction SilentlyContinue
    $CargoPath = if ($CargoCmd) { $CargoCmd.Source } else { Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe" }
    $RustupPath = if ($RustupCmd) { $RustupCmd.Source } else { Join-Path $env:USERPROFILE ".cargo\bin\rustup.exe" }
    $PythonPath = Join-Path $BotRoot ".venv\Scripts\python.exe"

    Write-Host "[Rebuild] Recompilation ARM64 via rustc + ld.lld..." -ForegroundColor Yellow
    $ErrorActionPreference = "Continue"
    & $RustupPath target add aarch64-unknown-none | Out-Null
    $LdLld = Get-ChildItem -Recurse (Join-Path $env:USERPROFILE ".rustup\toolchains") -Filter "ld.lld.exe" | Select-Object -First 1 -ExpandProperty FullName

    Push-Location $PSScriptRoot
    try {
        $env:RUSTFLAGS = "-C relocation-model=pic"
        & $CargoPath build --release --target aarch64-unknown-none
        $StaticLib = Join-Path $PSScriptRoot "target\aarch64-unknown-none\release\libssbu_ai_telemetry.a"
        $ElfOut    = Join-Path $PSScriptRoot "target\aarch64-unknown-none\release\libssbu_ai_telemetry.elf"
        $NroOut    = Join-Path $PSScriptRoot "target\aarch64-unknown-none\release\libssbu_ai_telemetry.nro"

        & $LdLld -shared --Bsymbolic --allow-shlib-undefined --export-dynamic --hash-style=sysv `
            -u __nro_header_start -u _mod_header -u MODULE_NAME -u main `
            -T (Join-Path $PSScriptRoot "link.T") $StaticLib -o $ElfOut
        & $PythonPath (Join-Path $PSScriptRoot "elf_to_nro.py") $ElfOut $NroOut
        Copy-Item -Force $NroOut $PrebuiltNro
    } finally {
        Pop-Location
    }
}

# 3. Copie du binaire NRO0 précompilé dans Ryujinx
if (-not (Test-Path $PrebuiltNro)) {
    throw "Binaire précompilé introuvable : $PrebuiltNro"
}

Copy-Item -Force $PrebuiltNro (Join-Path $PluginDestSd  "libssbu_ai_telemetry.nro")
Copy-Item -Force $PrebuiltNro (Join-Path $PluginDestMod "libssbu_ai_telemetry.nro")
Write-Host "[2/2] Plugin libssbu_ai_telemetry.nro déployé avec succès dans Ryujinx !" -ForegroundColor Green
