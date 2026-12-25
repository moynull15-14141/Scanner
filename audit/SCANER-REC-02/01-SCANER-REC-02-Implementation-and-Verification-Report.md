# SCANER-REC-02 — Windows Environment Setup & Core Application Recovery
## Implementation and Verification Report

| | |
|---|---|
| **Mission ID** | SCANER-REC-02 |
| **Starting baseline** | `bc0dcf1` (SCANER handover development instructions) |
| **Recovery branch** | `recovery/REC-02` |
| **Target host** | Windows 10 Pro 10.0.19045, standard (non-elevated) user |
| **Report date** | 2026-12-25 |
| **Scope** | Make the existing project reproducibly buildable, runnable and testable on the owner's local Windows PC. No feature completion, no security redesign, no UI redesign. |
| **Status** | **Sections 1–6 complete. Stopping for Main Architect acceptance before REC-03.** |

---

## 0. Executive summary

SCANER now builds, installs, migrates, starts, serves its UI, passes its test suite and
completes an end-to-end document workflow on the owner's Windows PC. None of that was
true at the REC-01 baseline.

**The headline numbers moved in exactly one direction, and the Architect should read
this carefully:**

| Metric | REC-01 | REC-02 | Change |
|---|---|---|---|
| Core MVP completion (weighted, 28 in-scope) | 78.6% | **78.6%** | **unchanged** |
| Overall completion (weighted, 40) | 68.0% | **68.0%** | **unchanged** |
| Windows runtime verification coverage (weighted) | 2.5% | **37.1%** | **+34.6 pts** |
| Windows runtime *or* test verification (weighted) | 2.5% | **74.3%** | **+71.8 pts** |
| Backend test suite on Windows | could not run | **45 of 46 pass** | — |
| Findings resolved | — | **20 of 75** (5 P0, 9 P1, 6 P2) | — |

**Completion did not move, and it was not supposed to.** REC-02 was a recovery batch.
No business logic was changed, no feature was completed, no interface was altered. What
changed is that the project's claimed capabilities can now be *observed* rather than
inferred from source. That is the whole value of this batch, and it is also why the
verdict below is still conditional.

**Verdict: the REC-01 NO-GO stands.** REC-02 removes the environment and packaging
blockers that made the product unrunnable; it does not address the 19 open P0 findings
that make it unreleasable. 55 findings remain open, assigned to REC-03 through REC-10.

One REC-01 statement is **corrected** by runtime evidence — see §6.2. One previously
unreported defect class — tests that assert the defective behaviour — is recorded in
§6.3 because it changes how much weight a green suite should carry.

---

## 1. Repository recovery

### 1.1 What was done

A canonical Git repository was established at `d:/office/scaner` from the handover
bundle. The full 35-commit history was imported, with `HEAD` at the recorded baseline
`bc0dcf1`.

The application tree was relocated to `src/app`. **The relocation is proven lossless by
tree hash, not by inspection:**

```
git write-tree  ->  ':src/app'  = 24c3532783d6dfa10eb68c10eeea6526a4629b3b
git rev-parse   ->  bc0dcf1^{tree} = 24c3532783d6dfa10eb68c10eeea6526a4629b3b
```

Identical. Every byte of the handover tree is present at the new path.

Before relocation, the working tree was compared against a fresh clone of the bundle:

```
diff -rq --strip-trailing-cr <clone> src/app   ->  no differences
```

No drift, and no owner modifications were overwritten. (A first comparison appeared to
show every file differing; that was the clone being checked out CRLF under
`core.autocrlf=true`, not real divergence.)

### 1.2 Commits

| Commit | Subject | Files | Resolves |
|---|---|---|---|
| `044db2e` | REC-02: establish canonical repository and relocate app tree to `src/app` | 209 R + 1 M + 1 A | F-REPO-001 |
| `b5c2b5d` | REC-02: version-control approved requirements, architecture and audit records | 162 A | F-REPO-002 |

Governance documents (PRD, architecture, feasibility, roadmap, REC-01 audit records)
had **never been tracked** in 35 commits — confirmed by
`git log --all --diff-filter=A --name-only`, which showed 210 files ever tracked and no
match for `prd|architect|feasib`. They are now version-controlled.

A secret scan was run over every newly tracked document before commit. It found no
credentials and no personal data: the only matches were a function signature and a
clearly labelled synthetic test password in `feasibility/experiments/pdf_spike.py`.

Nothing was pushed. There is no remote.

