<#
.SYNOPSIS
    Register the SCANER native-messaging host for Chrome and/or Edge.

.DESCRIPTION
    Resolves F-PKG-004. The shipped manifest carried literal placeholders --
    "REPLACE_WITH_ABSOLUTE_PATH/scaner_host.py" and
    "chrome-extension://REPLACE_WITH_EXTENSION_ID/" -- and the README asked the
    operator to edit them by hand and then create the registry key themselves.
    Nothing validated the result, so the common outcome was a registered host
    pointing at a path that did not exist, which the browser reports as
    "Specified native messaging host not found" with no clue which of the three
    things was wrong.

    This script writes the manifest, writes the launcher, creates the key, and
    then verifies all three by reading them back. It is user-scoped: HKCU only,
    no administrator rights, nothing outside the current user's profile.

    Every change it makes is listed by -WhatIf and undone by uninstall-host.ps1.

.PARAMETER ExtensionId
    The 32-character unpacked-extension id, from edge://extensions or
    chrome://extensions with Developer mode on. Required: a host registered for
    the wrong id is the failure this script exists to prevent, so it is not
    guessed and not defaulted to a wildcard.

.PARAMETER Browser
    Chrome, Edge, or Both (default).

.PARAMETER PythonPath
    Interpreter to run the host with. Defaults to the backend virtual
    environment, which is the one known to have the project's dependencies.

.EXAMPLE
    .\install-host.ps1 -ExtensionId abcdefghijklmnopabcdefghijklmnop -Browser Edge
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[a-p]{32}$')]
    [string]$ExtensionId,

    [ValidateSet('Chrome', 'Edge', 'Both')]
    [string]$Browser = 'Both',

    [string]$PythonPath,

    # Pins the host to one SCANER workspace. Leave it unset for an ordinary
    # install: the host then resolves the workspace exactly as the application
    # does. Set it when several workspaces exist on one machine, or for a
    # verification run against a disposable one, so the host cannot end up
    # serving a different workspace than the operator is looking at.
    [string]$DataDir
)

$ErrorActionPreference = 'Stop'
$HostName = 'com.scaner.host'
$HostDir = $PSScriptRoot
$HostScript = Join-Path $HostDir 'scaner_host.py'

# The generated manifest and launcher go under the user's profile, NOT into the
# repository. They carry this machine's absolute paths, this install's
# extension id and, with -DataDir, a workspace path -- and an earlier version
# of this script wrote them over the tracked template beside scaner_host.py,
# so an ordinary install dirtied the working tree and one operator's machine
# layout was committed by accident (F-PKG-015). The registry key can point
# anywhere, so there is no reason for them to live in the source tree.
$GenDir = Join-Path $env:LOCALAPPDATA 'SCANER\native-host'
$ManifestPath = Join-Path $GenDir "$HostName.json"
$LauncherPath = Join-Path $GenDir 'scaner-host.bat'
if (-not (Test-Path $GenDir)) {
    if ($PSCmdlet.ShouldProcess($GenDir, 'create host directory')) {
        New-Item -ItemType Directory -Path $GenDir -Force | Out-Null
    }
}
Write-Host "Generated   : $GenDir"

if (-not (Test-Path $HostScript)) {
    throw "Host script not found: $HostScript"
}

# --- resolve the interpreter -------------------------------------------------
if (-not $PythonPath) {
    $candidate = Join-Path $HostDir '..\..\backend\.venv\Scripts\python.exe'
    $candidate = [System.IO.Path]::GetFullPath($candidate)
    if (Test-Path $candidate) {
        $PythonPath = $candidate
    } else {
        $fromPath = (Get-Command python -ErrorAction SilentlyContinue).Source
        if (-not $fromPath) {
            throw ("No Python interpreter found. Pass -PythonPath explicitly. " +
                   "Expected the backend venv at $candidate")
        }
        $PythonPath = $fromPath
        Write-Warning ("Using $PythonPath. The backend virtual environment was " +
                       "not found, so the host will run on an interpreter that " +
                       "may not match the application's.")
    }
}
Write-Host "Interpreter : $PythonPath"
Write-Host "Host script : $HostScript"
Write-Host "Extension   : chrome-extension://$ExtensionId/"

# --- launcher ----------------------------------------------------------------
# Chrome executes the manifest's "path" directly and will not run a .py file,
# so a .bat wrapper is required. The interpreter is baked in rather than left
# to `py` or PATH, because PATH differs between the shell that installs and
# the browser that launches.
# The host re-reads the manifest the browser matched, so it must be told which
# file that is now that it no longer sits beside the script.
$pin = "set `"SCANER_HOST_MANIFEST=$ManifestPath`""
if ($DataDir) {
    $resolved = [System.IO.Path]::GetFullPath($DataDir)
    if (-not (Test-Path $resolved)) {
        throw "Data directory not found: $resolved"
    }
    # setlocal in the generated file keeps these to the host process. Without
    # it they would leak into whatever else the browser launches from the
    # same console.
    $pin = "$pin`r`nset `"SCANER_DATA_DIR=$resolved`""
    Write-Host "Workspace   : $resolved"
}
$launcher = @"
@echo off
REM Generated by install-host.ps1. Re-run that script instead of editing this.
setlocal
$pin
"$PythonPath" "$HostScript" %*
"@
if ($PSCmdlet.ShouldProcess($LauncherPath, 'write launcher')) {
    Set-Content -Path $LauncherPath -Value $launcher -Encoding ascii
}

