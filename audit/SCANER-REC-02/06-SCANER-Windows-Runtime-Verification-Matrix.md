# SCANER-REC-02 — Actual Windows Runtime Verification Matrix

Every row was executed on the owner's Windows PC (Windows 10 Pro 10.0.19045, standard
user) during REC-02. Exit codes and durations are **observed**, not estimated. Nothing in
this document is inferred from source reading.

Isolated synthetic workspaces only. No real customer or identity document, no real
portal, no existing user database.

---

## 1. Environment establishment

| # | Command | Exit | Duration | Observed result |
|---|---|---|---|---|
| 1.1 | `git bundle list-heads SCANER-Repository.bundle` | 0 | <1 s | `bc0dcf1` = `refs/heads/master` and `HEAD` — matches handover |
| 1.2 | `git bundle verify` (from clone) | 0 | 1 s | "records a complete history… is okay" |
| 1.3 | `git log --oneline \| wc -l` | 0 | <1 s | 35 commits, `be90d5f` → `bc0dcf1` |
| 1.4 | `diff -rq --strip-trailing-cr <clone> src/app` | 0 | 4 s | **no differences** — no drift, no owner changes |
| 1.5 | `git write-tree` → `:src/app` vs `bc0dcf1^{tree}` | 0 | <1 s | both `24c3532783d6dfa10eb68c10eeea6526a4629b3b` — **relocation lossless** |
| 1.6 | `uv python install 3.12` | 0 | 24.6 s | Python 3.12.13, user-scoped |
| 1.7 | `winget install --scope user UB-Mannheim.TesseractOCR` | **16** | 6 s | "No applicable installer found" — no user-scope variant |
| 1.8 | `winget install --location <user path>` | 0 | 48 s | **Location ignored**; installed to `C:\Program Files\Tesseract-OCR`; `eng`+`osd` only; `tessdata` not writable. Deviation reported to owner |
| 1.9 | `python3.12 -m venv .venv` | 0 | 3 s | Python 3.12.13 |
| 1.10 | `pip install -r requirements.lock.txt` (3.12) | 0 | **71 s** | 37 packages, **zero source builds** |
| 1.11 | `pip install -r requirements.lock.txt` (3.14, REC-01) | **1** | 567 s | `pydantic_core`, `pillow` unbuildable — baseline for F-PKG-002 |
| 1.12 | `pip install pywin32 comtypes` | 0 | 9 s | `pywin32==312`, `comtypes==1.5.1`; import OK |
| 1.13 | `pip install -e . --no-deps` | 0 | 3 s | `scaner` importable — **F-PKG-012** |

---

## 2. OCR runtime

| # | Command | Exit | Duration | Observed result |
|---|---|---|---|---|
| 2.1 | `tesseract.exe --version` (workspace-local) | 0 | <1 s | `5.4.0.20240606`, leptonica 1.84.1 |
| 2.2 | `tesseract.exe --list-langs` | 0 | <1 s | `ben`, `eng`, `osd` |
| 2.3 | `tesseract 08_nid_bangla_clean.png -l ben` | 0 | **0.773 s** | Reads `নাম: আরিফ চৌধুরী`, `জন্ম তারিখ: ১৫ জানুয়ারি ১৯৯০`, `এনআইডি নম্বর: ০১২৩৪৫৬৭৮৯` |
| 2.4 | same fixture `-l ben+eng` | 0 | 0.9 s | Reads **both** the English header and the Bengali fields — validates the product default |

---

## 3. Test suites

| # | Command | Exit | Duration | Observed result |
|---|---|---|---|---|
| 3.1 | `pytest -q` — **first Windows run** | 1 | 70.6 s | **42 passed, 4 failed** |
| 3.2 | `pytest -q` — **after REC-02 corrections** | 1 | **70.4 s** | **45 passed, 1 failed** |
| 3.3 | `pytest tests/test_ph1205b.py` | 0 | 0.06 s | 5 passed (installer test rewritten) |
| 3.4 | `pytest --collect-only` | 0 | 3 s | 46 tests across 24 suites |

### 3.1 The four original failures

| Failure | Cause | Finding | Status |
|---|---|---|---|
| `test_pdf_completion::test_completion` | Bengali rendered as U+25A0 tofu; `pdf/router.py:294` globbed only `/usr/share/fonts/**` | **F-PDF-001** | Fixed |
| `test_ph1205b::test_inline_panel…` | `read_text()` used locale encoding (cp1252) on Bengali aliases | **F-TEST-002** | Fixed |
| `test_scanner::test_synthetic_scanner` | `assert 404 == 501` — test encoded Linux-only behaviour | **F-TEST-004** | Fixed |
| `test_ph1203::test_carryover` | `verify["verified"]` is `False` — backup path-separator mismatch | **F-DATA-007** | **OPEN — REC-03** |

