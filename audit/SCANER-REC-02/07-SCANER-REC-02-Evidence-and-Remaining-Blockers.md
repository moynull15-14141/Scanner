# SCANER-REC-02 — Evidence for Resolved Findings and Remaining Blockers

Companion to `01-SCANER-REC-02-Implementation-and-Verification-Report.md`. Every claim
below cites an observed command or file change. Nothing is asserted from source reading
alone.

---

## 1. Resolved findings — evidence

**20 of 75 findings resolved: 5 P0, 9 P1, 6 P2.**
All 12 findings the REC-01 roadmap assigned to REC-02 are closed, plus 8 discovered
during this batch.

### P0

| Finding | Evidence |
|---|---|
| **F-PKG-001** — built frontend absent | `npm ci` + `npm run build` exit 0 (44 s); `dist/` 8 files / 1860 KB; `GET /` → **200** serving `assets/index-Dp_sWA0r.js`; screenshot `screenshots/01-ui-served-windows.png`. Launcher now refuses to start without `dist/index.html`. `install.ps1` builds it, and `test_installer_builds_frontend_and_app_package` asserts `npm ci` and `npm run build` are present. |
| **F-PKG-002** — pinned deps uninstallable | Python 3.12.13 user-scoped via `uv` (exit 0, 24.6 s). `pip install -r requirements.lock.txt` → **exit 0 in 71 s**, 37 packages, zero source builds. Baseline for comparison: exit 1 after 567 s on Python 3.14. No dependency upgraded. |
| **F-PKG-003** — installer and launcher disagree on data directory | New `scaner/core/paths.py` is the single resolver (stdlib-only so the launcher can import it): `SCANER_DATA_DIR` → `scaner.config.json` → platform default. `install.ps1` writes the config; `launcher.py diagnostics` reports `data_dir_source`. |
| **F-ENV-001** — Tesseract absent | Workspace-local Tesseract **5.4.0.20240606** at `src/feasibility/tools/tesseract-win/`. `--list-langs` → `ben`, `eng`, `osd`. Bengali fixture `-l ben` **PASS in 0.773 s**; `-l ben+eng` reads both scripts. Proven again live in core workflow step 3 (36 words, 3.2 s). |
| **F-PKG-012** *(new)* — lock file cannot express the editable install | 23 of 24 suites errored at collection with `ModuleNotFoundError: No module named 'scaner'` until `pip install -e . --no-deps` (exit 0). Step added to `install.ps1` and the setup instructions; suite now collects and 45 of 46 pass. |

### P1

| Finding | Evidence |
|---|---|
| **F-REPO-001** — not a Git repository | Canonical repo established; 35 commits imported; `HEAD` = `bc0dcf1`. Relocation proven lossless: `:src/app` tree = `bc0dcf1^{tree}` = `24c3532783d6dfa10eb68c10eeea6526a4629b3b`. Commit `044db2e`. |
| **F-REPO-002** — requirements not version-controlled | Commit `b5c2b5d`, 162 files. Confirmed never tracked before: `git log --all --diff-filter=A --name-only` showed 210 files ever tracked and no `prd\|architect\|feasib` match. Secret scan clean. |
| **F-OCR-001** — Linux-only engine discovery | `engine.py` now layout-aware: `SCANER_TESSERACT_BIN` → bundled root (`tesseract-win/` or `tesseract-root/`) with Windows vs POSIX layout detection → PATH. Proven by live OCR in workflow step 3. |
| **F-ARCH-001** — settings capture env at import | All fields now `field(default_factory=...)`; `reload()` mutates in place so the 11 `from scaner.core.config import settings` consumers observe updates. `validate()` fail-closed logic unchanged and re-verified (production refuses without `SCANER_DB_KEY`). |
| **F-PKG-010** *(new)* — health queried a nonexistent route | Probe: `/api/v1/health` → **200**, `/api/v1/system/health` → **404**. Before: `{"healthy": false, "error": "HTTPError"}`. After: **`{"healthy": true}`**; connection refused once stopped. |
| **F-PKG-011** *(new)* — start/restart never returned | Before: `restart` exceeded a **300 s** timeout. After detaching the child (`stdin=DEVNULL`, `CREATE_NEW_PROCESS_GROUP\|DETACHED_PROCESS`, output to `<data_dir>/logs/server.log`): **start exit 0 in 5.5 s**, **restart exit 0 in 5.7 s**. |
| **F-PDF-001** *(new)* — Linux-only Bengali font glob | `test_pdf_completion::test_completion` failed with U+25A0 tofu at `pdf/router.py:294`. New `_bengali_font_candidates()` honours `SCANER_BENGALI_FONT`, workspace fonts, Windows font directories and the original Linux globs. Test now passes. |
| **F-TEST-001** *(new)* — tests hardcode `/tmp` | 23 files called `os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")`, resolving to the Windows **drive root**. `tests/conftest.py` added; imported first, so the per-module `setdefault` calls are inert. Suite now writes only under the system temp directory. |
| **F-TEST-003** *(new)* — a test enforced a defect | `test_installer_uses_bundled_frontend` asserted `"npm" not in script`. Replaced by `test_installer_builds_frontend_and_app_package`, asserting `npm ci`, `npm run build`, `3.12`, `pip install -e .`, `SCANER_DATA_DIR`, `scaner.config.json`, `pywin32`, and that `reg add` and `NativeMessagingHosts` are **absent**. 5 passed. |

