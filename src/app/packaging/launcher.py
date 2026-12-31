#!/usr/bin/env python3
"""SCANER unified launcher.

Starts and stops the local backend (which also serves the built frontend),
reports health and diagnostics, and never prints key material.

REC-02 corrections:
  F-PKG-003  the data directory comes from scaner.core.paths, the single
             resolver shared with the application and the Alembic
             environment, so migrations and the service cannot diverge.
  F-PKG-007  runtime state (the pid file) lives in the resolved data
             directory instead of a hardcoded path.
  F-PKG-008  shutdown is requested gracefully before escalating, and the
             outcome reported is the outcome observed.
  F-PKG-009  an already-running instance is detected and a second start is
             refused rather than orphaning the first process.
  F-PKG-001  a missing frontend build is reported as a blocking condition
             rather than silently serving an API with no interface.

Unfinished integrations are labelled as such and refuse to pretend they are
operational (see `register-native-host`).
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Reuse the application's own resolver rather than re-deriving defaults.
sys.path.insert(0, str(ROOT / "backend" / "src"))
from scaner.core import paths  # noqa: E402

PORT = int(os.environ.get("SCANER_PORT", "8765"))
STILL_ACTIVE = 259


def data_dir() -> Path:
    return paths.resolve_data_dir()


def pid_file() -> Path:
    return data_dir() / "launcher.pid"


def frontend_dist() -> Path:
    return ROOT / "frontend" / "dist"


def venv_python() -> Path:
    if sys.platform == "win32":
        return ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
    return ROOT / "backend" / ".venv" / "bin" / "python"


# --- process helpers ---------------------------------------------------

def _process_alive(pid: int) -> bool:
    """Whether a pid is a live process.

    On Windows ``os.kill(pid, 0)`` calls TerminateProcess and would kill the
    target, so liveness is checked through the Win32 API instead.
    """
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _read_pid() -> int | None:
    path = pid_file()
    if not path.exists():
        return None
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def _running_pid() -> int | None:
    """A live pid from the pid file, cleaning up a stale file."""
    pid = _read_pid()
    if pid is None:
        return None
    if _process_alive(pid):
        return pid
    try:
        pid_file().unlink()
    except OSError:
        pass
    return None


def health(port: int = PORT) -> dict:
    """Query the real health endpoint.

    The launcher previously polled /api/v1/system/health, which does not
    exist: the system router is mounted at prefix /api/v1 and declares
    @router.get("/health"), so the endpoint is /api/v1/health. The old URL
    returned 404 for every request, so `health` and `diagnostics` reported
    the service as unhealthy even while it was serving correctly, and the
    port-conflict check in `start` could never fire (REC-02, found by
    runtime verification).
    """
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/v1/health",
                timeout=3) as response:
            return {"healthy": response.status == 200,
                    "endpoint": f"http://127.0.0.1:{port}/api/v1/health"}
    except Exception as exc:  # noqa: BLE001
        return {"healthy": False, "error": type(exc).__name__}


# --- commands ----------------------------------------------------------

def start(production: bool = False, allow_no_frontend: bool = False) -> int:
    existing = _running_pid()
    if existing is not None:
        # F-PKG-009: never spawn a second instance over a live one.
        print(f"SCANER already running pid={existing} "
              f"http://127.0.0.1:{PORT} (use restart). Not starting a second "
              f"instance.")
        return 3
    if health().get("healthy"):
        print(f"Port {PORT} already serving a healthy SCANER instance that "
              f"this launcher did not start. Refusing to start a second one.")
        return 3

    python = venv_python()
    if not python.exists():
        print(f"Backend environment missing: {python}\n"
              f"Create it with Python 3.12 and install "
              f"backend/requirements.lock.txt (see packaging/windows/README.md).")
        return 2

    if not (frontend_dist() / "index.html").exists():
        # F-PKG-001: the UI is not optional; say so instead of serving a
        # headless API that looks like a successful start.
        message = (f"Frontend build missing: {frontend_dist()/'index.html'}\n"
                   f"Run `npm ci && npm run build` in frontend/ first; the "
                   f"backend serves the built assets and has no interface "
                   f"without them.")
        if not allow_no_frontend:
            print(message + "\nUse --allow-no-frontend for API-only testing.")
            return 2
        print("WARNING: " + message)

    resolved = data_dir()
    env = dict(os.environ)
    env["SCANER_DATA_DIR"] = str(resolved)
    if production:
        env["SCANER_ENV"] = "production"
        if not env.get("SCANER_DB_KEY") or not env.get("SCANER_MASTER_KEY_B64"):
            print("Production requires SCANER_DB_KEY (SQLCipher) and "
                  "SCANER_MASTER_KEY_B64 (OS keystore); refusing "
                  "plaintext fallback.")
            return 2
    elif not env.get("SCANER_DB_KEY"):
        # This used to be env.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC",
        # "1"): the launcher granted the application permission to store data
        # unencrypted, on the operator's behalf, without telling them. The
        # application's own guard works -- a keyless migration is refused and
        # names SCANER_DB_KEY -- but nothing reached it, because the default
        # startup path answered the question before it was asked. Starting
        # SCANER with no key produced a running server, HTTP 200 on /health,
        # and a `SQLite format 3` plaintext database holding whatever was put
        # into it (F-SEC-010).
        #
        # Permission to run unencrypted now has to come from the person
        # starting the program. A guard that the caller satisfies on your
        # behalf is not a guard.
        if env.get("SCANER_ALLOW_PLAINTEXT_SYNTHETIC") != "1":
            print("Refusing to start without SCANER_DB_KEY: the workspace "
                  "database would be\nstored UNENCRYPTED.\n\n"
                  "  To run encrypted (normal use):\n"
                  "      set SCANER_DB_KEY to the SQLCipher key\n\n"
                  "  To run unencrypted anyway, for SYNTHETIC development "
                  "data only:\n"
                  "      set SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1\n\n"
                  "Never point an unencrypted workspace at real documents or "
                  "identity records.")
            return 2
        print("WARNING: starting with NO database encryption because "
              "SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1.\n"
              "         The workspace database is stored in plaintext. "
              "Synthetic data only.")

    resolved.mkdir(parents=True, exist_ok=True)
    log_dir = resolved / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "server.log"

    # The server must not inherit this console. Previously it did, so the
    # child held the launcher's stdout open and `start`/`restart` never
    # returned to the shell - the command appeared to hang (REC-02, found by
    # runtime verification). Server output goes to a log file in the data
    # directory instead, and the process is detached.
    creationflags = 0
    if sys.platform == "win32":
        creationflags = (subprocess.CREATE_NEW_PROCESS_GROUP
                         | subprocess.DETACHED_PROCESS)
    with open(log_path, "ab", buffering=0) as log:
        process = subprocess.Popen(
            [str(python), "-m", "uvicorn", "scaner.main:app",
             "--app-dir", str(ROOT / "backend/src"),
             "--host", "127.0.0.1", "--port", str(PORT)],
            env=env, stdout=log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
            start_new_session=(sys.platform != "win32"))
    pid_file().write_text(str(process.pid))

    # Report a start only once it actually answers.
    deadline = time.time() + 30
    ready = False
    while time.time() < deadline:
        if health().get("healthy"):
            ready = True
            break
        if not _process_alive(process.pid):
            break
        time.sleep(0.5)

    print(f"SCANER {'started' if ready else 'start FAILED'} "
          f"pid={process.pid} http://127.0.0.1:{PORT}")
    print(f"Data directory: {resolved} (source: {paths.resolved_source()})")
    print(f"Server log: {log_path}")
    if not ready:
        print("The service did not become healthy within 30s; see the log "
              "above for the reason.")
        return 1
    return 0


def stop(timeout: float = 10.0) -> int:
    """Request graceful shutdown, escalate if needed, report what happened."""
    pid = _read_pid()
    if pid is None:
        print("SCANER not running (no pid file); nothing to stop.")
        return 0
    if not _process_alive(pid):
        try:
            pid_file().unlink()
        except OSError:
            pass
        print(f"SCANER not running (stale pid {pid} removed); "
              f"user data preserved.")
        return 0

    graceful = False
    if sys.platform != "win32":
        try:
            os.kill(pid, signal.SIGTERM)
            deadline = time.time() + timeout
            while time.time() < deadline:
                if not _process_alive(pid):
                    graceful = True
                    break
                time.sleep(0.25)
        except OSError as exc:
            print(f"Could not signal pid {pid}: {exc}")
    # On Windows the server is started detached, so it has no console to
    # receive CTRL_BREAK and no unrelated process can ask it to exit; the
    # attempt is skipped rather than reported as an error. See the note
    # printed below.

    escalated = False
    if not graceful and _process_alive(pid):
        escalated = True
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        deadline = time.time() + 5
        while time.time() < deadline and _process_alive(pid):
            time.sleep(0.25)

    alive = _process_alive(pid)
    if not alive:
        try:
            pid_file().unlink()
        except OSError:
            pass
    # F-PKG-008: report the observed outcome, not an assumed one.
    if alive:
        print(f"FAILED to stop pid {pid}; it is still running. "
              f"User data preserved.")
        return 1
    if escalated:
        print(f"SCANER stopped pid={pid} by forced termination after "
              f"{timeout:.0f}s; user data preserved.")
        if sys.platform == "win32":
            # Not a defect: a console server cannot be asked to exit from an
            # unrelated process on Windows. CTRL_BREAK only reaches a process
            # group sharing the caller's console, and `taskkill` without /F
            # reports "can only be terminated forcefully". SQLite is opened in
            # WAL mode, which is crash-consistent, so an abrupt stop does not
            # corrupt the database or the vault. A supervised service wrapper
            # that shuts down in-process is packaging work (REC-09).
            print("  (Windows: console processes cannot be signalled from "
                  "another process; WAL journaling keeps this consistent.)")
        return 0
    print(f"SCANER stopped pid={pid} gracefully; user data preserved.")
    return 0


def register_native_host(extension_id: str) -> dict:
    """Not operational - see F-PKG-004 (REC-05).

    Deliberately refuses rather than writing a manifest that cannot work:
    the checked-in manifest still carries REPLACE_WITH placeholders, the
    installer registers that placeholder file rather than any manifest this
    command writes, and Chrome on Windows cannot launch a .py file as a
    native messaging host. Browser autofill additionally cannot authenticate
    at all (F-BRW-001). Presenting registration as succeeding would be false.
    """
    return {
        "registered": False,
        "status": "not_operational",
        "findings": ["F-PKG-004", "F-BRW-001"],
        "batch": "REC-05",
        "reason": ("Native-host registration is incomplete and browser "
                   "autofill cannot authenticate; registration is disabled "
                   "until REC-05 rebuilds the host authentication path, "
                   "the manifest and the installer registration together."),
        "extension_id_supplied": bool(extension_id),
    }


def diagnostics() -> dict:
    pid = _running_pid()
    report = {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "launcher_python_is_venv": Path(sys.executable).resolve()
        == venv_python().resolve() if venv_python().exists() else False,
        "backend_env_present": venv_python().exists(),
        "frontend_built": (frontend_dist() / "index.html").exists(),
        "running_pid": pid,
        "health": health(),
        "integrations": {
            "browser_extension": "not_operational (F-BRW-001, REC-05)",
            "native_host_registration": "not_operational (F-PKG-004, REC-05)",
            "desktop_companion": "not_operational (F-DESK-001, REC-06)",
            "scanner_device_selection": "defective (F-SCAN-001, REC-07)",
            "mobile_capture": "not_operational (F-MOB-001, REC-07)",
            "backup_restore": "not_operational (F-DATA-001/002, REC-03)",
        },
    }
    report.update(paths.describe())
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command",
                        choices=["start", "stop", "restart", "health",
                                 "diagnostics", "register-native-host"])
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--allow-no-frontend", action="store_true",
                        help="start without a built frontend (API only)")
    parser.add_argument("--extension-id", default="")
    args = parser.parse_args()
    if args.command == "start":
        raise SystemExit(start(args.production, args.allow_no_frontend))
    if args.command == "stop":
        raise SystemExit(stop())
    if args.command == "restart":
        code = stop()
        if code != 0:
            raise SystemExit(code)
        raise SystemExit(start(args.production, args.allow_no_frontend))
    if args.command == "register-native-host":
        print(json.dumps(register_native_host(args.extension_id), indent=2))
        raise SystemExit(1)
    print(json.dumps(diagnostics() if args.command == "diagnostics"
                     else health(), indent=2))
