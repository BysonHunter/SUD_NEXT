$ErrorActionPreference='Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    docker compose exec -T app python -m unittest discover -s backend/tests -v
    if ($LASTEXITCODE -ne 0) { throw 'Backend tests failed' }
    & './scripts/build_frontend.ps1'
} finally { Pop-Location }