# --- manifest ----------------------------------------------------------------
$manifest = [ordered]@{
    name            = $HostName
    description     = 'SCANER local service bridge'
    path            = $LauncherPath
    type            = 'stdio'
    allowed_origins = @("chrome-extension://$ExtensionId/")
}
if ($PSCmdlet.ShouldProcess($ManifestPath, 'write host manifest')) {
    # Written without a byte-order mark. Windows PowerShell 5.1's
    # `Set-Content -Encoding utf8` prepends one, and Chrome's JSON parser --
    # like Python's -- rejects a BOM before the opening brace. The symptom is
    # the worst kind: registration reports success, the browser launches the
    # host, and the host refuses every request because it cannot read its own
    # manifest.
    [System.IO.File]::WriteAllText(
        $ManifestPath,
        ($manifest | ConvertTo-Json -Depth 4),
        (New-Object System.Text.UTF8Encoding $false))
}

# --- registry ----------------------------------------------------------------
$targets = @()
if ($Browser -in 'Chrome', 'Both') {
    $targets += @{ Name = 'Chrome'; Key = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\$HostName" }
}
if ($Browser -in 'Edge', 'Both') {
    $targets += @{ Name = 'Edge'; Key = "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$HostName" }
}

foreach ($target in $targets) {
    if ($PSCmdlet.ShouldProcess($target.Key, 'register native messaging host')) {
        New-Item -Path $target.Key -Force | Out-Null
        Set-ItemProperty -Path $target.Key -Name '(Default)' -Value $ManifestPath
        Write-Host "Registered  : $($target.Name)"
    }
}

# --- verify, rather than assume ----------------------------------------------
# The point of the script. Each of these was a way the manual procedure failed
# silently, and each is now checked by reading back what was actually written.
if (-not $WhatIfPreference) {
    $problems = @()
    if (-not (Test-Path $ManifestPath)) { $problems += 'manifest was not written' }
    if (-not (Test-Path $LauncherPath)) { $problems += 'launcher was not written' }

    $written = Get-Content $ManifestPath -Raw | ConvertFrom-Json
    if (-not (Test-Path $written.path)) {
        $problems += "manifest path does not exist: $($written.path)"
    }
    if ($written.allowed_origins -match 'REPLACE_WITH') {
        $problems += 'manifest still contains a placeholder origin'
    }
    if ($written.path -match 'REPLACE_WITH') {
        $problems += 'manifest still contains a placeholder path'
    }
    if ($written.allowed_origins -notcontains "chrome-extension://$ExtensionId/") {
        $problems += 'manifest does not allow the extension id given'
    }
    foreach ($target in $targets) {
        $value = (Get-ItemProperty -Path $target.Key -Name '(Default)' -ErrorAction SilentlyContinue).'(Default)'
        if ($value -ne $ManifestPath) {
            $problems += "$($target.Name) key does not point at the manifest"
        }
    }

    # And the host must actually start and speak the protocol -- launched the
    # way the browser will launch it. Calling the interpreter directly would
    # skip the .bat the manifest names, and with it the workspace the bat
    # pins, so the check would pass on a launcher the browser cannot use.
    $probe = & $LauncherPath --selftest 2>&1 | Out-String
    $verified = $false
    if ($probe -match 'NOT VERIFIED') {
        # The host started and its registration is correct, but it had no
        # browser token, so not one route was actually exercised. Saying
        # "verified" here is how a bridge that has never reached the backend
        # comes to be reported as working -- the shape of F-BRW-001.
        Write-Warning ("Host registered, but NOT verified: SCANER has not " +
                       "issued a browser token, so no request was sent.`n" +
                       "Start SCANER, choose Connect browser extension, then " +
                       "run:`n  $PythonPath $HostScript --selftest")
    } elseif ($probe -notmatch 'self-test: (PASS|FAIL)') {
        $problems += 'host did not run'
    } elseif ($probe -match 'self-test: FAIL') {
        Write-Warning ("Host ran but its self-test failed. This is usually SCANER " +
                       "not running; start SCANER and re-run:`n" +
                       "  $PythonPath $HostScript --selftest")
    } else {
        $verified = $true
    }

    if ($problems.Count) {
        Write-Host ''
        Write-Host 'INSTALL INCOMPLETE:' -ForegroundColor Red
        $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
        exit 1
    }
    Write-Host ''
    if ($verified) {
        Write-Host 'Host registered and verified.' -ForegroundColor Green
    } else {
        Write-Host 'Host registered. Verification pending - see the warning above.' -ForegroundColor Yellow
    }
    Write-Host "Remove with: .\uninstall-host.ps1 -Browser $Browser"
}
