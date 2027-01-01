# Build dist\ChessTrainingStudio.exe (single file, Stockfish bundled).
# Usage (from the project folder, venv active):   .\build.ps1
param(
    [string]$Python = "python",
    [switch]$SkipTests
)
# Not "Stop": PyInstaller logs to stderr, which Windows PowerShell 5.1 would treat
# as a terminating error. Failures are detected through $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

if (-not (Test-Path "assets\engine\stockfish.exe")) {
    throw "assets\engine\stockfish.exe is missing - see assets\engine\README.md"
}

if (-not $SkipTests) {
    Write-Host "Running tests..." -ForegroundColor Cyan
    & $Python -m pytest -q -p no:cacheprovider
    if ($LASTEXITCODE -ne 0) { throw "Tests failed - not building." }
}

Write-Host "Rendering icon..." -ForegroundColor Cyan
& $Python packaging\make_icon.py assets\app.ico
if ($LASTEXITCODE -ne 0) { Write-Warning "Icon generation failed; building without an icon." }

# Keep PyInstaller's work folder short: Qt plugin paths break past Windows' 260-char limit.
$work = Join-Path $env:TEMP "cts_build"
Write-Host "Building (this takes a minute or two)..." -ForegroundColor Cyan
& $Python -m PyInstaller --noconfirm --clean --workpath $work --distpath dist packaging\ChessTrainingStudio.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

Copy-Item "assets\engine\Stockfish-COPYING.txt" "dist\Stockfish-COPYING.txt" -Force
if (Test-Path "assets\engine\maia\lc0-COPYING.txt") {
    Copy-Item "assets\engine\maia\lc0-COPYING.txt" "dist\lc0-COPYING.txt" -Force
}
$exe = Get-Item "dist\ChessTrainingStudio.exe"
Write-Host ("Built {0} ({1:N0} MB)" -f $exe.FullName, ($exe.Length / 1MB)) -ForegroundColor Green
