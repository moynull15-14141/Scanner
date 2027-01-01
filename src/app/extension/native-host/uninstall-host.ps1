<#
.SYNOPSIS
    Remove the SCANER native-messaging host registration.

.DESCRIPTION
    Undoes install-host.ps1. Removes only the com.scaner.host key under the
    current user's Chrome and Edge NativeMessagingHosts, and leaves every other
    registered host alone -- several unrelated applications register hosts
    beside ours, and a cleanup script that removed the parent key would break
    them.

    The generated manifest and launcher -- under
    %LOCALAPPDATA%\SCANER\native-host, never in the repository -- stay on
    disk unless -RemoveFiles is given, so that re-registering does not have to
    regenerate them. Nothing inside the repository is touched either way.
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [ValidateSet('Chrome', 'Edge', 'Both')]
    [string]$Browser = 'Both',
    [switch]$RemoveFiles
)

$ErrorActionPreference = 'Stop'
$HostName = 'com.scaner.host'

$targets = @()
if ($Browser -in 'Chrome', 'Both') {
    $targets += @{ Name = 'Chrome'; Key = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\$HostName" }
}
if ($Browser -in 'Edge', 'Both') {
    $targets += @{ Name = 'Edge'; Key = "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$HostName" }
}

foreach ($target in $targets) {
    if (Test-Path $target.Key) {
        if ($PSCmdlet.ShouldProcess($target.Key, 'remove host registration')) {
            Remove-Item -Path $target.Key -Force
            Write-Host "Removed : $($target.Name)"
        }
    } else {
        Write-Host "Absent  : $($target.Name)"
    }
}

if ($RemoveFiles) {
    foreach ($name in @("$HostName.json", 'scaner-host.bat')) {
        $path = Join-Path (Join-Path $env:LOCALAPPDATA 'SCANER\native-host') $name
        if ((Test-Path $path) -and $PSCmdlet.ShouldProcess($path, 'delete')) {
            Remove-Item $path -Force
            Write-Host "Deleted : $name"
        }
    }
}

if (-not $WhatIfPreference) {
    $remaining = $targets | Where-Object { Test-Path $_.Key }
    if ($remaining) {
        Write-Host 'Some registrations remain:' -ForegroundColor Red
        $remaining | ForEach-Object { Write-Host "  - $($_.Key)" }
        exit 1
    }
    Write-Host 'Host registration removed.' -ForegroundColor Green
}
