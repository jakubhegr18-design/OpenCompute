param(
    [switch]$InstallBuildTool
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Project virtual environment not found at $python"
}

& $python -m pip show pyinstaller *> $null
if ($LASTEXITCODE -ne 0) {
    if (-not $InstallBuildTool) {
        throw "PyInstaller is not installed. Re-run with -InstallBuildTool to install the build-only dependency."
    }
    & $python -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller installation failed" }
}

Push-Location $repo
try {
    & $python -m PyInstaller --noconfirm --clean --onefile `
        --name OpenCompute `
        --hidden-import opencompute.coordinator.main `
        opencompute\desktop.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }
    Write-Host "Built dist\OpenCompute.exe"
}
finally {
    Pop-Location
}
