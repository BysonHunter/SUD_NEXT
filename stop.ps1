$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try { docker compose stop app } finally { Pop-Location }
