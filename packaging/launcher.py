#!/usr/bin/env python3
"""SCANER unified launcher (PH-11.05).

Starts/stops the local backend (which serves the frontend), health
checks, native-host registration and diagnostics without sensitive
values. Production mode refuses plaintext database fallback.
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def health(port: int = 8765) -> dict:
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/v1/system/health",
                timeout=3) as response:
            return {"healthy": response.status == 200}
    except Exception as exc:  # noqa: BLE001
        return {"healthy": False, "error": type(exc).__name__}


def start(production: bool = False) -> int:
    env = dict(os.environ)
    env.setdefault("SCANER_DATA_DIR", str(ROOT / "data"))
    if production:
        env["SCANER_ENV"] = "production"
        if not env.get("SCANER_DB_KEY") or not env.get("SCANER_MASTER_KEY_B64"):
            print("Production requires SCANER_DB_KEY (SQLCipher) and "
                  "SCANER_MASTER_KEY_B64 (OS keystore); refusing "
                  "plaintext fallback.")
            return 2
    else:
        env.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
    python = ROOT / "backend/.venv/Scripts/python.exe" \
        if sys.platform == "win32" else ROOT / "backend/.venv/bin/python"
    process = subprocess.Popen(
        [str(python), "-m", "uvicorn", "scaner.main:app",
         "--app-dir", str(ROOT / "backend/src"),
         "--host", "127.0.0.1", "--port", "8765"], env=env)
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data/launcher.pid").write_text(str(process.pid))
    print(f"SCANER started pid={process.pid} http://127.0.0.1:8765")
    return 0


def stop() -> int:
    pid_file = ROOT / "data/launcher.pid"
    if pid_file.exists():
        pid = int(pid_file.read_text())
        try:
            os.kill(pid, 15)
        except OSError:
            pass
        pid_file.unlink()
    print("SCANER stopped; user data preserved")
    return 0


def register_native_host(extension_id: str) -> dict:
    """Write Chrome/Edge native-host manifest (Windows registry step
    documented in packaging/windows/README.md)."""
    manifest = {
        "name": "com.scaner.host",
        "description": "SCANER local service bridge",
        "path": str(ROOT / "extension/native-host/scaner_host.py"),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{extension_id}/"],
    }
    target = ROOT / "packaging/windows/com.scaner.host.json"
    target.write_text(json.dumps(manifest, indent=2))
    return {"manifest": str(target)}


def diagnostics() -> dict:
    return {"platform": sys.platform, "python": sys.version.split()[0],
            "health": health(),
            "data_dir_exists": (ROOT / "data").exists(),
            "frontend_built": (ROOT / "frontend/dist/index.html").exists()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command",
                        choices=["start", "stop", "restart", "health",
                                 "diagnostics", "register-native-host"])
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--extension-id", default="")
    args = parser.parse_args()
    if args.command == "start":
        raise SystemExit(start(args.production))
    if args.command == "stop":
        raise SystemExit(stop())
    if args.command == "restart":
        stop()
        raise SystemExit(start(args.production))
    if args.command == "register-native-host":
        print(json.dumps(register_native_host(args.extension_id)))
    else:
        print(json.dumps(diagnostics() if args.command == "diagnostics"
                         else health(), indent=2))
