# SCANER Windows setup (REC-02)
#
# Prepares a working local installation: Python 3.12 virtual environment,
# pinned dependencies, the application package, the built frontend, one
# canonical data directory, and the database schema.
#
# REC-02 corrections to this script:
#   F-PKG-001  the frontend is BUILT here. The previous header claimed
#              "uses bundled frontend/dist assets; no frontend build
#              required", but dist/ is gitignored and was never shipped, so
#              installation produced a backend with no interface.
#   F-PKG-002  Python 3.12 is required and verified; the pinned lock cannot
#              build on 3.13+. The application package is installed too -
#              requirements.lock.txt alone leaves `scaner` unimportable.
#   F-PKG-003  the chosen data directory is written to scaner.config.json,
#              which the application, Alembic and the launcher all read, so
#              migrations and the running service cannot diverge.
#   F-PKG-004  native-host registration is NOT performed. The manifest still
#              carries REPLACE_WITH placeholders and browser autofill cannot
#              authenticate (F-BRW-001). Registering it would create the
#              appearance of a working integration. Deferred to REC-05.
#
# Not implemented here: uninstall and upgrade data preservation (F-PKG-005,
# REC-09). The previous -DeleteData switch was declared but never used by the
# script body, so it has been removed rather than left as a dead control.
#
# Run from anywhere; paths are anchored to this script.

[CmdletBinding()]
param(
  [string]$DataDir = "$env:LOCALAPPDATA\SCANER\data",
  [string]$PythonExe = "",
  [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"

function Invoke-Step {
  param([string]$Name, [scriptblock]$Action)
  Write-Host "`n=== $Name ===" -ForegroundColor Cyan
  & $Action
  # Native executables do not throw in PowerShell; check explicitly.
  if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {
    throw "$Name failed with exit code $LASTEXITCODE"
  }
}

$AppRoot  = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Backend  = Join-Path $AppRoot "backend"
$Frontend = Join-Path $AppRoot "frontend"
$VenvPy   = Join-Path $Backend ".venv\Scripts\python.exe"

Write-Host "SCANER setup" -ForegroundColor Green
Write-Host "  application root : $AppRoot"
Write-Host "  data directory   : $DataDir"

# --- 1. locate Python 3.12 ---------------------------------------------
if (-not $PythonExe) {
  $candidates = @()
  try { $candidates += (& py -3.12 -c "import sys; print(sys.executable)" 2>$null) } catch {}
  try { $candidates += (& uv python find 3.12 2>$null) } catch {}
  $PythonExe = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $PythonExe -or -not (Test-Path $PythonExe)) {
  throw ("Python 3.12 not found. Install it (for example `uv python install 3.12`) " +
         "or pass -PythonExe <path>. The pinned dependencies in " +
         "backend\requirements.lock.txt cannot build on Python 3.13 or newer: " +
         "pydantic_core and pillow have no wheels and PyO3 refuses to compile.")
}
$pyVersion = & $PythonExe -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($pyVersion -ne "3.12") { throw "Expected Python 3.12, found $pyVersion at $PythonExe" }
Write-Host "  interpreter      : $PythonExe (Python $pyVersion)"

# --- 2. data directory and shared configuration -------------------------
Invoke-Step "Data directory and shared configuration" {
  New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
  & $PythonExe -c @"
import json, pathlib, sys
cfg = pathlib.Path(r'$AppRoot') / 'scaner.config.json'
existing = {}
if cfg.exists():
    try: existing = json.loads(cfg.read_text(encoding='utf-8')) or {}
    except Exception: existing = {}
existing['data_dir'] = str(pathlib.Path(r'$DataDir').resolve())
cfg.write_text(json.dumps(existing, indent=2) + '\n', encoding='utf-8')
print('wrote', cfg)
"@
}

# --- 3. backend environment ---------------------------------------------
Invoke-Step "Python virtual environment" {
  & $PythonExe -m venv (Join-Path $Backend ".venv")
}
Invoke-Step "Pinned dependencies" {
  & $VenvPy -m pip install --upgrade pip --quiet
  & $VenvPy -m pip install -r (Join-Path $Backend "requirements.lock.txt")
}
Invoke-Step "Windows-only dependencies" {
  # Required by the WIA scanner adapter and the UI Automation companion.
  & $VenvPy -m pip install pywin32 comtypes
}
Invoke-Step "Application package" {
  # requirements.lock.txt cannot express the editable project install, so
  # without this step `import scaner` fails and nothing runs.
  Push-Location $Backend
  try { & $VenvPy -m pip install -e . --no-deps } finally { Pop-Location }
}

# --- 4. frontend build ---------------------------------------------------
if ($SkipFrontend) {
  Write-Host "`nSkipping frontend build (-SkipFrontend). The application will " `
             "serve no interface until 'npm ci; npm run build' is run in $Frontend." `
             -ForegroundColor Yellow
} else {
  Invoke-Step "Frontend build (Node required)" {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
      throw ("npm not found. Node.js is REQUIRED: the built frontend is not " +
             "shipped in source control, and the backend serves it from " +
             "frontend\dist.")
    }
    Push-Location $Frontend
    try {
      & npm ci
      if ($LASTEXITCODE -ne 0) { throw "npm ci failed ($LASTEXITCODE)" }
      & npm run build
      if ($LASTEXITCODE -ne 0) { throw "npm run build failed ($LASTEXITCODE)" }
    } finally { Pop-Location }
  }
  if (-not (Test-Path (Join-Path $Frontend "dist\index.html"))) {
    throw "Frontend build reported success but dist\index.html is missing."
  }
}

# --- 5. database schema ---------------------------------------------------
Invoke-Step "Database migrations" {
  Push-Location $Backend
  try {
    # Same resolver as the launcher, via scaner.config.json written above.
    $env:SCANER_DATA_DIR = $DataDir
    & (Join-Path $Backend ".venv\Scripts\alembic.exe") upgrade head
  } finally {
    Pop-Location
    Remove-Item Env:\SCANER_DATA_DIR -ErrorAction SilentlyContinue
  }
}

# --- 6. summary -----------------------------------------------------------
Write-Host "`nSCANER setup complete." -ForegroundColor Green
Write-Host "  Data directory : $DataDir"
Write-Host "  Start          : py packaging\launcher.py start"
Write-Host "  Diagnostics    : py packaging\launcher.py diagnostics"
Write-Host ""
Write-Host "Not configured by this script (deliberately):" -ForegroundColor Yellow
Write-Host "  - Browser native-host registration: incomplete and non-functional"
Write-Host "    (F-PKG-004, F-BRW-001) - deferred to REC-05."
Write-Host "  - Local OCR: install Tesseract with Bengali and set"
Write-Host "    SCANER_TESSERACT_BIN, or place a portable engine in"
Write-Host "    feasibility\tools\tesseract-win (F-ENV-001)."
Write-Host "  - Production encryption: set SCANER_ENV=production, SCANER_DB_KEY"
Write-Host "    and SCANER_MASTER_KEY_B64. Backup and restore are NOT yet"
Write-Host "    recoverable (F-DATA-001/002) - do not store real data."
