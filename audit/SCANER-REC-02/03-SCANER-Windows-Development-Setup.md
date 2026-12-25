# SCANER — Reproducible Windows Development Setup

**Written for: an engineer setting SCANER up on a Windows PC for the first time.**

Verified end to end on Windows 10 Pro 10.0.19045 as a **standard (non-elevated) user** on
2026-12-25. Every command below was actually run; the recorded durations are measured,
not estimated.

> **Shell matters.** Run the **Node** steps from **PowerShell**. On this machine `fnm` is
> not initialised in Git Bash, and `npm ci` there fails with *"We can't find the
> necessary environment variables to replace the Node version"*. Python, Git and Alembic
> steps work in either shell; PowerShell is used throughout for consistency.

---

## 0. Prerequisites

| Required | Why | Check |
|---|---|---|
| Git | repository | `git --version` |
| Node 20+ and npm | frontend build | `node -v; npm -v` |
| `uv` | installs the project's Python without touching yours | `uv --version` |

**You do not need administrator rights.** Nothing below installs system-wide.

**You do not need to change your existing Python.** SCANER requires Python **3.12** and
will install its own, user-scoped. Any other Python you have stays the default.

---

## 1. Python 3.12 (user-scoped)

SCANER's pinned dependencies cannot be installed on Python 3.13+: `pydantic_core` and
`pillow` have no wheels and cannot build (PyO3 0.22.6 supports at most 3.13). Install a
user-scoped 3.12 — this does not alter your system or your default `python`:

```powershell
uv python install 3.12
uv python find 3.12     # prints the interpreter path
```

*Measured: exit 0 in 24.6 s.*

---

## 2. Backend environment

```powershell
Set-Location D:\office\scaner\src\app\backend

# Create the venv with the 3.12 interpreter (NOT your default python)
& (uv python find 3.12) -m venv .venv
.\.venv\Scripts\python.exe -V          # must print Python 3.12.x

.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pip install pywin32 comtypes
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
```

*Measured: lock install exit 0 in 71 s, 37 packages, zero source builds.*

**Do not skip the last line.** `requirements.lock.txt` carries only a comment in place of
the project itself (`# Editable Git install with no remote`), so without the editable
install the `scaner` package is not importable and every test fails at collection. This
is finding **F-PKG-012**.

`pywin32` and `comtypes` are Windows-only and absent from the lock file, which was
produced on Linux. They are needed by the scanner (WIA) and UIA companion paths.

---

## 3. OCR runtime — Tesseract with Bengali

SCANER uses a **workspace-local** Tesseract so the project owns its OCR runtime and no
system installation is required.

Place a Tesseract 5.4.0 Windows build at
`src\feasibility\tools\tesseract-win\` so that `tesseract-win\tesseract.exe` exists, then
add the Bengali language data, which the installer does not ship:

```powershell
Invoke-WebRequest `
  -Uri "https://github.com/tesseract-ocr/tessdata/raw/main/ben.traineddata" `
  -OutFile "D:\office\scaner\src\feasibility\tools\tesseract-win\tessdata\ben.traineddata"
