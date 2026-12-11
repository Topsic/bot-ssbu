# Copie Skyline + le plugin de telemetrie (libssbu_ai_telemetry.nro) dans Ryujinx.
# -RyujinxDataDir : dossier de donnees de Ryujinx (par defaut %APPDATA%\Ryujinx,
#                   ou le dossier "portable" a cote de Ryujinx.exe s'il existe).
# -Rebuild        : recompile le plugin (necessite Rust + la cible aarch64-unknown-none).
param(
    [string]$RyujinxDataDir = "",
    [switch]$Rebuild = $false
)

$ErrorActionPreference = "Stop"
$Root        = Split-Path -Parent $PSScriptRoot
$PrebuiltExe = Join-Path $PSScriptRoot "prebuilt\skyline_exefs"
$PrebuiltNro = Join-Path $PSScriptRoot "prebuilt\plugins\libssbu_ai_telemetry.nro"
$TitleId     = "01006a800016e000"   # Super Smash Bros. Ultimate

if ([string]::IsNullOrWhiteSpace($RyujinxDataDir)) {
    $proc = Get-Process Ryujinx* -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($proc -and $proc.Path) {
        $portable = Join-Path (Split-Path -Parent $proc.Path) "portable"
        if (Test-Path $portable) { $RyujinxDataDir = $portable }
    }
    if ([string]::IsNullOrWhiteSpace($RyujinxDataDir)) {
        $RyujinxDataDir = Join-Path $env:APPDATA "Ryujinx"
    }
}
Write-Host "    Dossier Ryujinx : $RyujinxDataDir"

$ModDir     = Join-Path $RyujinxDataDir "mods\contents\$TitleId\skyline"
$ExefsDir   = Join-Path $ModDir "exefs"
$PluginsMod = Join-Path $ModDir "romfs\skyline\plugins"
$PluginsSd  = Join-Path $RyujinxDataDir "sdcard\atmosphere\contents\$TitleId\romfs\skyline\plugins"
New-Item -ItemType Directory -Force -Path $ExefsDir, $PluginsMod, $PluginsSd | Out-Null

if ($Rebuild) {
    Push-Location $PSScriptRoot
    try {
        rustup target add aarch64-unknown-none | Out-Null
        $env:RUSTFLAGS = "-C relocation-model=pic"
        cargo build --release --target aarch64-unknown-none
        if ($LASTEXITCODE -ne 0) { throw "cargo build a echoue" }
        $lld = Get-ChildItem -Recurse (Join-Path $env:USERPROFILE ".rustup\toolchains") -Filter "ld.lld.exe" |
            Select-Object -First 1 -ExpandProperty FullName
        $out = Join-Path $PSScriptRoot "target\aarch64-unknown-none\release"
        & $lld -shared --Bsymbolic --allow-shlib-undefined --export-dynamic --hash-style=sysv `
            -u __nro_header_start -u _mod_header -u MODULE_NAME -u main `
            -T (Join-Path $PSScriptRoot "link.T") (Join-Path $out "libssbu_ai_telemetry.a") `
            -o (Join-Path $out "libssbu_ai_telemetry.elf")
        & (Join-Path $Root ".venv\Scripts\python.exe") (Join-Path $PSScriptRoot "elf_to_nro.py") `
            (Join-Path $out "libssbu_ai_telemetry.elf") (Join-Path $out "libssbu_ai_telemetry.nro")
        Copy-Item -Force (Join-Path $out "libssbu_ai_telemetry.nro") $PrebuiltNro
    } finally {
        Pop-Location
    }
}

Copy-Item -Force (Join-Path $PrebuiltExe "*") $ExefsDir
Copy-Item -Force $PrebuiltNro (Join-Path $PluginsMod "libssbu_ai_telemetry.nro")
Copy-Item -Force $PrebuiltNro (Join-Path $PluginsSd "libssbu_ai_telemetry.nro")
Write-Host "    Skyline + plugin copies dans $ModDir"
