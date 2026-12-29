# Build Nettoyeur de Disque: PyInstaller one-dir + Inno Setup installer.
# Usage: .\build.ps1 [-SkipInstaller]
#   -SkipInstaller : PyInstaller only (used before `vpk pack` for Velopack releases)
param([switch]$SkipInstaller)
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$venvPy = Join-Path $root '.venv\Scripts\python.exe'
if (Test-Path $venvPy) {
    $python = $venvPy
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $python = (Get-Command python).Source
} else {
    throw 'Python introuvable (ni .venv local, ni python dans le PATH)'
}
$basePrefix = (& $python -c "import sys; print(sys.base_prefix)").Trim()

# Free-threaded builds ship a python3t.dll forwarder in abi3t-compat that cryptography's
# Rust extension needs; standard GIL builds on CI do not have it and do not need it.
$abi3t = Join-Path $basePrefix 'abi3t-compat\python3t.dll'
$pyiArgs = @(
    '--noconfirm', '--clean', '--windowed',
    '--name', 'NettoyeurDeDisque',
    '--icon', 'assets\icon.ico',
    '--add-data', 'assets;assets',
    '--exclude-module', 'PySide6.QtWebEngineCore',
    '--exclude-module', 'PySide6.QtWebEngineWidgets',
    '--exclude-module', 'PySide6.QtPdf'
)
if (Test-Path $abi3t) {
    $pyiArgs += @('--add-binary', "$abi3t;.")
} else {
    Write-Host "python3t.dll absent ($abi3t) - build GIL standard, pas de shim necessaire"
}

Remove-Item (Join-Path $root 'NettoyeurDeDisque.spec') -ErrorAction SilentlyContinue
Remove-Item (Join-Path $root 'dist\NettoyeurDeDisque') -Recurse -Force -ErrorAction SilentlyContinue

& $python -m PyInstaller @pyiArgs main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller a echoue (code $LASTEXITCODE)" }

$exe = Join-Path $root 'dist\NettoyeurDeDisque\NettoyeurDeDisque.exe'
if ($SkipInstaller) {
    Write-Host "OK -> $exe (installateur Inno ignore)"
    exit 0
}

$iscc = Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'
& $iscc 'installer.iss'
if ($LASTEXITCODE -ne 0) { throw "ISCC a echoue (code $LASTEXITCODE)" }

$version = (Select-String -Path 'installer.iss' -Pattern '#define MyAppVersion "([^"]+)"').Matches[0].Groups[1].Value
$setup = Join-Path $root "installer\NettoyeurDeDisque-Setup-$version.exe"
Write-Host "OK -> $setup"