### 1.3 Preservation

- The original handover bundle is preserved on disk and excluded from history via `.gitignore`.
- No file was deleted.
- The vendored Tesseract runtime (240 MB of third-party binaries) is excluded from
  history; `src/feasibility/tools/README.md` records its exact provenance and the
  commands that recreate it.

---

## 2. Windows development environment

### 2.1 Owner approvals obtained

REC-02 forbids system-wide installation without explicit approval. Two decisions were
put to the owner before anything was installed:

| Decision | Owner's choice |
|---|---|
| Python 3.12 | **uv user-scoped install** |
| Tesseract OCR | **User-scoped winget install** |

### 2.2 Python

Python 3.12.13 was installed **user-scoped** via `uv` into
`%APPDATA%\uv\python\cpython-3.12-windows-x86_64-none\` (exit 0, 24.6 s).

**The owner's existing Python 3.14.6 was not modified, not removed and not shadowed.**
It remains the default `python` on PATH. The project uses an isolated virtual
environment at `src/app/backend/.venv`.

This resolves **F-PKG-002**. On Python 3.14 the pinned lock file failed after 567 s
because `pydantic_core` and `pillow` could not build (PyO3 0.22.6 supports at most
3.13). On 3.12:

```
pip install -r requirements.lock.txt   ->  exit 0, 71 s, 37 packages, zero source builds
```

No dependency was upgraded. The lock file is honoured exactly as pinned.

### 2.3 Tesseract — a deviation, reported and corrected

**This did not go as approved, and the deviation is recorded rather than hidden.**

The owner approved a *user-scoped* install. `winget` would not perform one:

- `winget install --scope user` → **exit 16**, "No applicable installer found" (the NSIS
  installer has no user-scope variant).
- `winget install --location <user path>` → reported success but **silently ignored the
  location** and installed system-wide to `C:\Program Files\Tesseract-OCR`, with only
  `eng` and `osd`, and a `tessdata` directory the owner cannot write to.

That is a system-wide installation the owner did not approve. It was reported plainly
and the owner was asked how to proceed. The owner chose **"Revert to workspace-local"**.

The result is a project-owned runtime at `src/feasibility/tools/tesseract-win/`:
Tesseract **5.4.0.20240606**, with `eng`, `osd` and `ben` traineddata. It is writable,
version-pinned, gitignored, and independent of any system installation.

> **Outstanding owner action.** `C:\Program Files\Tesseract-OCR` is **still present**
> (verified at the time of writing). Nothing is blocked by it — SCANER does not use it —
> but to complete the owner's decision, run once from an **elevated** prompt:
> `winget uninstall UB-Mannheim.TesseractOCR`
> This is the only action in REC-02 that requires elevation, and it is deliberately left
> to the owner.

Bengali OCR is proven, not assumed:

| Check | Result |
|---|---|
| `tesseract --version` | 5.4.0.20240606 |
| `tesseract --list-langs` | `ben`, `eng`, `osd` |
| `08_nid_bangla_clean.png -l ben` | **PASS**, 0.773 s — reads `নাম: আরিফ চৌধুরী`, `জন্ম তারিখ: ১৫ জানুয়ারি ১৯৯০`, `এনআইডি নম্বর: ০১২৩৪৫৬৭৮৯` |
| same fixture `-l ben+eng` | **PASS** — reads both scripts (the product default) |

This resolves **F-ENV-001**.

### 2.4 Node

Node v24.15.0 / npm 11.12.1, managed by `fnm` 1.39.0. No change was made to the Node
installation.

One operational note: `fnm`'s environment is not initialised in Git Bash on this
machine ("We can't find the necessary environment variables to replace the Node
version"), so **all Node work must be run from PowerShell**. This is recorded in the
setup instructions rather than worked around by changing the owner's shell configuration.

---

## 3. Core application startup

### 3.1 Single data directory (F-PKG-003)

A new module `src/app/backend/src/scaner/core/paths.py` is now the **single** data
directory resolver shared by the application, Alembic and the launcher. It is
stdlib-only so the launcher can import it without the application's dependencies.

Resolution order: `SCANER_DATA_DIR` → `scaner.config.json` at the app root → platform
default (`%LOCALAPPDATA%\SCANER\data` on Windows). `install.ps1` writes
`scaner.config.json`; `launcher.py diagnostics` reports which source won.

### 3.2 Frontend (F-PKG-001)

`npm ci` and `npm run build` both exit 0 in place (44 s). `dist/` contains 8 files,
1860 KB. The launcher now **refuses to start** without `frontend/dist/index.html`
unless `--allow-no-frontend` is passed explicitly.

Verified end to end: `GET /` → **200**, serving `assets/index-Dp_sWA0r.js`.
Screenshot: `screenshots/01-ui-served-windows.png` — the SCANER login screen renders
with the product tagline and the বাংলা language toggle.

### 3.3 Migrations

16 migration files, a **single** head. `alembic upgrade head` → exit 0 in 2 s, reaching
`25ea77d00143` and creating 32 tables in the resolved data directory.

### 3.4 SQLCipher application integration — closes REC-01 Gate 1.3

REC-01 verified the SQLCipher *library* on Windows but recorded the *application*
integration as **BLOCKED**. It is now verified:

| Check | Result |
|---|---|
| DB file header | `b30aed8385f4207424dca5557785f17b` — **not** `SQLite format 3` |
| Open with plain `sqlite3` | `DatabaseError` (refused) |
| Open with correct key | `cipher_version` 4.22.0, alembic `25ea77d00143`, 32 tables |
| Open with wrong key | `DatabaseError` (refused) |
| `alembic upgrade head` with key | exit 0 |

### 3.5 Production fail-closed preserved

Explicitly re-verified, because REC-02 must not weaken it. Starting in production
without a key is refused:

```
SCANER_DB_KEY is required in production; plaintext fallback is not available.
```

Plaintext operation remains available **only** under the explicit synthetic-test flag.

### 3.6 Isolation

Every runtime check in this batch ran against an **isolated synthetic workspace** under
the session scratchpad (`rec02-data`, `rec02-run`, `rec02-enc`, `rec02-wf`, `rec02-mig`).
No existing user database was touched. No real customer or identity document was used.
No real portal was contacted.

---

## 4. Launcher and architecture corrections

### 4.1 Architecture (F-ARCH-001, F-ARCH-002)

Both were import-time capture defects.

- **F-ARCH-001** — `Settings` dataclass field defaults were evaluated at class-definition
  time, freezing whatever the environment held at import. Every field now uses
  `field(default_factory=...)`. A `reload()` method mutates in place
  (`self.__dict__.update(...)`) so the 11 modules that do
  `from scaner.core.config import settings` observe the update. The fail-closed
  `validate()` logic was **not** altered.
- **F-ARCH-002** — `engine = make_engine()` ran at import. Creation is now lazy via
  `get_engine()` / `get_session_factory()` / `reset_engine()`, with a PEP 562 module
  `__getattr__` so existing `from scaner.db.session import engine, SessionLocal`
  imports still work (23 tests, `migrations/env.py`, `jobs/router.py`, `jobs/worker.py`
  all depend on them). The body of `make_engine()` — SQLCipher PRAGMA key, WAL,
  foreign keys — is **byte-identical** to the original.

### 4.2 Launcher lifecycle (F-PKG-007, F-PKG-008, F-PKG-009)

| Finding | Correction | Observed result |
|---|---|---|
| F-PKG-007 | pid file moved to `data_dir()/launcher.pid` | in the configured directory |
| F-PKG-008 | stop reports the **observed** outcome | `stopped pid=8684 by forced termination after 10s`; when not running, `SCANER not running (no pid file); nothing to stop` |
| F-PKG-009 | duplicate start refused | **exit 3** — `already running pid=...; Not starting a second instance` |

`_process_alive()` uses Win32 `OpenProcess` + `GetExitCodeProcess` (STILL_ACTIVE = 259).
This matters: `os.kill(pid, 0)` on Windows calls `TerminateProcess` and would **kill the
process it is probing**.

Restart persistence is verified: `restart` → exit 0 in 5.7 s, healthy afterwards,
`needs_setup: false`.

### 4.3 Unfinished integrations are now labelled, not presented as operational

REC-02 requires that unfinished integrations be disabled and labelled rather than
presented as working. Two changes:

- `launcher.py register_native_host()` previously appeared to register the native
  messaging host. It now **refuses** and returns
  `{"registered": false, "status": "not_operational", "findings": ["F-PKG-004","F-BRW-001"], "batch": "REC-05"}`,
  exiting 1.
- `launcher.py diagnostics` now emits an `integrations` map labelling the browser
  extension, native host, desktop companion, scanner, mobile and backup/restore as
  `not_operational` or `defective`, each with its finding IDs and owning batch.
- `install.ps1` **does not** register the native host: no `reg add`, no
  `NativeMessagingHosts`. It prints an explicit *"Not configured by this script
  (deliberately)"* section, and a test now asserts those strings are absent.

---

## 5. Actual Windows verification

All commands, exit codes and durations are in
`06-SCANER-Windows-Runtime-Verification-Matrix.md`. Summary:

| Gate | Result |
|---|---|
| Backend test suite | **45 passed, 1 failed**, 70.4 s |
| Frontend typecheck (`tsc --noEmit`) | **exit 0**, 8.0 s |
| Frontend build (`npm run build`) | **exit 0**, 8.9 s |
| Alembic — single head, upgrade | **exit 0**, 2 s, head `25ea77d00143` |
| Launcher start / stop / restart / health / diagnostics | **all exercised and correct** |
| SQLCipher application integration | **PASS** |
| Production fail-closed | **PASS (refused)** |
| **Core synthetic workflow (8 steps)** | **8 of 8 passed** |

### 5.1 Core synthetic workflow

Run by `verify_core_workflow.py` against the **live HTTP server** — not `TestClient` —
so it exercises real routing, real sessions, real CSRF and real background jobs.

```
PASS  0. authenticate                              (0.3s)  role=admin
PASS  1. import (immutable original)               (0.2s)  document=81047046 sha256=...
PASS  2. scan correction (detect -> job -> save)   (0.9s)  corrected=81047046 corners=4
PASS  3. OCR (ben+eng, local Tesseract)            (3.2s)  ocr_result=b7665cf7 words=36
PASS  4. field review (resolve -> human verify)    (0.5s)  identity=48c3b327 verified_fields=7
PASS  5. profile from verified identity + readiness(0.1s)  profile=140bd805 eligible=5/7
PASS  6. PDF operation (image_to_pdf)              (0.6s)  pdf_document=459eb4a9
PASS  7. form filling (verified-only)              (0.9s)  fields=4 proposed=4 blocked=1
                                                           stale_rejected=409 output=29,266 bytes
