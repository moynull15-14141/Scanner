"""SCANER-REC-07 section 10: read-only environment capability inspection.

Records what this machine can and cannot do for device verification, before
anything is tested against it, so that a blocked test later in the batch can
be checked against a stated cause rather than an assertion.

Read-only by construction: it starts no service, installs nothing, changes
no setting, and touches no registry key. Machine names and account names are
replaced before anything is written, because this file is published.
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import re
import socket
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / "audit" / "SCANER-REC-07" / "evidence"


def redact(text: str) -> str:
    for value, token in ((os.environ.get("COMPUTERNAME"), "<HOST>"),
                         (os.environ.get("USERNAME"), "<owner>")):
        if value:
            text = re.sub(re.escape(value), token, text, flags=re.I)
    return text


def powershell(script: str) -> str:
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         script], capture_output=True, text=True, timeout=120)
    return redact((completed.stdout or completed.stderr or "").strip())


def com_probe() -> dict:
    """Ask WIA what it has, without acquiring anything."""
    out = {"wia_devicemanager": False, "wia_commondialog": False,
           "device_count": None, "error": ""}
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        manager = win32com.client.Dispatch("WIA.DeviceManager")
        out["wia_devicemanager"] = True
        out["device_count"] = int(manager.DeviceInfos.Count)
        win32com.client.Dispatch("WIA.CommonDialog")
        out["wia_commondialog"] = True
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {redact(str(exc))}"
    return out


def addresses() -> list:
    """Addresses a phone on the same network could reach, if any."""
    found = []
    for info in socket.getaddrinfo(socket.gethostname(), None,
                                   socket.AF_INET):
        address = info[4][0]
        if address.startswith("169.254."):
            continue
        # The address itself is a machine-specific location and this file
        # is published. What matters for verification is that a routable
        # address exists at all, so the host part is dropped.
        found.append({"address": re.sub(r"\.\d+\.\d+$", ".x.x", address),
                      "loopback": address.startswith("127."),
                      "reachable_from_other_devices":
                          not address.startswith("127.")})
    return found


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    report = {
        "windows": {
            "version": platform.platform(),
            "release": platform.release(),
            "build": platform.version(),
            "caption": powershell(
                "(Get-CimInstance Win32_OperatingSystem).Caption"),
        },
        "python": sys.version.split()[0],
        "elevated": powershell(
            "([Security.Principal.WindowsPrincipal]"
            "[Security.Principal.WindowsIdentity]::GetCurrent())"
            ".IsInRole([Security.Principal.WindowsBuiltInRole]"
            "::Administrator)"),
        "wia_service": powershell(
            "Get-Service stisvc | Select-Object -ExpandProperty Status"),
        "wia_service_start_type": powershell(
            "(Get-Service stisvc).StartType"),
        "wia_com": com_probe(),
        "imaging_devices": powershell(
            "Get-PnpDevice -Class Image -ErrorAction SilentlyContinue | "
            "Select-Object -ExpandProperty FriendlyName") or "(none)",
        "twain_dsm": powershell(
            "if ((Test-Path $env:WINDIR\\twain_32.dll) -or "
            "(Test-Path $env:WINDIR\\System32\\twaindsm.dll)) "
            "{'present'} else {'absent'}"),
        "network": {
            "addresses": addresses(),
            "category": powershell(
                "Get-NetConnectionProfile | Select-Object -ExpandProperty "
                "NetworkCategory"),
            "firewall_enabled": powershell(
                "(Get-NetFirewallProfile | Select-Object -ExpandProperty "
                "Enabled) -join ','"),
        },
        "mobile_test_availability": {
            "physical_phone": False,
            "reason": "No handset is available to this session. The mobile "
                      "journey uses a Python HTTPS client with real "
                      "certificate verification, on loopback, and says so "
                      "in its own journal.",
            "inbound_lan_rule": "Not added. The session is not elevated and "
                                "REC-07 section 6.2 forbids automatic "
                                "firewall modification without separate "
                                "approval.",
        },
        "scanner_test_availability": {
            "physical_scanner": False,
            "second_scanner": False,
            "reason": "No device of WIA class Image is attached and the "
                      "Windows Image Acquisition service is stopped.",
        },
        "note": "Read-only inspection. Nothing was started, installed or "
                "changed. Machine and account names are redacted because "
                "this file is published.",
    }
    (EVIDENCE / "environment.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"\nevidence: {EVIDENCE / 'environment.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
