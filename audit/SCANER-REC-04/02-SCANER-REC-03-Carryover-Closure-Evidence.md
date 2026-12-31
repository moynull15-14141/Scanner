# SCANER — REC-03 Carryover Closure Evidence

**Mission:** SCANER-REC-04 — Core Workflow Functional Completion & Security Carryover
**Deliverable:** 2 of 9
**Branch:** `recovery/REC-04`
**Baseline:** `5ae41cb` (REC-03, accepted)
**Date:** 2027-01-01

---

## 1. Purpose

REC-03 was accepted with limitations. This document accounts for what was
carried into REC-04 and what happened to it: the governance regression in the
register generator, the security carryover items, and the items REC-03 left
partially verified.

It also records the things that were carried forward **unchanged**, because an
audit that only lists what it fixed is not an audit.

---

## 2. The register regression — the first thing REC-04 had to fix

§2A of the brief requires that "previously resolved findings must retain their
resolution status unless a regression is demonstrated". That clause exists
because REC-03's own register generator violated it.

`gen_register_v3.py` matched each finding against its `RESOLVED` and `PARTIAL`
dictionaries and then fell through to a blanket `else`:

```python
else:
    row["REC-03 status"] = f"OPEN (not in REC-03 scope; batch {row['Batch']})"
```

Every finding REC-02 had resolved and REC-03 had not re-touched fell into that
branch. **Twenty findings, five of them P0, were silently reverted to OPEN** —
not because a regression was found, but because the generator had no branch for
"someone else already fixed this". The register therefore contradicted the
totals printed beside it in the same batch's own reporting.

This is a reporting defect rather than a product defect, and it is the more
dangerous kind: a product defect shows up when somebody uses the product, while
a register that under-reports its own progress is believed. It also cuts the
other way — a generator willing to rewrite a status without evidence can
overstate as easily as it understates.

**The fix, applied at the REC-04 entry gate** (commit `bd8a01f`), adds the
missing branch to `gen_register_v3.py`:

```python
elif row["REC-02 status"].startswith("RESOLVED"):
    row["REC-03 status"] = "RESOLVED in REC-02 (carried forward)"
```

**The structural fix**, in `gen_register_v4.py`, is that there is no
fall-through that can change a status, and the carry-forward is **asserted**
rather than trusted:

```python
reverted = [r["Finding ID"] for r in rows
            if r["REC-03 status"].startswith("RESOLVED") and not resolved(r)]
assert not reverted, f"resolutions silently reverted: {reverted}"
```

The generator prints `carry-forward assertion passed: no earlier resolution was
reverted (35 carried)` on every run. The same mistake cannot recur silently; it
now fails the build of the deliverable.

A second guard was added for the opposite error: `CONFIRMED` entries assert
`previous.startswith("RESOLVED")`, so a finding cannot be recorded as
"confirmed at runtime" unless it was genuinely resolved earlier.

---

## 3. Confirmed baseline figures

The brief gives REC-03's figures, and a metric that cannot reproduce the figure
it continues is the wrong metric. `gen_matrix_v4.py` recomputes the REC-03
columns from the same rows by the same definition, and the result matches:

| Figure | Brief states | Recomputed | Match |
|---|---|---|---|
| Overall implementation | 72.5% | 130.5/180 = 72.5% | yes |
| Core MVP implementation | 82.8% | 120.0/145 = 82.8% | yes |
| Overall runtime-only evidence | 70/180 = 38.9% | 70/180 = 38.9% | yes |
| Overall runtime-or-test evidence | 138/180 = 76.7% | 138/180 = 76.7% | yes |

This mattered in practice. My first coverage definition weighted tier T at 0.5
over a denominator that excluded tier N, which gave REC-03 as 41.4% and 61.5% —
plausible-looking numbers that silently redefined the metric mid-programme. The
definition was changed to the one that reproduces the stated baseline:
denominator is the full 180 capability weight, runtime-only counts weight at
tier R, runtime-or-test counts weight at tier R or T. The REC-03 column is
recomputed on every run so any future drift is visible rather than inferred.

