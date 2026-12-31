# SCANER — Windows Runtime Verification Report

**Mission:** SCANER-REC-04 — Core Workflow Functional Completion & Security Carryover
**Deliverable:** 8 of 9
**Branch:** `recovery/REC-04`
**Baseline:** `5ae41cb` (REC-03, accepted)
**Date:** 2027-01-01

---

## 1. Environment

| | |
|---|---|
| OS | Windows 10 Pro 19045, not elevated |
| Python | 3.12.13 (uv-managed) at `src/app/backend/.venv` |
| Owner's Python | 3.14.6, untouched |
| Node / npm | v24.15.0 / 11.12.1 via fnm — **PowerShell only**, fnm is not initialised in Git Bash |
| Git | 2.50.1, `core.autocrlf=true` |
| Tesseract | 5.4.0.20240606, workspace-local at `src/feasibility/tools/tesseract-win/` |
| SQLCipher | 4.22.0 community, via `sqlcipher3` |
| PDF libraries | PIL 10.4.0, reportlab 4.2.5, pypdf 5.1.0 |
| PDF rasterizer | **none** — `fitz`/`pymupdf`, `pdf2image`, `pypdfium2` all absent |
| Browser automation | **none** — `playwright`, `@playwright/test`, `puppeteer` all absent |

No system-wide installation, registry change or global package install was
made. Every run used a disposable synthetic data directory created by the run
itself, carrying an ownership marker that cleanup validates before deleting
anything. The owner's own workspaces were never read or written.

---

## 2. §8 mandatory verification list

Each item from the brief, with what was actually done.

| # | Required | Result | Evidence |
|---|---|---|---|
| 1 | Full isolated backend regression suite | **289 passed** | `evidence/backend-test-suite.txt` §1 |
| 2 | Repeated and independently selected test suites | **Done** — suite run twice, and every module run selected on its own, in both forward and reverse order | `evidence/backend-test-suite.txt` §2–§4 |
| 3 | Frontend typecheck and production build | **Clean**; 46 modules, built in 2.40s | §4 below |
| 4 | Fresh encrypted migration | **Done** — 35 tables, cipher 4.22.0, REC-04 columns present | `evidence/migration-drill-run.txt` step 1 |
| 5 | Existing-data upgrade | **Done** — upgrade in place on populated encrypted data | `evidence/migration-drill-run.txt` steps 4–7 |
| 6 | Live core workflow using extracted and verified identity provenance | **10/10** | `evidence/core-workflow-run.txt` |
| 7 | Exact-version download verification | **Done** — bytes fetched by exact `version_id` and hashed | `evidence/core-workflow-run.txt` step 1 |
| 8 | Backup and restore carryover security tests | **10/10** | `evidence/recovery-drill-run.txt` |
| 9 | Missing-key and wrong-key rejection | **Done** — fail-closed with keys deleted; wrong passphrase refused (exit 2) | `evidence/recovery-drill-run.txt` steps 4–5 |
| 10 | Sensitive-field and stale-confirmation rejection | **Done** | `evidence/core-workflow-run.txt` steps 7–8; `test_rec04_observability.py` |
| 11 | English, Bangla and mixed OCR fixture validation | **Done, and measured** — English 1.000, mixed 0.986, Bangla 0.670 | `evidence/extraction-measurement.txt` |
| 12 | PDF rendering, searchable extraction, redaction and field read-back | **13/13 live** plus 39 tests | `evidence/redaction-probe-run.txt` |
| 13 | **Manual user-facing workflow checks through the actual running UI** | **BLOCKED** | §6 below |

Twelve of thirteen done. The thirteenth is blocked, not deferred quietly, and
§6 states exactly what that costs the batch's claims.

---

## 3. Backend suite: isolated, repeated, independently selected

```
## 1. full isolated suite, run A
289 passed, 2 warnings in 183.31s (0:03:03)
```

Every module also passes **selected on its own**, in a separate process, in
forward and reverse order. The per-module figures are in
`evidence/backend-test-suite.txt`; the REC-04 modules are:

| Module | Tests |
|---|---|
| `test_rec04_carryover.py` | 31 |
| `test_rec04_core_workflow.py` | 13 |
| `test_rec04_extraction.py` | 38 |
| `test_rec04_intake.py` | 10 |
| `test_rec04_observability.py` | 29 |
| `test_rec04_redaction.py` | 27 |
| `test_rec04_scan_quality.py` | 30 |
| `test_rec04_searchable.py` | 12 |
| `test_rec04_startup.py` | 6 |
| **REC-04 total** | **196** |

This was only possible because F-TEST-005 was fixed first: the suite used to
share one data directory across modules, so state leaked and no module could
be trusted in isolation. Every isolation claim made before that fix was
unverifiable, including claims that happened to be true.

