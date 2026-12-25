# SCANER Windows installation (source; installer runtime unverified)
# Uses bundled frontend/dist assets; no frontend build required.
# Preserves user data on upgrade/uninstall unless -DeleteData is given.
param([switch]$DeleteData, [string]$DataDir = "$env:LOCALAPPDATA\SCANER\data")
$ErrorActionPreference = "Stop"
$env:SCANER_DATA_DIR = $DataDir
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
py -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.lock.txt
# Windows-only WIA dependency
backend\.venv\Scripts\pip install pywin32 comtypes
Push-Location backend
$env:SCANER_ALLOW_PLAINTEXT_SYNTHETIC = ""
..\backend\.venv\Scripts\alembic upgrade head
Pop-Location
# Native host registration (Chrome + Edge, separate extension IDs)
foreach ($browser in @("Google\Chrome", "Microsoft\Edge")) {
  $manifest = Resolve-Path extension\native-host\com.scaner.host.json
  reg add "HKCU\Software\$browser\NativeMessagingHosts\com.scaner.host" `
    /ve /t REG_SZ /d $manifest /f
}
Write-Host "SCANER installed. Data: $DataDir"
Write-Host "Start: py packaging\launcher.py start"
