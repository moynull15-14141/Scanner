"""REC-08 Phase J: the connected browser runs, with the registry restored.

The extension reaches SCANER through a native messaging host, and a browser
will only launch a host that is registered under
``HKCU\\Software\\<vendor>\\NativeMessagingHosts``. The Product Owner
authorised creating that one key per browser for the duration of a
verification run, with strict conditions: preserve any pre-existing
registration, register only the verified manifest, use disposable profiles and
synthetic data, touch nothing else, and restore the original state afterwards
**including when the run fails**.

That last condition is why this wrapper exists rather than a note in a report.
REC-05 and REC-06 registered the host from inside the journey and removed it
afterwards by hand, which works until a run crashes. Here the snapshot, the
run and the removal are one operation: the removal is in a ``finally``, and
the state is read back and compared against the snapshot before the script
reports anything.

    python run_browser_verification.py [--browser edge|chrome|both]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REC05 = ROOT / "audit" / "SCANER-REC-05" / "scripts"
if str(REC05) not in sys.path:
    sys.path.insert(0, str(REC05))

EVIDENCE = ROOT / "audit" / "SCANER-REC-08" / "evidence" / "browser"
NATIVE_HOST = ROOT / "src" / "app" / "extension" / "native-host"
HOST_KEY = "com.scaner.host"
VENDORS = {
    "chrome": r"HKCU:\Software\Google\Chrome\NativeMessagingHosts",
    "edge": r"HKCU:\Software\Microsoft\Edge\NativeMessagingHosts",
}

PS = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]


def powershell(command: str) -> str:
    done = subprocess.run(PS + [command], capture_output=True, text=True,
                          timeout=240)
    if done.returncode != 0:
        raise RuntimeError(f"powershell failed:\n{done.stdout}\n{done.stderr}")
    return done.stdout


def snapshot() -> dict:
    """Every native-messaging host registered for this user, and its manifest.

    The whole parent key, not only ours: the condition is that nothing else
    changes, and the only way to show that is to record everything before and
    compare everything after. Four unrelated applications register hosts on
    this machine.
    """
    script = """
      $out = @{}
      foreach ($pair in @(
          @('chrome','HKCU:\\Software\\Google\\Chrome\\NativeMessagingHosts'),
          @('edge','HKCU:\\Software\\Microsoft\\Edge\\NativeMessagingHosts'))) {
        $vendor = $pair[0]; $path = $pair[1]
        if (Test-Path $path) {
          $hosts = @{}
          foreach ($child in Get-ChildItem $path) {
            $value = (Get-ItemProperty $child.PSPath).'(default)'
            $hosts[$child.PSChildName] = "$value"
          }
          $out[$vendor] = @{ exists = $true; hosts = $hosts }
        } else {
          $out[$vendor] = @{ exists = $false; hosts = @{} }
        }
      }
      $out | ConvertTo-Json -Depth 6 -Compress
    """
    return json.loads(powershell(script))


def remove_registration(browser: str) -> str:
    return powershell(
        f"& '{NATIVE_HOST / 'uninstall-host.ps1'}' -Browser {browser}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=["edge", "chrome", "both"],
                        default="both")
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    before = snapshot()
    (EVIDENCE / "registry-before.json").write_text(
        json.dumps(before, indent=2, sort_keys=True), encoding="utf-8")

    # Condition 1. A pre-existing SCANER registration belongs to the operator's
    # own install, and this run would overwrite the manifest path it points at.
    # Rather than save and restore somebody's working setup, stop.
    existing = {v: s["hosts"][HOST_KEY] for v, s in before.items()
                if HOST_KEY in s.get("hosts", {})}
    if existing:
        print("A SCANER host is already registered; refusing to overwrite it:")
        for vendor, value in existing.items():
            print(f"  {vendor}: {value}")
        print("Remove it with native-host/uninstall-host.ps1 and re-run, or "
              "run the verification on a machine without an install.")
        return 2
    print("No pre-existing SCANER registration. Hosts already registered "
          "(left untouched):")
    for vendor, state in before.items():
        print(f"  {vendor}: {sorted(state['hosts'])}")

    result = {"browser": args.browser, "started": time.time()}
    try:
        run = subprocess.run(
            [sys.executable, str(REC05 / "verify_browser_journey.py"),
             "--browser", args.browser,
             "--evidence-dir", str(EVIDENCE)]
            + (["--only", *args.only] if args.only else []),
            cwd=str(REC05), text=True, timeout=5400)
        result["exit_code"] = run.returncode
    finally:
        # Condition 7: restore, whatever happened above.
        result["cleanup"] = remove_registration("Both")
        after = snapshot()
        (EVIDENCE / "registry-after.json").write_text(
            json.dumps(after, indent=2, sort_keys=True), encoding="utf-8")
        result["registry_restored"] = after == before
        result["scaner_host_absent"] = all(
            HOST_KEY not in state.get("hosts", {})
            for state in after.values())
        (EVIDENCE / "registry-verification.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8")
        print("\n--- registry ---")
        print(result["cleanup"].strip())
        print(f"restored to the recorded state : {result['registry_restored']}")
        print(f"com.scaner.host absent         : "
              f"{result['scaner_host_absent']}")
        if not result["registry_restored"]:
            print("DIFFERENCE between before and after:")
            print(json.dumps({"before": before, "after": after}, indent=2))
    return 0 if result.get("exit_code") == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
