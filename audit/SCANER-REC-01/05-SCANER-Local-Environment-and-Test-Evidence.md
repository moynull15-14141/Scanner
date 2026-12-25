# 05 — SCANER Local Environment & Test Evidence

**Mission:** SCANER-REC-01 · **Date:** 2026-12-25 · **Host:** Owner's local Windows PC
**Rule applied:** only commands actually executed are recorded. Exit codes and durations are as observed.

---

## 1. Environment inventory

| Item | Observed | Required (handover) | Verdict |
|---|---|---|---|
| OS | Windows 10 Pro 10.0.19045.7943 (x64) | Windows | OK |
| Python (`py --version`) | 3.14.6 | **3.12** | **MISMATCH — blocker** |
| Python alternates (`py --list`) | 3.14.6, Astral CPython 3.14.3 | 3.12 | No 3.12 present |
| Node (`node --version`) | v22.23.4 (Git Bash shim) / v24.15.0 (PowerShell, fnm) | Only if rebuilding frontend | OK (two shims — inconsistent) |
| npm | 10.9.9 / 11.12.1 | — | OK |
| Git | 2.50.1.windows.1 | — | OK |
| Tesseract | **not found on PATH** | Tesseract + Bengali | **MISSING — blocker for OCR** |
| SQLCipher (`sqlcipher3==0.7.0`) | installs + runs (see §4) | Required in production | **OK — verified** |
| Backend venv `app/backend/.venv` | absent | required | Never created on this host |
| `frontend/node_modules` | absent | — | Never installed on this host |
| `frontend/dist` | **absent** | "bundled dist" per handover | **MISSING — see 03 F-PKG-001** |
| Chrome / Edge | not probed (no authorization to load unpacked extensions) | needed for C25 | Environment-blocked |
| Scanner device / WIA | not probed (no authorization to touch device settings) | needed for C05 | Environment-blocked |

Working directory `d:\office\scaner` is **not a Git repository**. History exists only as
`SCANER-Repository.bundle`. No OS registry, global software, browser profile, device
setting or project file was modified by this audit.

---

## 2. Repository recovery

| Command | Result |
|---|---|
| `git bundle list-heads SCANER-Repository.bundle` | `bc0dcf1…  refs/heads/master` and `HEAD` — matches handover |
| `git clone <bundle> <scratch>/repo` | exit 0 |
| `git bundle verify` (from clone) | "The bundle records a complete history… is okay" |
| `git log --oneline \| wc -l` | **35 commits**, `be90d5f` (PH-04.01) → `bc0dcf1` (handover) |
| `diff -rq <clone> src/app --exclude=.git` | every file reported differing |
| `diff -rq --strip-trailing-cr <clone> src/app` | **no differences** |
| `git log --all --name-only --diff-filter=A \| grep -iE "prd\|architect\|feasib"` | **no matches** |
| `git log --all --name-only \| sort -u \| grep -c .` | 210 files ever tracked |

**Conclusions**

1. Git history transferred correctly and completely; HEAD = `bc0dcf1`, branch `master`.
2. The working `src/app` tree is **byte-identical to HEAD** apart from line endings
   (clone checked out CRLF; transferred copy is LF). **No uncommitted owner changes
   exist, and none were made.**
3. The Git repository root corresponds to `src/app/` only. **`prd/`, `architecture/`,
   `feasibility/` and `SCANER-Developer-Handover.md` were never version-controlled**
   (0 matches across all commits). The approved PRD and PH-03 architecture are
   therefore unversioned loose files. See 03 F-REPO-002.
4. `src/app/.gitignore` ignores `dist/`, so the "bundled `frontend/dist`" named in the
   handover and relied on by `install.ps1` was never committed and is absent.

---

## 3. Backend dependency install — FAILED

```
py -m venv <scratch>/venv314                       exit 0   (Python 3.14.6)
<venv>/Scripts/python -m pip install -r app/backend/requirements.lock.txt
```

**`PIP_EXIT=1`, duration 567 s.** Terminal output:

```
error: the configured Python interpreter version (3.14) is newer than
       PyO3's maximum supported version (3.13)
  ...
ERROR: Failed building wheel for pydantic_core
Failed to build installable wheels for some pyproject.toml based projects
pillow, pydantic_core
```

`requirements.lock.txt` pins `pydantic_core==2.27.2`, `pillow==10.4.0`,
`numpy==1.26.4`, `opencv-python-headless==4.10.0.84` — none publish cp314 wheels, and
`pydantic_core` cannot be built from source because its PyO3 0.22.6 refuses Python 3.14.

**Consequence:** the backend cannot be installed on this host as documented. Every
backend test, API integration test, migration check, OCR run and end-to-end workflow
is therefore **ENVIRONMENT-BLOCKED**. The handover's "Last observed (Linux,
2026-12-25): 8 passed" could not be reproduced on Windows and is not counted as
evidence for this platform.

No attempt was made to install Python 3.12 or to alter the lock file: that would
change the environment and the project, which this mission forbids.

---

## 4. SQLCipher on Windows — RUNTIME VERIFIED (positive finding)

Installed in isolation to test the production gate independently of the broken lock:

```
pip install --no-cache-dir sqlcipher3==0.7.0
  Downloading sqlcipher3-0.7.0-cp314-cp314-win_amd64.whl (2.6 MB)
  Successfully installed sqlcipher3-0.7.0          SQLCIPHER_PIP_EXIT=0
```

