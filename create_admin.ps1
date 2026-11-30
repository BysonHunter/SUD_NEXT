$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & './start.ps1' -NoBrowser
    docker compose exec app python -m sudnext.accounts
    if ($LASTEXITCODE -ne 0) { throw 'Administrator setup failed.' }
} finally { Pop-Location }
