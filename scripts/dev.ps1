# Windows equivalent of the Makefile.   Usage: .\scripts\dev.ps1 <setup|seed|api|ui|demo|test|lint|db-integrity|backup-test>
param([Parameter(Position = 0)][string]$Target = "help")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
$omni = Join-Path $root ".venv\Scripts\omni.exe"

switch ($Target) {
  "setup" {
    if (-not (Test-Path $venvPy)) { python -m venv .venv }
    & $venvPy -m pip install -q --upgrade pip
    & $venvPy -m pip install -q -e ".[dev]"
    & $omni setup
    Push-Location manthan-ui; npm install; Pop-Location
  }
  "seed" { & $omni db migrate; & $omni seed }
  "api" { & $omni serve }
  "ui" { Push-Location manthan-ui; npm run dev; Pop-Location }
  "demo" {
    & $omni db migrate; & $omni seed
    Start-Process -FilePath $omni -ArgumentList "serve" -WorkingDirectory $root
    Push-Location manthan-ui; npm run dev; Pop-Location
  }
  "test" { & $venvPy -m pytest -q }
  "lint" { & (Join-Path $root ".venv\Scripts\ruff.exe") check . }
  "db-integrity" { & $omni db integrity }
  "backup-test" {
    & $omni db backup ./data/backup.sqlite3
    & $omni db restore ./data/backup.sqlite3 --verify --target ./data/restore-check.sqlite3
  }
  "actor" { & $omni worker actor }
  "sleep" { & $omni sleep }
  "replay" { & $omni replay }
  "redteam" { & $omni redteam }
  "e2e" { & $venvPy -m pytest -q tests/test_governance.py -k "full_flow or tampering" }
  default { Write-Host "Targets: setup seed api ui demo test lint db-integrity backup-test actor sleep replay redteam e2e" }
}