### P2

| Finding | Evidence |
|---|---|
| **F-ARCH-002** — engine created at import | Lazy `get_engine()` / `get_session_factory()` / `reset_engine()` plus PEP 562 `__getattr__`, so existing `from scaner.db.session import engine, SessionLocal` imports still work (23 tests, `migrations/env.py`, `jobs/router.py`, `jobs/worker.py`). `make_engine()` body **byte-identical**. |
| **F-PKG-007** — pid file outside the data directory | `pid_file()` = `data_dir()/"launcher.pid"`. |
| **F-PKG-008** — shutdown always reported success | Now reports the observed outcome: `stopped pid=8684 by forced termination after 10s`, and when nothing is running, `SCANER not running (no pid file); nothing to stop`. |
| **F-PKG-009** — no duplicate-instance detection | Second `start` → **exit 3**, `already running pid=…; Not starting a second instance`. Stale pid files cleaned. `_process_alive()` uses `OpenProcess` + `GetExitCodeProcess` because `os.kill(pid, 0)` on Windows calls `TerminateProcess` and would kill the probed process. |
| **F-TEST-002** *(new)* — locale encoding on Bengali files | Five `read_text()` calls in `test_ph1205b.py` now pass `encoding="utf-8"`. 5 passed in 0.06 s. |
| **F-TEST-004** *(new)* — test asserted Linux-only behaviour | `test_scanner.py` now accepts 501 or 404 with the matching error codes, asserting 501 strictly only off Windows. Passes on Windows. |

---

## 2. Remaining blockers

**55 findings open: 19 P0, 27 P1, 9 P2.**

| Batch | Open | Theme |
|---|---|---|
| REC-03 | 14 | Data, retention, security — **includes the new F-DATA-007** |
| REC-05 | 9 | Browser extension and native messaging host |
| REC-06 | 9 | Desktop / system-wide autofill (UIA companion) |
| REC-07 | 14 | Hardware scanner and mobile capture |
| REC-08 | 5 | UX refinements (U01–U22) |
| REC-09 | 3 | Packaging lifecycle — **includes the new F-PKG-013** |
| REC-10 | 1 | Remaining |

### 2.1 Blockers the Architect should weigh first