Register totals also reconcile: 81 findings in, 36 previously resolved, 45
unresolved including 12 P0 — the historical totals §2A names.

---

## 4. Security carryover items

### 4.1 Backup metadata, credential lifecycle, MFA replay, test isolation

Closed at the entry gate, commits `6903b7f` and `bd8a01f`. Verified by
`tests/test_rec04_carryover.py` (31 tests) and by the recovery drill.

**The drill found defects in its own earlier version**, which is recorded here
because it is the honest account: the first drill passed, and the passes were
not worth much until each step was made to check the thing it claimed rather
than the status the operation returned.

`evidence/recovery-drill-run.txt`, 10/10:

| Step | What was proven |
|---|---|
| 2 | Archive verified, complete and **deep-verified** with 2 objects actually decrypted; the manifest leaks nothing; `inspect` withholds contents without the passphrase |
| 3 | Preview wrote nothing; restoring over the **active** workspace refused |
| 4 | The archive carries **no key storage**; with the DPAPI key files deleted, key resolution **fails closed** |
| 5 | A wrong passphrase refused (exit 2); recovery through `python -m scaner.recovery_cli` into a fresh directory with no original workspace and no DPAPI profile; **no key material in the command output** |
| 6 | The restored application starts healthy with **no key in its environment** — both keys came from the DPAPI store the recovery command installed |
| 8 | Bytes identical, version records identical, integrity `all_match`, profile fields identical, mappings identical, 12 audit records restored with 3 of them provenance for the compared document |
| 9 | **Six credential classes all refused by status code** — anonymous, pre-backup collection request, integration token, mobile pairing, session, share grant. No probe was allowed to pass with 200. Rows cleared on restore: 2 sessions, 1 integration token, 1 share grant, 1 collection request, 1 mobile pairing |
| 10 | A corrupted archive rejected (`ciphertext_hash_mismatch`) and refused at confirmation with nothing written; a truncated archive rejected (`backup.corrupt_archive`); an archive missing a listed object rejected (`entry_missing`) |

Step 9 is the one that matters most for a carryover batch: a restored backup
must not resurrect credentials that were valid when it was taken. It is checked
by status code per class, not by inspecting the database, because the question
is whether access is granted.

### 4.2 F-TEST-005 — shared test data directory

**Resolved.** `tests/conftest.py` now creates a unique run directory per
session via `tempfile.mkdtemp` with an ownership marker, drops and recreates
the schema per module, clears the vault, quick-tools, OCR, scan-pending and
output areas, and removes the run directory at session finish **only when the
marker proves it owns it**.

This was a prerequisite for §8's "repeated and independently selected test
suites": a suite that leaks state between modules cannot be run in isolation,
so every isolation claim made before it was fixed was unverifiable.

### 4.4 F-SEC-010 — the default startup path, found by §8's own mandate

Not a carryover: a P0 this batch discovered while performing §8's "fail-closed
verification through the default application startup path". The application's
guard was verified in REC-03 and recorded as F-SEC-005 resolved; it was
correct, and the launcher satisfied it before anyone reached it. Set out in
full in deliverable 8 §6.

### 4.3 F-BRW-001 — native host authentication

**Still open, unchanged, P0.** REC-03 recorded it as partially addressed. §9 of
this brief excludes the REC-05 browser extension, so REC-04 did not touch it.
It is carried forward with its REC-03 evidence intact rather than restated as
progress.

---

## 5. Items closed this batch that predate it

Nine findings carried from earlier batches were closed in REC-04. Three are P0.

