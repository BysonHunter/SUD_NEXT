param([switch]$Build,[switch]$Console)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($Build -or -not (Test-Path -LiteralPath '.venv/Scripts/pythonw.exe')) {
    & (Join-Path $PSScriptRoot 'setup_desktop.ps1') -BuildFrontend:$Build
}
$env:PYTHONPATH=Join-Path $PSScriptRoot 'backend/src'
$env:PYTHONIOENCODING='utf-8'
if ($Console) {
    & .venv/Scripts/python.exe -m sudnext.desktop
} else {
    Start-Process -FilePath (Join-Path $PSScriptRoot '.venv/Scripts/pythonw.exe') -ArgumentList @('-m','sudnext.desktop') -WorkingDirectory $PSScriptRoot -WindowStyle Normal
}