**F-DATA-007 (P0, REC-03) — backup verification is inoperative on Windows.**
`storage_key` stores `str(WindowsPath)` with backslashes; `backup_archive` normalises zip
arcnames to `/` while the manifest keeps `\`, so every entry mismatches.
`tests/test_ph1203.py::test_carryover` **fails**: `assert False is True`. The owner cannot
confirm a backup is restorable. It also makes a vault **non-portable** between Windows and
POSIX hosts — arguably the more serious consequence. Not fixed here: REC-02 forbids
expanding scope, and the fix needs a data migration.

> This finding **corrects REC-01**, which stated backup verify "will essentially always
> return `verified=true`". On Windows it always returns **false**.

**C25 (Defective) — browser autofill is not operational.**
The extension **token API** works and is test-verified, but the extension and native
messaging host are not installed or registered. REC-02 stopped the system from implying
otherwise: `register-native-host` now refuses with
`{"registered": false, "status": "not_operational", ...}` and `diagnostics` labels it.

**Windows system-wide autofill — a P0 requirement carrying no weight.**
The UIA companion is non-functional (`repro_uia.py` → `AttributeError: 'dict' object has
no attribute 'label'`; `is_password` → `False`, so password fields are not detected). It
appears in the registers only as F-DESK-001…008 and has **no capability row**, so an
owner-approved P0 requirement is invisible in the completion metrics. See report §8 for
the proposed C41 reconciliation (overall 68.0% → 66.1%; core MVP 78.6% → 75.9%).

**F-PKG-013 (P2, REC-09) — no graceful shutdown on Windows.**
A detached console process cannot be signalled cross-process:
`GenerateConsoleCtrlEvent` → `[WinError 87]`, and `taskkill` without `/F` is refused by
Windows. Every stop is forced. WAL journaling keeps the database consistent, so there is
no data-loss defect today. Mitigated honestly rather than masked.

### 2.2 Checks still blocked by environment

| Check | Reason | Batch |
|---|---|---|
| Browser extension end to end | Not installed; host not registered | REC-05 |
| Desktop / system-wide autofill | Companion non-functional | REC-06 |
| Hardware scanner (WIA) | No scanner attached | REC-07 |
| Real-phone LAN capture | No phone on the LAN | REC-07 |
| Installer upgrade / uninstall | Needs elevation; destructive test not authorised | REC-09 |

---

## 3. Exact changed files

Branch `recovery/REC-02`, baseline `bc0dcf1`. **Nothing pushed; there is no remote.**

### 3.1 Already committed

| Commit | Subject | Files |
|---|---|---|
| `044db2e` | REC-02: establish canonical repository and relocate app tree to `src/app` | 209 renamed, 1 modified, 1 added |
| `b5c2b5d` | REC-02: version-control approved requirements, architecture and audit records | 162 added |

### 3.2 Source and test corrections

| File | Change | Findings |
|---|---|---|
| `src/app/backend/src/scaner/core/config.py` | `field(default_factory=...)` throughout; `reload()` mutates in place; `validate()` untouched | F-ARCH-001 |
| `src/app/backend/src/scaner/db/session.py` | Lazy engine + PEP 562 `__getattr__`; `make_engine()` body byte-identical | F-ARCH-002 |
| `src/app/backend/src/scaner/modules/ocr/engine.py` | Layout-aware Tesseract discovery | F-OCR-001 |
| `src/app/backend/src/scaner/modules/pdf/router.py` | `_bengali_font_candidates()`; `import os` | F-PDF-001 |
| `src/app/packaging/launcher.py` | Shared path resolver; detached start; honest stop; duplicate guard; corrected health URL; Win32 liveness probe; integrations labelling; native-host registration refused | F-PKG-003/007/008/009/010/011, F-ARCH-* |
| `src/app/packaging/windows/install.ps1` | `$PSScriptRoot` anchoring; `$LASTEXITCODE` checks; Python 3.12 discovery; writes `scaner.config.json`; `npm ci` + build; editable install; `pywin32`; migrations; **no** native-host registration; dead `-DeleteData` switch removed | F-PKG-001/002/003/012 |
| `src/app/backend/tests/test_ph1205b.py` | UTF-8 reads; installer test rewritten to assert the requirement | F-TEST-002, F-TEST-003 |
| `src/app/backend/tests/test_scanner.py` | Platform-aware WIA assertion | F-TEST-004 |
| `.gitignore` | Excludes the vendored 240 MB OCR runtime; keeps its README trackable | — |

*Diffstat: 8 files changed, 710 insertions, 106 deletions.*

### 3.3 New files

| File | Purpose |
|---|---|
| `src/app/backend/src/scaner/core/paths.py` | Single data-directory resolver (stdlib-only) |
| `src/app/backend/tests/conftest.py` | Platform-correct test data directory |
| `src/feasibility/tools/README.md` | OCR runtime provenance and recreation commands |
| `audit/SCANER-REC-02/verify_core_workflow.py` | Repeatable 8-step live-server workflow verification |
| `audit/SCANER-REC-02/01…07` | REC-02 deliverables |
| `audit/SCANER-REC-02/screenshots/01-ui-served-windows.png` | UI served on Windows |

### 3.4 Not committed, by design

`src/feasibility/tools/tesseract-win/` — 240 MB of third-party redistributable binaries.
Gitignored; `src/feasibility/tools/README.md` records provenance, verification results and
the exact commands that recreate it.

---

## 4. Owner action outstanding

One item, requiring elevation, deliberately left to the owner:

```powershell
winget uninstall UB-Mannheim.TesseractOCR
```

`C:\Program Files\Tesseract-OCR` was created when `winget` ignored the approved
`--scope user` and an explicit `--location`. SCANER does not use it and **nothing is
blocked by its presence**; removing it completes the owner's "revert to workspace-local"
decision.

---

## 5. Gate status

| REC-01 Gate | REC-01 | REC-02 |
|---|---|---|
| 1.3 — SQLCipher application integration | **BLOCKED** | **PASS** |
| Build and install reproducibly | FAIL | **PASS** |
| Application starts and serves its UI | FAIL | **PASS** |
| Test suite executes on target platform | FAIL | **PASS** (45/46) |
| Migrations apply | BLOCKED | **PASS** |
| Core workflow demonstrable | BLOCKED | **PASS** (8/8) |
| Production fail-closed preserved | PASS | **PASS** (re-verified) |
| Release readiness | **NO-GO** | **NO-GO** |

The release gate is unchanged. REC-02 made the product *runnable and verifiable*; it did
not make it *releasable*, and was not scoped to.

**Stopping for Main Architect acceptance before REC-03.**