**No test was deleted, skipped or weakened.** `test_rec04_searchable.py`
started at 7 passed / 3 skipped because the operation raised a bare
`PdfStreamError` on a non-PDF source; the skips were removed by fixing the
product — the refusal `pdf.not_a_pdf` — and the module now reports 12 passed
with no skips. The suite grew 93 → 289 across REC-03 and REC-04.

Growth across batches: 48 (REC-02) → 93 (REC-03) → 289 (REC-04).

**What is not claimed:** randomised test ordering was not exercised.
`pytest-randomly` is not installed and installing it is an environment change
that was not authorised. Order-independence is demonstrated for whole-suite
runs, per-module selection and reversed selection, and is not claimed beyond
that.

---

## 4. Frontend

Run from PowerShell, because fnm is not initialised in Git Bash:

```
> npm run typecheck
> tsc --noEmit
                                     (clean)

> npm run build
> tsc --noEmit && vite build
vite v6.0.7 building for production...
✓ 46 modules transformed.
dist/assets/index-DzMzWt0f.js   226.39 kB │ gzip: 70.02 kB
✓ built in 2.40s
```

And the built interface is **actually served** by the backend. The application
was started through the ordinary path, with no `--allow-no-frontend`, so it had
to find and serve the build rather than skip it:

```
GET /                          -> 200 text/html, 357 bytes
GET /index.html                -> 200 text/html, 357 bytes
asset referenced by index.html -> /assets/index-DzMzWt0f.js
GET that asset                 -> 200 application/javascript, 233113 bytes
```

The hashed bundle name is the one this build emitted, so the server is serving
this build and not a stale copy. Evidence: `evidence/ui-verification.txt`.

---

## 5. Migration: fresh and existing-data

`migration_drill.py`, **10/10**. REC-03 verified its own existing-data upgrade
but kept no script, so it could not be repeated; this is that check made
repeatable and carried forward to the migration REC-04 added
(`b2c3d4e5f6a7` → `c3d4e5f6a7b8`).

The pre-upgrade state is reached by the project's **own `alembic downgrade`**
from a populated head, not by reconstructing an old schema with hand-written
SQL. The starting state is therefore one the project can actually produce, and
no insert bypasses the application.

| Step | Proven |
|---|---|
| 1 | Fresh encrypted migration: 35 tables, cipher 4.22.0, REC-04 columns present |
| 2 | Populated **through the running application** — real encrypted vault objects, not an empty schema |
| 4 | Downgraded to `b2c3d4e5f6a7`; REC-04 columns **absent**; document rows intact |
| 5 | Upgraded in place on populated encrypted data; columns added |
| 6 | Application starts healthy on the upgraded workspace; the existing account still logs in |
| 7 | Both documents retrieved **after** the upgrade and **byte-identical by SHA-256**; no row losses |
| **8** | **An integration token minted before the upgrade is refused (HTTP 401)** |
| 9 | Single head; added columns present at head and proven absent at the prior revision |
| 10 | A keyless migration is refused naming `SCANER_DB_KEY`; no database written |

Step 8 is the one worth having. This migration adds `integration_tokens.
session_id` as **nullable**, so a pre-upgrade token has no session binding.
The dangerous outcome is not that such a token stops working — it is that a
missing binding reads as "nothing to check" and the token keeps working with
its binding unenforced. Nullable security columns fail open by default. This
one does not.

An upgrade that merely exits 0 on an empty database proves almost nothing; the
interesting failures are in the data, which is why steps 2 and 7 bracket the
upgrade with real content and a hash comparison.

---

## 6. Fail-closed through the default startup path — and what it found

§8 asks for fail-closed verification **through the default application startup
path**. That turned out to be a different question from the one earlier batches
had answered, and asking it properly found a P0.

The application's own guard is correct, and REC-03 verified it: a keyless
migration is refused and the refusal names `SCANER_DB_KEY`. Nothing reached
that guard from the launcher, because `packaging/launcher.py` ran:

```python
env.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
```

on every non-production start. Recorded while the defect was live:

```
$ (no SCANER_DB_KEY, no SCANER_ALLOW_PLAINTEXT_SYNTHETIC)
$ python packaging/launcher.py start --allow-no-frontend
SCANER started pid=16300 http://127.0.0.1:8774
launcher exit=0
GET /api/v1/health -> 200
$ head -c 16 scaner.db | xxd
00000000: 5351 4c69 7465 2066 6f72 6d61 7420 3300  SQLite format 3.
```

A running server, a healthy endpoint, and a **plaintext** database. For a
product whose central promise is that identity documents are encrypted at rest,
the ordinary way to start it produced an unencrypted workspace and said nothing
— not at startup, not in the log, not in the interface. The operator never gave
permission; the launcher gave it on their behalf. **F-SEC-010, P0.**

After the fix, all three paths verified:

