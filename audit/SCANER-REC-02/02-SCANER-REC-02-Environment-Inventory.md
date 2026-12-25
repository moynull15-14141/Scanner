# SCANER-REC-02 — Updated Local Environment Inventory

Recorded on the owner's Windows PC on 2026-12-25, after REC-02 environment work.
Supersedes the inventory in REC-01 deliverable 05.

---

## 1. Host

| Item | Value |
|---|---|
| OS | Windows 10 Pro, 10.0.19045 |
| Shell (primary) | PowerShell 5.1 |
| Shell (secondary) | Git Bash (POSIX `sh`) |
| Session elevation | **Not elevated** (standard user) — verified `IsInRole(Administrator) = False` |
| Project root | `d:\office\scaner` |
| Git `core.autocrlf` | `true` |

Elevation matters: every REC-02 action was performed **without** administrator rights.
The only step that needs elevation is the outstanding Tesseract uninstall (§6), which is
deliberately left to the owner.

---

## 2. Language runtimes

| Runtime | Version | Location | Scope | Changed by REC-02 |
|---|---|---|---|---|
| **Python (project)** | **3.12.13** | `%APPDATA%\uv\python\cpython-3.12-windows-x86_64-none\` | user-scoped | **Added** (owner-approved) |
| Python (owner's) | 3.14.6 | `%LOCALAPPDATA%\Python\pythoncore-3.14-64\` | user | **Untouched** — still the default `python` on PATH |
| Node | v24.15.0 | via `fnm` | user | Untouched |
| npm | 11.12.1 | with Node | user | Untouched |

**The owner's Python 3.14 was preserved.** It was neither removed, upgraded, shadowed nor
reconfigured. The project never uses it; it uses its own virtual environment.

### Why 3.12

The pinned `requirements.lock.txt` cannot be installed on Python 3.14: `pydantic_core`
and `pillow` have no 3.14 wheels and cannot build, because PyO3 0.22.6 supports at most
Python 3.13. Measured: **exit 1 after 567 s** on 3.14 versus **exit 0 in 71 s** on 3.12
with zero source builds. No dependency was upgraded to achieve this.

---

## 3. Project virtual environment

| Item | Value |
|---|---|
| Path | `src\app\backend\.venv` |
| Interpreter | Python 3.12.13 |
| Installed distributions | 41 |
| Source of pins | `requirements.lock.txt` (37 packages, honoured exactly) |
| Windows-only additions | `pywin32==312`, `comtypes==1.5.1` |
| Project package | `scaner` installed editable (`pip install -e . --no-deps`) |

`pywin32` and `comtypes` are required by the Windows scanner (WIA) and UIA companion
paths. They are not in the lock file because it was produced on Linux.

The editable install is **not optional**. `requirements.lock.txt` contains only the
comment `# Editable Git install with no remote (scaner-backend==0.1.0)` in place of the
project itself, so installing from the lock alone leaves `scaner` unimportable and all
23 test suites failing at collection. Recorded as **F-PKG-012**.

---

## 4. OCR runtime

| Item | Value |
|---|---|
| Engine | Tesseract **5.4.0.20240606** (leptonica 1.84.1) |
| Location | `src\feasibility\tools\tesseract-win\` (workspace-local) |
| Languages | `ben`, `eng`, `osd` |
| Bengali traineddata | `tessdata\ben.traineddata`, 1,789,439 bytes |
| Size on disk | ~240 MB, 89 top-level entries |
| Version control | Binaries gitignored; provenance in `src/feasibility/tools/README.md` |

Discovery is handled by `scaner.modules.ocr.engine`, which is now layout-aware: explicit
`SCANER_TESSERACT_BIN` wins, then a bundled root (`tesseract-win/` or `tesseract-root/`)
detected as Windows (`<root>/tesseract.exe` + `<root>/tessdata`) or POSIX
(`<root>/usr/bin/tesseract` + `<root>/usr/share/tesseract-ocr/5/tessdata`), then PATH.

---

## 5. Fonts

Bengali rendering for searchable PDFs resolves through `_bengali_font_candidates()` in
`modules/pdf/router.py`, in order:

1. `SCANER_BENGALI_FONT` (explicit override)
2. workspace-local `feasibility/tools/fonts/*Bengali*.ttf`
3. `%WINDIR%\Fonts\` — `NotoSansBengali-Regular`, `Nirmala`, `NirmalaS`, `NirmalaB`, `vrinda`
4. `%LOCALAPPDATA%\Microsoft\Windows\Fonts`
5. the original Linux globs

Before REC-02 only step 5 existed, so Bengali text in generated PDFs rendered as U+25A0
tofu on Windows — silently, with no error (**F-PDF-001**).

---

## 6. Outstanding system state requiring owner action

`C:\Program Files\Tesseract-OCR` is **still present** (verified at the time of writing).

It was created by `winget`, which ignored both the approved `--scope user` and an
explicit `--location`, and installed system-wide. The owner elected to revert to a
workspace-local runtime. SCANER does not use the system installation and **nothing is
blocked by its presence**.

To complete the owner's decision, run once from an **elevated** prompt:

```powershell
winget uninstall UB-Mannheim.TesseractOCR
```

---

## 7. Other tooling present

| Tool | Version | Role in REC-02 |
|---|---|---|
| `uv` | 0.10.8 | Installed the user-scoped Python 3.12 |
| `winget` | 1.30.320 | Attempted Tesseract install (see §6) |
| `fnm` | 1.39.0 | Manages Node |
| Git | 2.50.1.windows.1 | Repository recovery |
| Chrome | present | Headless UI screenshot only |
| Edge | present | Not used |

---

## 8. Known environment constraints

| Constraint | Consequence | Handling |
|---|---|---|
| `fnm` environment not initialised in Git Bash | `npm ci` fails there with *"We can't find the necessary environment variables to replace the Node version"* | **Run all Node commands from PowerShell.** The owner's shell configuration was not modified. |
| Session is not elevated | Cannot uninstall system packages or write to `C:\Program Files` | Workspace-local runtime; §6 left to the owner |
| Windows console processes cannot be signalled cross-process | No graceful shutdown; `taskkill` without `/F` is refused | Launcher forces termination and **says so**; WAL journaling keeps the DB consistent. Registered **F-PKG-013** for REC-09 |
| `os.kill(pid, 0)` on Windows terminates the target | A naive liveness probe would kill the server | Launcher uses `OpenProcess` + `GetExitCodeProcess` |
| No WIA scanner attached | Hardware scanner path cannot be exercised | `test_scanner.py` covers the device-absent path only; remains blocked |
| No real phone on the LAN | Mobile capture cannot be exercised end to end | Mobile pairing/upload API is test-covered only |

---

## 9. Isolated workspaces used

All runtime verification used throwaway data directories under the session scratchpad.
**No existing user database was touched.**

| Directory | Purpose |
|---|---|
| `rec02-data` | first migration and startup checks |
| `rec02-run` | launcher lifecycle checks |
| `rec02-enc` | SQLCipher encryption verification |
| `rec02-wf` | core synthetic workflow |
| `rec02-mig` | migration head re-verification |

These are session-scoped and are expected to be cleared by routine cleanup. Nothing the
owner needs is stored in them.