A fifth defect was found before the suite could run at all: 23 test files hardcoded
`/tmp/scaner-test-data`, which on Windows resolves to the drive root (**F-TEST-001**).
`tests/conftest.py` was added to resolve it.

### 3.2 The remaining failure

```
FAILED tests/test_ph1203.py::test_carryover - assert False is True
1 failed, 45 passed, 2 warnings in 70.39s
```

`storage_key` is `str(path.relative_to(...))` → backslashes on Windows. `backup_archive`
normalises zip arcnames to `/` while the manifest keeps `\`, so **every** entry
mismatches and `backup_verify` returns `false`. Registered **F-DATA-007 (P0)**, REC-03.
Deliberately not fixed in REC-02 (out of scope; needs a data migration).

---

## 4. Frontend

| # | Command | Exit | Duration | Observed result |
|---|---|---|---|---|
| 4.1 | `npm ci` | 0 | 35 s | dependencies installed in place |
| 4.2 | `npx tsc --noEmit` | **0** | 8.0 s | no type errors |
| 4.3 | `npm run build` | **0** | 8.9 s | vite 6, built in 2.58 s; `dist/` 8 files / 1860 KB |
| 4.4 | `GET /` against the running server | **200** | <1 s | serves `assets/index-Dp_sWA0r.js` |
| 4.5 | Headless screenshot of `/` | 0 | 6 s | `screenshots/01-ui-served-windows.png` — login screen with tagline and বাংলা toggle |

---

## 5. Migrations

| # | Command | Exit | Duration | Observed result |
|---|---|---|---|---|
| 5.1 | `alembic heads` | 0 | 2 s | `25ea77d00143 (head)` — **single head** |
| 5.2 | `alembic upgrade head` (plaintext dev) | 0 | **2 s** | 32 tables created in the resolved data directory |
| 5.3 | `alembic current` | 0 | 2 s | `25ea77d00143 (head)` |
| 5.4 | `ls migrations/versions/*.py \| wc -l` | 0 | <1 s | 16 migration files |
| 5.5 | `alembic upgrade head` with `SCANER_DB_KEY` | **0** | 3 s | migrations apply against an encrypted database |

---

## 6. Database encryption (closes REC-01 Gate 1.3)

REC-01 verified the SQLCipher **library** but recorded **application integration** as
BLOCKED. All five checks now pass against a live application database.

| # | Check | Observed result |
|---|---|---|
| 6.1 | File header | `b30aed8385f4207424dca5557785f17b` — **not** `SQLite format 3` |
| 6.2 | Open with plain `sqlite3` | `DatabaseError` — refused |
| 6.3 | Open with correct key | `cipher_version` **4.22.0**; alembic `25ea77d00143`; **32 tables** |
| 6.4 | Open with wrong key | `DatabaseError` — refused |
| 6.5 | Production without `SCANER_DB_KEY` | **Refused**: "SCANER_DB_KEY is required in production; plaintext fallback is not available." |

No key material is reproduced in this report.

---

## 7. Launcher lifecycle

| # | Command | Exit | Duration | Observed result |
|---|---|---|---|---|
| 7.1 | `launcher.py diagnostics` | 0 | 2 s | `frontend_built: true`, `data_dir_source: "environment"`, integrations honestly labelled |
| 7.2 | `launcher.py health` (**before** URL fix) | 0 | 1 s | `{"healthy": false, "error": "HTTPError"}` |
| 7.3 | Direct probe of both routes | — | <1 s | `/api/v1/health` → **200**; `/api/v1/system/health` → **404** ⇒ **F-PKG-010** |
| 7.4 | `launcher.py restart` (**before** detach fix) | — | **>300 s timeout** | Hung — child inherited stdout ⇒ **F-PKG-011** |
| 7.5 | `launcher.py start` (after fixes) | **0** | **5.5 s** | Detached; returns promptly; confirms healthy |
| 7.6 | `launcher.py start` again | **3** | 1 s | `already running pid=…; Not starting a second instance` ⇒ F-PKG-009 verified |
| 7.7 | `launcher.py health` (after fix) | 0 | 1 s | **`{"healthy": true}`** |
| 7.8 | `taskkill /PID <pid>` **without** `/F` | 1 | 1 s | *"This process can only be terminated forcefully (with /F option)"*; server still alive, health 200 ⇒ **F-PKG-013** |
| 7.9 | `launcher.py stop` | 0 | 10 s | `stopped pid=8684 by forced termination after 10s` — reported honestly |
| 7.10 | health after stop | — | <1 s | connection refused (`000`) |
| 7.11 | `launcher.py restart` | **0** | **5.7 s** | Healthy afterwards, `needs_setup: false` ⇒ **restart persistence verified** |
| 7.12 | `launcher.py stop` when not running | 0 | <1 s | `SCANER not running (no pid file); nothing to stop` — previously always claimed success |
| 7.13 | `launcher.py register-native-host` | **1** | <1 s | **Refuses**: `{"registered": false, "status": "not_operational", "findings": ["F-PKG-004","F-BRW-001"], "batch": "REC-05"}` |

---

## 8. Core synthetic workflow

`audit/SCANER-REC-02/verify_core_workflow.py`, run against the **live HTTP server** (not
`TestClient`), so real routing, sessions, CSRF and background jobs are exercised.

**8 of 8 steps passed.**

| Step | Capability | Duration | Observed result |
|---|---|---|---|
| 0. authenticate | C35 | 0.3 s | `role=admin` |
| 1. import (immutable original) | C01 | 0.2 s | `document=81047046`, sha256 recorded |
| 2. scan correction (detect → job → save) | C02 | 0.9 s | `corrected=81047046`, 4 corners returned |
| 3. OCR (`ben+eng`, local Tesseract) | C07 | 3.2 s | `ocr_result=b7665cf7`, **36 words** |
| 4. field review (resolve → human verify) | C20, C21 | 0.5 s | `identity=48c3b327`, **7 verified fields** |
| 5. profile + readiness | C19 | 0.1 s | `profile=140bd805`, **eligible 5/7** |
| 6. PDF operation (`image_to_pdf`) | C13, C16 | 0.6 s | `pdf_document=459eb4a9` |
| 7. form filling (verified-only) | C26, C27 | 0.9 s | 4 fields, **4 proposed, 1 blocked**, stale binding **409**, output **29,266 bytes** |

### 8.1 Negative assertions — what the product correctly refused

These matter more than the passes, because they prove the safety model is live and not
merely coded:

| Assertion | Result | Traces to |
|---|---|---|
| An **unverified** field (`notes`) must not be proposed for autofill | **Not proposed** — 4 of 5 | **DEC-09** |
| A **stale binding** must be rejected, not silently filled | **409** | DEC-09 / readiness engine |
| Readiness must not mark everything eligible | **5 of 7** eligible | `_readiness` engine |
| Production must refuse to start without a key | **Refused** | fail-closed policy |

---

## 9. Verification coverage

| Tier | Capabilities | Weighted (overall) | Weighted (in-scope) |
|---|---|---|---|
| **R** — runtime verified on Windows | 13 | **37.1%** | **46.4%** |
| **T** — Windows test verified | 15 | — | — |
| **R + T** combined | 28 | **74.3%** | **82.1%** |
| S — source-only | 5 | — | — |
| N — not applicable (deferred, unimplemented) | 5 | — | — |
| B — blocked / not operational (C25) | 1 | — | — |
| F — **test fails** on Windows (C34) | 1 | — | — |

REC-01 baseline was **2.5%**. Per-capability evidence:
`04-SCANER-Master-Capability-Matrix-v2.csv`.

---

## 10. Checks still blocked

Recorded as blocked rather than worked around by changing the owner's environment.

| Check | Reason | Batch |
|---|---|---|
| Browser extension end to end | Extension not installed; native host not registered | REC-05 |
| Native messaging host | Registration deliberately refused as not operational | REC-05 |
| Desktop / system-wide autofill (UIA companion) | `repro_uia.py` fails: `AttributeError: 'dict' object has no attribute 'label'`; `is_password` → `False` | REC-06 |
| Hardware scanner (WIA) | No scanner attached | REC-07 |
| Real-phone LAN mobile capture | No phone on the LAN | REC-07 |
| Installer upgrade / uninstall paths | Requires elevation; owner approval not sought for a destructive test | REC-09 |
| Backup verification | **Fails** on Windows (F-DATA-007) | REC-03 |

---

## 11. Environment changes made and reverted

Recorded rather than omitted. During the first `pytest` run, `.pytest_cache/` and two
`__pycache__/` directories were created inside the project. Timestamps confirmed they
came from that run. All three are gitignored bytecode caches; they were removed and the
tree re-verified against `bc0dcf1`.

No other change was made to the owner's machine beyond the owner-approved user-scoped
Python 3.12 and the `winget` deviation documented in §1.8 and the environment inventory.
