param([switch]$BuildFrontend)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    py -3.11 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.11 x64 from python.org and retry.' }
}
& .venv/Scripts/python.exe -m pip install -r backend/requirements-desktop.txt
if ($LASTEXITCODE -ne 0) { throw 'Desktop dependency installation failed.' }
if ($BuildFrontend -or -not (Test-Path -LiteralPath 'frontend/dist/index.html')) {
    & scripts/build_frontend.ps1
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
}
Write-Host 'Ready. Run .\start_desktop.ps1. Docker is not required.'
