param([switch]$Console)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$branch=& git -c "safe.directory=$($PSScriptRoot.Replace('\','/'))" branch --show-current
if ($branch -notin @('main','experiment/kidney-region-growing','feature/clinical-hybrid-ui')) {
    throw 'Select main, experiment/kidney-region-growing or feature/clinical-hybrid-ui first.'
}
if (-not (Test-Path -LiteralPath '.venv/Scripts/pythonw.exe')) {
    & (Join-Path $PSScriptRoot 'setup_desktop.ps1') -BuildFrontend
} else {
    $npm=Join-Path $PSScriptRoot '.tools/node-v26.13.1-win-x64/npm.cmd'
    if (-not (Test-Path -LiteralPath $npm)) {$npm='npm.cmd'}
    $nodeFolder=Split-Path -Parent $npm
    if ($nodeFolder) {$env:PATH="$nodeFolder;$env:PATH"}
    Push-Location frontend
    try {& $npm run build; if ($LASTEXITCODE -ne 0) {throw 'Frontend build failed'}}
    finally {Pop-Location}
}
$env:PYTHONPATH=Join-Path $PSScriptRoot 'backend/src'
$env:PYTHONIOENCODING='utf-8'
$arguments=@('-m','sudnext.desktop','--port','8094','--data','data/experiment-desktop')
if ($Console) {& .venv/Scripts/python.exe @arguments}
else {
    Start-Process -FilePath (Join-Path $PSScriptRoot '.venv/Scripts/pythonw.exe') -ArgumentList $arguments -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
}