Runtime check against an isolated audit database (`<scratch>/audit_enc.db`, never the
owner's data directory):

```
cipher_version: ('4.22.0 community',)
plaintext marker on disk: False | SQLite header: b'`\x8cx\xc2\xfd\xff7{\xc1C\nAF@\xd8F'
correct key read: [('SENSITIVE_MARKER',)]
wrong key correctly rejected: DatabaseError
no key correctly rejected: DatabaseError
```

**A prebuilt Windows wheel exists for Python 3.14 and SQLCipher genuinely encrypts:**
no plaintext on disk, wrong key and absent key both rejected. This closes the
long-standing "SQLCipher Windows compatibility" gate **at library level**.

**Limit of this evidence:** it verifies the library, *not* SCANER's
`db/session.py:make_engine()` integration, which cannot run while the backend is
uninstallable. `make_engine()` also never issues `PRAGMA cipher_version` to confirm
the database actually opened encrypted (03 F-SEC-005).

---

## 5. Frontend typecheck and build — PASSED

Performed on an isolated copy at `<scratch>/febuild` so the project tree and the
original directory were untouched (this also satisfies §P "startup from a clean
extracted package independently of the development directory", for the frontend).

| Command | Exit | Result |
|---|---|---|
| `npm ci` | **0** | clean install from committed `package-lock.json` |
| `npx tsc --noEmit` | **0** | no type errors |
| `npm run build` | **0** | vite 6.0.7, 46 modules, built in 2.18 s |

Emitted bundle:

```
dist/index.html                            0.36 kB
dist/assets/index-Dp_sWA0r.js            225.36 kB  (gzip 69.63 kB)
dist/assets/pdf-DaFpbsPX.js              321.13 kB  (gzip 94.71 kB)
dist/assets/pdf.worker.min-B7-rSTV-.mjs 1,339.63 kB
dist/assets/index-BV3czj_B.css             5.70 kB
```

**Conclusions:** the frontend source is sound and `dist/` is fully regenerable, so
F-PKG-001 is recoverable rather than fatal — but Node **is** mandatory for
installation on this host, contradicting both the handover ("Node only if rebuilding
frontend") and `install.ps1` ("no frontend build required").
`pdf.worker.min` ships unminified-large at 1.34 MB and is not code-split.

---

## 6. Companion tests — PASSED, but non-probative

```
python -m pytest -q companion/tests/test_adapter.py
  ..                                   [100%]
  2 passed in 0.07s                    PYTEST_EXIT=0
```

Both tests exercise only `SyntheticControl`, a local stand-in class. Neither touches
`windows_uia.focused_control()`, so the suite **cannot** detect the defect in §7.
This is the clearest instance in the project of passing tests that do not evidence
the capability they appear to cover.

---

## 7. Windows companion defect — REPRODUCED

Isolated repro (`<scratch>/repro_uia.py`, run with `python -I`, no project files
changed), feeding `fill_controls()` exactly the dict that
`companion/windows_uia.py:focused_control()` returns on Windows:

```
focused_control() returns: dict {'name': 'Full name', 'control_type': 50004, 'is_password': False}
-- getattr(control,'is_password',False) -> False   (guard in __main__.py)
fill_controls RAISED: AttributeError 'dict' object has no attribute 'label'
```

Two confirmed defects in one observation:

1. **`AttributeError` on every invocation** — `focused_control()` returns a `dict`;
   `adapter.fill_controls()` requires `.label`/`.value` attributes. Windows desktop
   autofill crashes 100 % of the time (03 F-DESK-001). Previously reported fixed.
2. **The password guard is inert** — `getattr(control, "is_password", False)` on a
   `dict` always returns `False`, so `__main__.py`'s protected-control check cannot
   fire even for a real password field (03 F-DESK-002). The dict key is also `name`,
   not `label`, so a dict→object fix alone still yields no label.

---

## 8. Checks attempted and blocked

| Check | Status | Reason |
|---|---|---|
| Backend pytest suites | **Blocked** | backend uninstallable (§3) |
| Backend lint (`ruff`) | **Blocked** | ruff pinned inside the failed lock install |
| Alembic migration verification | **Blocked** | alembic uninstallable |
| API integration tests | **Blocked** | backend uninstallable |
| OCR accuracy on synthetic fixtures | **Blocked** | Tesseract absent + backend uninstallable |
| Bangla searchable-PDF fidelity | **Blocked** | as above |
| Browser extension behavioural tests | **Blocked** | require backend; loading unpacked extensions into the owner's browser not authorized |
| Native-host protocol test | **Blocked** | requires backend + registered host |
| Launcher `start` / `health` / `diagnostics` | **Blocked** | requires backend venv |
| WIA scanner discovery | **Blocked** | pywin32 uninstallable; device settings out of scope |
| Real-phone LAN transfer | **Blocked** | server binds 127.0.0.1 only; no authorization to widen |
| Windows installer execution | **Not run** | would create venv + **write HKCU registry keys**; out of scope |
| Upgrade / uninstall preservation | **Blocked** | no installer run; no uninstall script exists |

No blocked check was worked around by modifying the environment.

---

## 9. Baseline integrity statement

- Project source: **unmodified**. `diff --strip-trailing-cr` against bundle HEAD is clean.
- Owner databases / data directories: **not touched**. All test artifacts live under
  the session scratchpad.
- Only new project-directory content is `audit/SCANER-REC-01/` (these deliverables).
- **Change caused by testing, and reverted:** running `pytest` on
  `companion/tests/test_adapter.py` created `app/.pytest_cache/`,
  `app/companion/__pycache__/` and `app/companion/tests/__pycache__/` at 20:10:09. All
  three are gitignored bytecode caches containing no source. They were removed after the
  run and the tree was re-checked: `diff -rq --strip-trailing-cr` against bundle HEAD
  `bc0dcf1` now returns no output. No other change was caused by any test.
- Artifacts created outside the project: `<scratch>/audit/{repo, venv314, febuild,
  repro_uia.py, sqlcipher_runtime.py, audit_enc.db, sqlcipher_test.log}`.
