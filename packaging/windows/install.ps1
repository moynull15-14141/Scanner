# SCANER Windows installation (source; installer runtime unverified)
# Preserves user data on upgrade/uninstall unless -DeleteData is given.
param([switch]$DeleteData)
$ErrorActionPreference = "Stop"
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.lock.txt
Push-Location frontend; npm ci; npm run build; Pop-Location
# Native host registration (Chrome + Edge)
$manifest = Resolve-Path packaging\windows\com.scaner.host.json
foreach ($browser in @("Google\Chrome", "Microsoft\Edge")) {
  reg add "HKCU\Software\$browser\NativeMessagingHosts\com.scaner.host" `
    /ve /t REG_SZ /d $manifest /f
}
Write-Host "SCANER installed. Start: python packaging\launcher.py start --production"