```

Verify:

```powershell
& .\src\feasibility\tools\tesseract-win\tesseract.exe --version      # 5.4.0.20240606
& .\src\feasibility\tools\tesseract-win\tesseract.exe --list-langs   # ben, eng, osd
```

See `src/feasibility/tools/README.md` for exact provenance. The binaries are
deliberately not committed.

> **Note on `winget`.** `winget install UB-Mannheim.TesseractOCR` ignores both
> `--scope user` (exit 16, no user-scope installer exists) and `--location`, and installs
> system-wide **requiring elevation**, with no Bengali data and a `tessdata` directory you
> cannot write to. Prefer the workspace-local layout above.

If you keep Tesseract somewhere else, point SCANER at it explicitly:

```powershell
$env:SCANER_TESSERACT_BIN = "C:\path\to\tesseract.exe"
```

That override takes precedence over everything else.

---

## 4. Frontend

**PowerShell only.**

```powershell
Set-Location D:\office\scaner\src\app\frontend
npm ci
npm run build
```

*Measured: `npm ci` + build exit 0 in 44 s; `dist\` = 8 files, 1860 KB.*

The backend **will refuse to start** without `frontend\dist\index.html`. That is
deliberate (finding **F-PKG-001**): a backend with no UI used to start and serve 404s.
To start without a UI on purpose, pass `--allow-no-frontend`.

Optional typecheck: `npx tsc --noEmit` *(exit 0, 8.0 s)*.

---

## 5. Choose a data directory

SCANER resolves its data directory in one order, everywhere — application, Alembic and
launcher all share `scaner/core/paths.py`:

1. `SCANER_DATA_DIR` environment variable
2. `scaner.config.json` at the app root, key `data_dir`
3. platform default — `%LOCALAPPDATA%\SCANER\data`

For development, set it explicitly to an isolated directory:

```powershell
$env:SCANER_DATA_DIR = "D:\scaner-dev-data"
```

Confirm which source won:

```powershell
.\backend\.venv\Scripts\python.exe packaging\launcher.py diagnostics
# -> "data_dir_source": "environment" | "config" | "default"
```

---

## 6. Database

### Development (plaintext, synthetic data only)

```powershell
$env:SCANER_ALLOW_PLAINTEXT_SYNTHETIC = "1"
Set-Location D:\office\scaner\src\app\backend
.\.venv\Scripts\python.exe -m alembic upgrade head
```

*Measured: exit 0 in 2 s; 16 migrations, single head `25ea77d00143`, 32 tables.*

### Encrypted (SQLCipher — how production runs)

```powershell
$env:SCANER_DB_KEY = "<your key>"
.\.venv\Scripts\python.exe -m alembic upgrade head
```

**Production is fail-closed and must stay that way.** Without `SCANER_DB_KEY` it refuses
to start: *"SCANER_DB_KEY is required in production; plaintext fallback is not
available."* `SCANER_ALLOW_PLAINTEXT_SYNTHETIC` is for synthetic development data only —
never point it at real records.

---

## 7. Run

```powershell
Set-Location D:\office\scaner\src\app
.\backend\.venv\Scripts\python.exe packaging\launcher.py start
```

The server starts **detached**, with output to `<data_dir>\logs\server.log`. `start`
polls health for up to 30 s and only then reports success.

*Measured: start exit 0 in 5.5 s; restart exit 0 in 5.7 s.*

| Command | Behaviour |
|---|---|
| `start` | Refuses with **exit 3** if an instance is already running |
| `stop` | Reports the **observed** outcome; says so plainly if nothing was running |
| `restart` | Verified to preserve data across the cycle |
| `health` | `{"healthy": true}` against a running server |
| `diagnostics` | Includes an `integrations` map stating what is **not** operational |

Then open **http://127.0.0.1:8765/** — SCANER binds loopback only.

> On Windows, `stop` is a **forced** termination and the launcher says so. A console
> process cannot be signalled from another process; `taskkill` without `/F` is refused by
> Windows. WAL journaling keeps the database consistent. A supervised wrapper is
> registered as **F-PKG-013** for REC-09.

---

## 8. Tests

```powershell
Set-Location D:\office\scaner\src\app\backend
.\.venv\Scripts\python.exe -m pytest -q
```

*Measured: **45 passed, 1 failed** in 70.4 s.*

**One failure is expected right now:** `tests/test_ph1203.py::test_carryover`. Backup
verification always returns `verified=false` on Windows because `storage_key` stores
backslashes while zip arcnames are normalised to forward slashes. This is a known,
registered defect — **F-DATA-007 (P0)**, assigned to REC-03. A clean run is 45/46 until
it is fixed.

Tests write to the system temp directory via `tests/conftest.py`. Do not reintroduce the
hardcoded `/tmp/scaner-test-data` paths: on Windows those resolve to the drive root.

`pytest-timeout` is not installed; `--timeout` is not available.

---

## 9. Automated installation

`packaging\windows\install.ps1` performs steps 1–6 in one pass. It is anchored to its own
location, so it can be run from anywhere.

It deliberately **does not** register the browser native messaging host — no `reg add`,
no `NativeMessagingHosts`. That integration is not operational (**F-PKG-004**,
**F-BRW-001**, REC-05), and the script prints a *"Not configured by this script
(deliberately)"* section rather than implying otherwise.

---

## 10. What does not work yet

Do not expect these to function; they are registered defects, not setup mistakes.

| Area | Status | Batch |
|---|---|---|
| Browser extension and native messaging host | Not installed, not registered | REC-05 |
| Desktop / system-wide autofill (UIA companion) | Not operational | REC-06 |
| Hardware scanner (WIA) | Device-absent path only | REC-07 |
| Mobile capture | Pairing/upload API only; no real-phone path | REC-07 |
| Backup verification | Always `false` on Windows (F-DATA-007) | REC-03 |

`launcher.py diagnostics` reports all of these under `integrations`, with finding IDs and
owning batches, so the running system tells you the truth about itself.