| ID | Sev | Batch | What it was | How it closed |
|---|---|---|---|---|
| F-MOB-001 | P0 | REC-07 | Mobile upload route does not exist | Route contract corrected and pinned; the old token-in-path route proven **absent**, not merely unused |
| F-MOB-002 | P0 | REC-07 | Pairing auto-confirmed without desktop approval | The confirm call moved out of `pair()` into a handler a person triggers |
| F-MOB-003 | P0 | REC-07 | Pairing token placed in the request URL | Token travels in `x-scaner-pairing`; it reaches no access log, history entry or `Referer` |
| F-UX-003 | P1 | REC-07 | Device workspace is a status panel, not an integration surface | **Partially** — metrics and inventory are now measured endpoints; the visual redesign stays with REC-08 |
| F-TEST-005 | P1 | REC-05 | Test modules share one data directory | Per-session isolated run directory with an ownership marker |
| F-API-001 | P2 | REC-05 | A job's result identifiers are not reachable over HTTP | `job_result_view()` with a published allow-list, plus a second allow-list for nested blocks |
| F-API-002 | P2 | REC-05 | A specific document version cannot be downloaded | `_resolve_version()`; the requested version or a clear error, never the latest as a silent substitute |
| F-API-003 | P3 | REC-07 | A single form template cannot be fetched by id | `GET /forms/templates/{id}` with `forms.template_not_found` |
| F-PDF-001 | P1 | REC-02 | Bengali font discovery used a Linux-only glob | Resolved in **REC-02**; REC-04 confirmed it against actual output. Attribution stays with REC-02 |

F-MOB-002 deserves its own sentence. The backend gate was real and would have
passed a test of itself; the capture page satisfied it in code, one line after
printing "confirm on desktop". For three batches, no human had approved a
single mobile transfer. A guard that something else satisfies automatically is
not a guard, and neither source review nor a green suite surfaces it — only
asking "who actually performs this step?" does.

F-MOB-001 was first rediscovered independently during §4's work and logged as a
new finding, F-MOB-008, before it was matched to the existing row. The
duplicate was folded into F-MOB-001 rather than carried as a second row, so the
register does not double-count it.

### 5.1 Two misattributions of my own, corrected

Both were caught by cross-checking cited IDs against the register rather than
against memory, and both would have put a true statement next to the wrong
finding:

- I initially recorded **F-PDF-001** as resolved in REC-04 with the redaction
  evidence attached. F-PDF-001 is the REC-02 Bengali font glob, already
  resolved. The redaction work is recorded as the new findings F-PDF-002/003/004.
- I initially recorded **F-OCR-002** as resolved with the Bangla searchable-PDF
  evidence. F-OCR-002 is "OCR timeout is fixed and concurrency is unbounded",
  batch REC-10, and this batch did not run a batch OCR load test. It remains
  **open**.

---

## 6. Carried forward unchanged

Thirty-five findings resolved in an earlier batch were carried forward with
their resolutions intact and their original evidence preserved. Each is marked
as carried forward rather than restated as this batch's work.

No regression was demonstrated against any of them. The basis for that
statement is not absence of evidence: the REC-03 runtime verification was
**re-run** in REC-04 — recovery drill 10/10, core workflow 10/10, migration drill 10/10,
full suite 289 passed — so the resolutions were re-exercised, not merely left alone.

Thirty-nine findings remain open, including **nine P0**. All nine sit in the
browser extension (REC-05), desktop companion (REC-06) and system-wide autofill
(C41) work that §9 of this brief explicitly excludes. They are listed in
deliverable 9.

---

## 7. Register movement

| | REC-03 | REC-04 |
|---|---|---|
| Findings | 81 | 99 |
| New this batch | — | 18 |
| Resolved cumulatively | 36 | 60 |
| Open | 45 | 39 |
| P0 total | 26 | 31 |
| **P0 open** | **12** | **9** |

P0 total rose by five because five of this batch's own discoveries are P0 —
redaction losing nine pages of ten, redaction unavailable for born-digital
PDFs, a signed document altered silently, an ambiguous date resolved and marked
valid, and the default startup path storing data unencrypted. All five were
fixed in the same batch that found them.

The open count falls while the total rises, which is the shape an honest audit
takes when the verification is made harsher: looking properly finds more than
it closes, and the closed ones are closed against evidence.