| Path | Result |
|---|---|
| No key, no explicit permission | **Refused**, exit 2, names both options, states the database would be UNENCRYPTED, and **writes nothing** to the data directory |
| `SCANER_DB_KEY` set | Starts, health 200, and the database does **not** begin with the SQLite magic string |
| `SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1` set explicitly | Starts, health 200, **behind a warning** |
| Production branch | Asserted unchanged: still requires both `SCANER_DB_KEY` and `SCANER_MASTER_KEY_B64` |

`tests/test_rec04_startup.py`, 6 passed, drives the launcher **as a subprocess**
rather than importing it, because the defect was in what the launcher passes to
the child process and a test that inspects a dict in-process would not see it
return.

This is the same shape as F-MOB-002, where the capture page confirmed its own
pairing. Both are guards that exist, refuse correctly, and are satisfied by the
caller before anyone reaches them. Neither source review of the guard nor a
green suite surfaces that; only exercising the path a person actually uses does.

---

## 7. BLOCKED: manual user-facing workflow checks through the running UI

§8 requires manual checks through the actual running interface, with "genuine
interaction evidence, not merely screenshots of empty workspaces or
source-level assertions". **This is not claimed as done.**

No browser automation is available: `playwright`, `@playwright/test` and
`puppeteer` are all absent. Installing Playwright downloads browser binaries,
which is an environment change requiring the owner's explicit approval under
the standing constraints. It was not made. Per those constraints the item is
recorded as **blocked** rather than worked around, and rather than substituted
with the two things §8 names and rejects.

**What this costs the batch's claims.** Every workflow claim in these
deliverables rests on the API as exercised against the running application,
plus the build, typecheck and asset-serving checks above. Nobody has clicked
through the interface. A rendering fault, a control that does not fire, a state
that does not update, or a message that never appears would not have been
caught.

That is not a theoretical gap. **Three of this batch's findings were frontend
defects** — F-MOB-001 (the intake route could never have worked, and reported
success while failing), F-MOB-002 (the page approved its own pairing) and
F-MOB-009 (multi-file and multi-image intake dropped everything but the first).
They were found by reading the frontend against the backend contract. That is a
weaker method than using the product, and it is the method that was available.
It is reasonable to assume more of that class remains.

**Outstanding:** a person, or an approved browser-automation install, driving
capture, review, profile build, fill and export through the interface.

---

## 8. Verification coverage

Computed by the definition that reproduces the brief's stated REC-03 baseline:
denominator is the full 180 capability weight; runtime-only counts weight at
tier R; runtime-or-test counts weight at tier R or T.

| | REC-03 | REC-04 |
|---|---|---|
| Overall, runtime-only | 70/180 = **38.9%** | 105/180 = **58.3%** |
| Overall, runtime or test | 138/180 = **76.7%** | 153/180 = **85.0%** |
| Core MVP, runtime-only | 70/145 = 48.3% | 105/145 = **72.4%** |
| Core MVP, runtime or test | 120/145 = 82.8% | 135/145 = **93.1%** |

The REC-03 column is **recomputed from the same rows** on every run, and
matches the brief's figures exactly, so drift between batches is visible rather
than inferred.

Tier distribution by weight:

| Tier | REC-03 | REC-04 |
|---|---|---|
| R — observed running | 70 | **105** |
| T — test only | 68 | 48 |
| S — source only | 21 | **6** |
| N — not verified (deferred) | 11 | 11 |
| B — blocked | 10 | 10 |

Source-only evidence fell from 21 to 6: the shift is from "the code reads
correctly" to "the thing was observed doing it".

**These are evidence figures, not implementation figures.** Implementation is
reported separately in deliverable 6 (overall 79.4%, core MVP 91.4%). They are
different questions and the brief requires them kept apart.

---

## 9. Qualifications a reader should carry forward

1. **The human review step in the recorded core workflow is SIMULATED.** The
   run drives it through the API as a reviewer would; no person clicked it. The
   evidence file labels it on its own line rather than in a footnote.
2. **Manual UI verification is blocked** (§7). This is the largest gap in the
   batch's evidence.
3. **Bangla OCR accuracy is 0.670** against fixture ground truth, versus 1.000
   English. Recorded as F-OCR-008, open, batch REC-10. Weak reads abstain
   rather than guess, so the measured resolved-but-wrong count is zero.
4. **No PDF rasterizer is installed**, so a page embedding several images
   cannot be redacted. It is refused with
   `redact.multiple_images_unsupported`, not half-applied. Recorded as
   F-PDF-008, open, batch REC-09.
5. **Everything was verified on one machine** — this Windows 10 Pro 19045
   workstation. Nothing here speaks to other Windows versions or to office
   hardware under load; the batch OCR load test (F-OCR-002) remains open.
6. **Nine P0 findings remain open**, all in the browser extension (REC-05),
   desktop companion (REC-06) and system-wide autofill (C41) work that §9 of
   this brief excludes from the batch.
