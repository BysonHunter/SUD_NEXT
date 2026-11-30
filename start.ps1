param([switch]$Build, [switch]$NoBrowser)
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    if ($Build -or -not (Test-Path 'frontend/dist/index.html')) {
        & './scripts/build_frontend.ps1'
        docker compose build app
        if ($LASTEXITCODE -ne 0) { throw 'Docker build failed' }
    }
    docker compose up -d --no-build
    if ($LASTEXITCODE -ne 0) { throw 'Start failed. For the first start run ./start.ps1 -Build' }
    if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:8092' }
} finally { Pop-Location }