8/8 steps passed
```

Two results are worth the Architect's attention because they are **negative** assertions —
the workflow proves the product refuses what it should refuse:

- **DEC-09 (verified-only autofill) is enforced at runtime.** The unverified field
  `notes` was **not** proposed. 4 of 5 fields proposed, 1 blocked.
- **Stale bindings are rejected.** A deliberately stale binding returned **409**, not a
  silently stale fill.

The script is committed and repeatable.

---

## 6. Findings

### 6.1 Resolved in REC-02 — 20 findings

All 12 findings assigned to REC-02 by the REC-01 roadmap are resolved, plus 8 newly
discovered ones.

| Finding | Severity | Summary |
|---|---|---|
| F-REPO-001 | P1 | Canonical repository established; relocation proven by tree hash |
| F-REPO-002 | P1 | Requirements/architecture/audit records version-controlled |
| F-PKG-001 | P0 | Frontend built and served; `GET /` → 200 |
| F-PKG-002 | P0 | Python 3.12; lock installs in 71 s, zero source builds |
| F-PKG-003 | P0 | Single data-directory resolver (`core/paths.py`) |
| F-ENV-001 | P0 | Workspace-local Tesseract 5.4.0 with Bengali |
| F-OCR-001 | P1 | Layout-aware engine discovery |
| F-ARCH-001 | P1 | Settings no longer capture environment at import |
| F-ARCH-002 | P2 | Database engine no longer created at import |
| F-PKG-007 | P2 | pid file inside the data directory |
| F-PKG-008 | P2 | Shutdown reports the observed outcome |
| F-PKG-009 | P2 | Duplicate start refused (exit 3) |
| **F-PKG-010** | **P1** | *(new)* Launcher health queried `/api/v1/system/health` → 404 |
| **F-PKG-011** | **P1** | *(new)* Server child inherited stdout; start/restart never returned |
| **F-PKG-012** | **P0** | *(new)* Lock file cannot express the editable project install |
| **F-PDF-001** | **P1** | *(new)* Linux-only Bengali font glob → tofu in searchable PDFs |
| **F-TEST-001** | **P1** | *(new)* 23 test files hardcode `/tmp/scaner-test-data` |
| **F-TEST-002** | **P2** | *(new)* Locale encoding used on Bengali-bearing files |
| **F-TEST-003** | **P1** | *(new)* A test asserted the defective behaviour of F-PKG-001 |
| **F-TEST-004** | **P2** | *(new)* A test asserted Linux-only behaviour |

### 6.2 Correction to REC-01

> **REC-01 stated** that backup verification "will essentially always return
> `verified=true`".
>
> **On Windows it always returns `false`.** The statement was wrong.

`storage_key` is built as `str(path.relative_to(...))`, which yields **backslashes** on
Windows. `backup_archive` writes zip arcnames normalised to forward slashes while the
manifest retains backslashes, so every entry mismatches.

This is observed, not theorised: `tests/test_ph1203.py::test_carryover` **fails** on
Windows with `assert False is True`. It is the only remaining test failure in the suite.

Registered as **F-DATA-007 (P0)**, assigned to **REC-03**. It is not fixed here because
REC-02 forbids expanding scope into unrelated features, and it is a data-model change
requiring a migration. Beyond backup verification, it makes a vault **non-portable**
between Windows and POSIX hosts, which the Architect may consider more serious than the
failing test.

### 6.3 A defect class REC-01 did not report

**The test suite contained a test that enforced a defect.**

`test_installer_uses_bundled_frontend` asserted `"npm" not in script` — that is, it
*required* the installer not to build the frontend. F-PKG-001 was therefore protected by
CI: any correct fix would have failed the suite.

This is a direct, concrete instance of the REC-01 instruction not to treat passing tests
as proof of capability. It is recorded as **F-TEST-003** so the pattern is searched for
in later batches rather than rediscovered. Together with F-TEST-001/002/004, it means a
green suite at the baseline was evidence of very little.

REC-01 also **under-reported the Linux-path-assumption class** as affecting only the
lock file and the OCR root. F-PDF-001 is a third instance, and it caused *silent*
corruption — Bengali PDFs were produced with unreadable glyphs and no error.

### 6.4 Deliberately not fixed

Out of REC-02 scope and left untouched, with their batch assignments preserved:
F-BRW-* (REC-05), F-DESK-* (REC-06), F-SCAN-* / F-MOB-* (REC-07), F-DATA-* / F-SEC-*
(REC-03), F-UX-* (REC-08), F-PKG-004/005/006 (REC-05 / REC-09), F-PKG-013 (REC-09).

**55 findings remain open: 19 P0, 27 P1, 9 P2.**

---

## 7. Metrics

### 7.1 Completion — unchanged, by design

| Scope | Earned | Weight | % |
|---|---|---|---|
| Overall (40 capabilities) | 119.0 | 175.0 | **68.0%** |
| Core MVP (28 in scope) | 110.0 | 140.0 | **78.6%** |

Identical to REC-01. No capability changed implementation state, because REC-02
performed no feature work. Weighting is unchanged (P0=5, P1=3, P2=2, P3=1;
Complete=1.00, Partial=0.50, Missing/Defective=0.00).

Implementation states remain: **18 Complete, 14 Partial, 5 Missing, 3 Defective**.

### 7.2 Verification — the metric that moved

| Tier | Capabilities | Weighted, overall | Weighted, in-scope |
|---|---|---|---|
| **R** — runtime verified on Windows this batch | 13 | **37.1%** | **46.4%** |
| **R + T** — runtime or Windows test verified | 28 | **74.3%** | **82.1%** |
| S — source-only (unchanged) | 5 | | |
| N — not applicable (deferred, not implemented) | 5 | | |
| B — blocked / not operational (C25) | 1 | | |
| F — **test fails** on Windows (C34) | 1 | | |

Against REC-01's 2.5%, runtime verification coverage is now **37.1%**. Per-capability
evidence is in `04-SCANER-Master-Capability-Matrix-v2.csv`.

---

## 8. Reconciliation with the owner-approved Windows system-wide autofill requirement

The brief requires reconciling the audit's completion metrics with the owner-approved
**Windows system-wide autofill** requirements. This reconciliation produces a
**lower** number, and the Architect should see why.

**The REC-01 matrix under-represents the approved requirement.** It carries exactly one
autofill capability — **C25 "Browser form inspection and autofill"**, scoped *"P0 pilot
sites only"*, scored **Defective 0.00**, weight 5. Autofill into **non-browser Windows
applications** — the UIA companion — appears in the registers only as findings
(F-DESK-001…008, REC-06). It carries **no weight in the denominator at all**.

So an approved P0 requirement is, in metric terms, invisible.

If a capability **C41 "Windows system-wide autofill (UIA companion)"** is added at P0,
in scope, weight 5, scored **0.00** (the companion is non-functional — `repro_uia.py`
fails with `AttributeError: 'dict' object has no attribute 'label'`, and
`getattr(control, 'is_password', False)` returns `False`, meaning password fields are
not detected):

| Scope | As scored (REC-01/02) | Reconciled with system-wide autofill |
|---|---|---|
| Overall | 68.0% | **66.1%** |
| Core MVP | 78.6% | **75.9%** |

**Recommendation to the Main Architect:** adopt C41 so the approved scope is represented
in the denominator. REC-02 has **not** applied this change — adding a capability to the
master matrix is an Architect decision, not a recovery-batch decision. The matrix as
delivered preserves the original C01–C40 set.

The current autofill status, stated plainly:

- **Browser autofill (C25)** — the extension **token API** works and is test-verified
  (`test_extension.py`, `test_mvp_integration.py` pass). The **browser extension and
  native messaging host are not installed and not registered**, and REC-02 now makes the
  launcher say so rather than implying otherwise. Remains **Defective**.
- **PDF form filling (C26, C27)** — genuinely working and runtime-verified, including
  verified-only enforcement and stale-binding rejection. This is the one autofill path
  that is demonstrably sound.
- **System-wide / desktop autofill** — **not operational**, unweighted, REC-06.

---

## 9. Traceability

Preserved in full, as required.

- **C01–C40** — the capability matrix retains all 40 original IDs, priorities, release
  scopes, weights, implementation states and scores. REC-02 **appends** four columns
  (verification tier, Windows verification state, Windows evidence, implementation
  change) and alters no original column.
- **U01–U22** — no UX refinement was touched. REC-02 made no interface change. All
  U-findings remain with REC-08.
- **DEC-01–DEC-15** — no decision was revisited. Two were **re-verified at runtime** for
  the first time on Windows:
  - **DEC-09** (candidate / resolved / human-verified separation; verified-only
    autofill) — enforced in core workflow step 7: the unverified field was not proposed.
  - **Production fail-closed** — re-verified: startup refused without `SCANER_DB_KEY`.
- **F-* finding IDs** — all 65 original IDs retained with their original batch
  assignments; 10 new IDs appended (`F-PKG-010`…`013`, `F-PDF-001`, `F-DATA-007`,
  `F-TEST-001`…`004`). No ID was reused or renumbered.
- **Roadmap PH-00…PH-14** — unchanged.

---

## 10. Constraints observed

| Constraint | Observed |
|---|---|
| No business logic modified | Yes — changes are configuration, packaging, path resolution, engine discovery and test correctness |
| No interface redesign | Yes — no frontend source changed |
| No refactoring | Yes — `make_engine()` body byte-identical; `validate()` unchanged |
| No files deleted | Yes |
| No user changes overwritten | Yes — verified by diff against the bundle before relocation |
| No push or deploy | Yes — no remote exists |
| No real customer or identity documents | Yes — synthetic fixtures only |
| No real visa portals | Yes |
| No irreversible operations | Yes |
| No sensitive values in reports | Yes — no key material reproduced |
| No proprietary source transferred externally | Yes |
| No evidence claimed that was not observed | Yes — every figure traces to a recorded command |
| Owner approval before system-wide changes | Sought and obtained; the one deviation is reported in §2.3 |
| Isolated synthetic workspace only | Yes |
| Scope not expanded to unrelated features | Yes — F-DATA-007 registered, not fixed |

Two incidental environment changes were made and **reverted**, and are recorded rather
than omitted: `pytest` created `.pytest_cache/` and two `__pycache__/` directories in
the project during the first run; all three were removed and the tree re-verified
against `bc0dcf1`.

---

## 11. Verdict

**The REC-01 NO-GO stands.**

REC-02 achieved what it was scoped to achieve: SCANER is now reproducibly buildable,
runnable and testable on the owner's Windows PC, and its core workflow is demonstrated
end to end against a live server. The environment and packaging blockers are gone.

It is still **not releasable**. 19 P0 findings remain open, including an unverifiable
backup path (F-DATA-007), a non-operational browser autofill path (C25) and a
non-operational system-wide autofill companion — the last of which is a P0 requirement
the metrics do not currently count.

**Recommended gate decision: accept REC-02 and authorise REC-03** (data, retention and
security corrections), with F-DATA-007 as its first item.

**Stopping here for Main Architect acceptance, as instructed.**
