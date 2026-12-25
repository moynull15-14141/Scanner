# 04 — SCANER Recovery & Completion Roadmap

**Mission:** SCANER-REC-01 · **Date:** 2026-12-25 · **Status:** proposed, awaiting approval

The original roadmap **PH-00 → PH-14** and all requirement IDs (C01–C40, U01–U22,
DEC-01–15) remain authoritative. The REC sequence below is a **recovery plan**, not a
replacement specification: it adds no features and removes no approved requirement.
Every batch maps back to C-IDs and to findings in deliverable 03.

Effort is given in **engineer-days** as a range. Totals assume one engineer; REC-05 and
REC-06 can run in parallel with REC-07/08 after REC-03 completes.

---

## Sequencing rationale — and where it departs from the suggested order

The suggested structure is followed with **three deliberate changes**, driven by verified
dependencies rather than convention:

1. **Data recovery is promoted into REC-03, ahead of all feature work.** F-DATA-001/002
   mean no backup can be restored. Any pilot that accumulates verified identity data
   before this is fixed risks irreversible loss. This is the highest-value fix in the
   project and it does not depend on anything else.
2. **Environment and repository recovery (REC-02) must come first and is larger than
   implied.** Nothing can be tested at all until the backend installs (F-PKG-002) and
   the UI exists (F-PKG-001); and no work should proceed on a non-repository
   (F-REPO-001/002). Until REC-02 lands, every claim in this audit beyond source
   inspection stays unverifiable.
3. **Browser (REC-05) and desktop (REC-06) autofill each need a shared prerequisite**
   that belongs in REC-03, not in either batch: a token-authenticated, fail-closed
   service boundary (F-BRW-001, F-SEC-001). Building it twice would guarantee drift —
   the exact failure mode that produced F-DESK-004.

---

## REC-02 — Environment Setup & Core Application Recovery

**Objective:** make the project buildable, runnable, testable and version-controlled on
the owner's Windows PC. Nothing else can be verified until this lands.

**Scope:** restore Git; install Python 3.12 and Tesseract with Bengali; produce a
working `dist/`; reconcile the data directory; fix launcher lifecycle correctness.
**Out of scope:** any feature behaviour.

**Defects addressed:** F-PKG-001, F-PKG-002, F-PKG-003, F-PKG-007, F-PKG-008, F-PKG-009,
F-ENV-001, F-OCR-001, F-REPO-001, F-REPO-002, F-ARCH-001, F-ARCH-002
**Capabilities:** C07, C39 · **Modules:** `packaging/`, `core/config.py`, `db/session.py`,
`ocr/engine.py`, `frontend/`
**Prerequisites:** none — **this batch gates every other batch**

**Acceptance criteria**
1. `d:\office\scaner` is a Git repository at `bc0dcf1` with a clean tree; `prd/`,
   `architecture/` and `feasibility/` are tracked with history preserved.
2. `pip install -r requirements.lock.txt` exits 0 on the owner's PC.
3. `pytest` runs the full backend suite; **the prior "8 passed" claim is re-established
   or corrected on Windows**.
4. `alembic upgrade head` and `launcher.py start` use the **same** data directory, proven
   by schema-version assertion after a fresh install.
5. `launcher.py diagnostics` reports `frontend_built: true`; the UI loads at
   `127.0.0.1:8765`.
6. Tesseract is discovered on Windows without the Linux `usr/` layout; `ben` and `eng`
   both report versions.
7. Double `start` is refused; `stop` closes cleanly and reports the real outcome.

**Required tests:** full backend suite, migration verification, launcher
start/stop/restart/health/diagnostics, OCR engine discovery, clean-extraction startup
independent of the development directory.
**Effort:** 5–8 days · **Completion impact:** runtime verification 2.5 % → ~55 %;
packaging 27.8 % → ~50 %

---

## REC-03 — Critical Security & Data Integrity

**Objective:** make recovery real, close the authorization boundary, and stop the product
reporting assurance it does not have.

**Scope:** backup contents and restore; verification that verifies; retention
enforcement; fail-closed scoped tokens; DPAPI wiring; honest diagnostics.

**Defects addressed:** F-DATA-001, F-DATA-002, F-DATA-003, F-DATA-004, F-DATA-005,
F-DATA-006, F-SEC-001, F-SEC-002, F-SEC-004, F-SEC-005, F-SEC-006, F-EVID-001
(F-SEC-003 MFA included only if the owner does not defer it in writing)
**Capabilities:** C31, C34, C35, C36 · **Modules:** `admin/`, `core/crypto.py`,
`db/session.py`, `forms/router.py`, `system/router.py`
**Prerequisites:** REC-02

**Acceptance criteria**
1. A backup archive contains the database **and** a documented key-recovery path; a
   restore into a clean directory reproduces a working workspace with decryptable
   documents. **Demonstrated as a drill, not a manifest.**
2. Verification decrypts and hashes each entry and **fails** on a deliberately corrupted
   archive.
3. Key recovery is documented and exercised: a restore succeeds after the originating
   Windows user profile is simulated as lost.
4. `retention/run` shreds documents past `retention_days`, honours `legal_hold`, and
   reports only work actually performed. Temporary expiry runs on a timer.
5. Extension endpoints return 401 without a valid scoped token (**fail closed**).
6. The master key is retrieved through `OSKeystoreProvider` on Windows and survives a
   restart; `SCANER_MASTER_KEY_B64` is a documented fallback, not the only path.
7. Startup asserts `cipher_version` and fails closed on a wrong key.
8. No endpoint reports `runtime_verified` or `legal_hold_protected` from anything but an
   observed result.

**Required tests:** backup/restore drill, corrupted-archive rejection, key-recovery
drill, retention enforcement with a legal hold, token fail-closed suite, SQLCipher
wrong-key startup failure, security regression suite.
**Effort:** 8–12 days · **Completion impact:** MVP 78.6 % → ~86 %; security 66.1 % → ~90 %

---

## REC-04 — Core Workflow Functional Completion

**Objective:** finish the partially implemented P0 document capabilities and establish
real Windows runtime evidence for the core that already exists.

**Scope:** intake completion, Bangla searchable-PDF fidelity, redaction verification,
observability/reporting, settings enforcement.

**Defects addressed:** F-UX-001, F-OCR-002 (functional part); completion of C01, C14,
C18, C37, C40 partials
**Capabilities:** C01, C14, C18, C37, C40 · **Modules:** `documents/`, `ocr/`, `pdf/`,
`extraction/`, `admin/settings`, `frontend/`
**Prerequisites:** REC-02, REC-03

**Acceptance criteria**
1. Clipboard and drag-and-drop intake verified at runtime; original byte hashes proven
   unchanged across every derivative path.
2. Bangla searchable PDF: text extracted from the generated PDF round-trips to the
   source Unicode with correct shaping.
3. Redaction proven irreversible by extracting text and images from the output.
4. Settings are editable and **enforced** server-side.
5. OCR accuracy and timing measured on the existing synthetic fixtures and recorded with
   explicit limits. **No real-document accuracy claim is made.**

**Required tests:** intake integration, Bangla PDF round-trip, redaction extraction,
settings enforcement, OCR benchmark on fixtures.
**Effort:** 6–9 days · **Completion impact:** MVP ~86 % → ~91 %

---

## REC-05 — Browser Autofill Completion

**Objective:** make Domain H work end to end, for the first time.

**Scope:** rebuild the native-host authentication path on REC-03's token boundary; define
and implement the inline contract; add profile and document-instance selection; the third
fill mode; correct host registration; bound the mutation bridge.

**Defects addressed:** F-BRW-001 … F-BRW-009, F-PKG-004, F-DOC-001 (browser side)
**Capabilities:** C25, C26 · **Modules:** `extension/`, `extension/native-host/`,
`forms/router.py`, `packaging/launcher.py`, `packaging/windows/install.ps1`
**Prerequisites:** REC-02, **REC-03 (token boundary — hard dependency)**

**Acceptance criteria**
1. The full path executes in **both Chrome and Edge**: user action → content script →
   service worker → native host → backend authorization → eligibility → preview → explicit
   confirmation → destination revalidation → insertion.
2. Operator selects a verified profile and a current document instance from the inline
   panel; search returns results through a routed action.
3. All three modes work: Fill This Field, **Fill Selected Fields**, Fill All Matched Fields.
4. Exact proposed values are previewed; nothing is written without a separate explicit
   confirmation; a changed origin, tab or fingerprint **rejects** the fill.
5. Passwords, PINs, OTP, CAPTCHA, signature and consent fields are never filled; forms are
   never submitted; existing values are never silently overwritten.
6. Dynamic and multi-step forms work on `test-site/multistep.html`; React-controlled
   inputs accept values; one native-host process serves a session, not one per mutation.
7. Native-host registration uses real paths, the real extension ID per browser, and the
   `.bat` entry point; verified by registry inspection **and** a live round trip.
8. Fill reports state what was actually filled, skipped and failed.

**Required tests:** native-host protocol per action, auth fail-closed, inline contract,
mode tests, destination-change rejection, blocked-field suite, multi-step runtime,
process-count load test, registration verification.
**Effort:** 10–15 days · **Completion impact:** browser 31.3 % → ~90 %; C25 0.00 → 1.00

---

## REC-06 — Windows Desktop Autofill Completion

**Objective:** make Domain I work at all, and put it on the **same** eligibility
architecture as PDF and browser — closing the §7 inconsistency.

**Scope:** repair the control contract; connect ValuePattern insertion; route fills
through the shared eligibility endpoints; add preview, confirmation and revalidation;
profile search; clipboard fallback; shared alias source.

**Defects addressed:** F-DESK-001 … F-DESK-008, F-DOC-001 (desktop side)
**Capabilities:** C25 (desktop surface) · **Modules:** `companion/`
**Prerequisites:** REC-02, **REC-03 (token boundary)**, REC-05 (shared contract — strongly
recommended so both surfaces consume one preview/confirm API)

**Acceptance criteria**
1. Ctrl+Shift+Space opens Quick Insert with **real** profiles; search filters them;
   selection passes a profile object, not display text.
2. Text is actually inserted into Notepad, Word and Excel via UI Automation ValuePattern,
   with a recorded per-application result; unsupported applications are reported, not
   silently skipped.
3. Fills consume **only** eligible verified fields, obtained through the same
   preview/confirm eligibility endpoints as the browser. A test proves an ineligible,
   expired or superseded value is refused.
4. Exact-value preview and explicit confirmation precede every write; the destination
   window and control are re-validated immediately before insertion.
5. Password and protected controls are refused — proven by a test that would have caught
   F-DESK-002.
6. Clipboard fallback engages for controls without ValuePattern and clears without
   destroying unrelated clipboard content.
7. No keylogging, no background collection, no credential extraction, no OS security bypass.
8. A second hotkey press does not create a second Tk root or corrupt the message loop.

**Required tests:** real-shape control test (regression for F-DESK-001), insertion tests
per application, eligibility refusal test, password refusal test, clipboard guard,
repeat-activation test.
**Effort:** 10–14 days · **Completion impact:** companion 29.4 % → ~85 %

---

## REC-07 — Scanner & Mobile Integration

**Objective:** connect discovery to acquisition, and make mobile capture either genuinely
work or be explicitly disabled.

**Scope:** device selection and settings application; correct image format; progress and
cancellation; mobile contract, approval and transport; the device workspace UI.

**Defects addressed:** F-SCAN-001 … F-SCAN-006, F-MOB-001 … F-MOB-007, F-UX-003
**Capabilities:** C05, C06, C01 · **Modules:** `scanner/`, `mobile/`,
`frontend/MobileCapture.tsx`, `frontend/Workspaces.tsx`
**Prerequisites:** REC-02, REC-03 · **Hardware prerequisite:** a physical scanner, with
make and model recorded

**Acceptance criteria**
1. A discovered device can be **selected and acquired from**, with make and model recorded.
2. Requested DPI, colour mode, paper size and duplex are applied — or not accepted at all.
   Metadata never claims a setting that was not applied.
3. Acquired bytes match the recorded format (magic-byte assertion).
4. Acquisition reports progress and can be cancelled.
5. Discovery degrades gracefully when WIA is unavailable — never a 500.
6. Mobile upload reaches a real endpoint; the token travels in a header, never a URL.
7. Pairing requires an **explicit human desktop approval**; programmatic auto-confirm is
   removed and a test proves transfer fails before approval.
8. Multi-page capture with preview and retake; a scannable QR code is rendered.
9. Either secure LAN transport is implemented with TLS and verified from a real phone on
   an isolated network, **or** the feature is disabled and labelled as unavailable.
   Network restrictions are never weakened to make it appear functional.
10. TWAIN remains explicitly unimplemented and disclosed.

**Required tests:** named-device acquisition, settings application, format assertion,
cancellation, WIA-unavailable degradation, mobile integration, pre-approval refusal,
oversized-upload rejection, multi-page capture, real-phone transfer (if enabled).
**Effort:** 8–12 days (+2–3 if LAN transport is implemented)
**Completion impact:** scanner/mobile 40.0 % → ~85 %

---

## REC-08 — UI/UX Completion

**Objective:** remove demonstration-grade surfaces and complete localization.

**Scope:** template and recipe builders; per-item batch progress, retry and cancel;
recipient sharing workflow; full EN/BN; accessibility and error states; bundle splitting.

**Defects addressed:** F-UX-001 (UI part), F-UX-002, F-UX-004, F-UX-005, F-BRW-008;
completion of C17, C30, C32 partials
**Capabilities:** C15, C17, C30, C32, C37, C40 · **Modules:** `frontend/`
**Prerequisites:** REC-04 (settings enforcement), REC-07 (device surface)

**Acceptance criteria**
1. Templates and recipes are created and edited by the operator — no hardcoded samples.
2. Batch shows per-item progress with partial-failure reporting, retry and cancellation.
3. The recipient sharing and collection workflow is complete end to end.
4. Every workspace renders fully in English **and** Bangla; a missing-key check passes in CI.
5. Accessibility review (keyboard, focus, contrast, labels) passes on all 16 surfaces.
6. Error and empty states are explicit everywhere; no decorative control remains.

**Required tests:** template/recipe end-to-end, batch partial-failure and retry,
sharing workflow, locale sweep, accessibility audit, bundle-size check.
**Effort:** 8–12 days · **Completion impact:** frontend 68.8 % → ~92 %

---

## REC-09 — Windows Packaging & Distribution

**Objective:** produce a verifiable, installable, upgradable artifact.

**Scope:** build script, installer/portable package, upgrade and uninstall with data
preservation, checksums and provenance, dependency and license inventory, troubleshooting.

**Defects addressed:** F-PKG-005, F-PKG-006; residual F-PKG-001/002/003
**Capabilities:** C39, C40 · **Modules:** `packaging/`
**Prerequisites:** REC-02 … REC-08

**Acceptance criteria**
1. One command produces a versioned artifact with checksums and provenance records.
2. Installation on a **clean** Windows machine yields a working application — frontend,
   migrations and the native host all included — independent of the development directory.
3. Upgrade preserves user data; uninstall preserves data unless deletion is explicitly
   requested (the `-DeleteData` switch actually functions).
4. Native-host registration succeeds for Chrome and Edge from the installer.
5. A dependency and license inventory is published with the artifact.
6. Recovery and troubleshooting documentation is validated by someone following it.

**Required tests:** clean-machine install, upgrade and uninstall drills, checksum
verification, native-host registration, documented-recovery walkthrough.
**Effort:** 6–9 days · **Completion impact:** packaging 27.8 % → ~90 %

---

## REC-10 — Full Regression, Performance & Final Security QA

**Objective:** establish the Windows runtime evidence the project has never had.

**Scope:** full regression across all domains; OCR performance and Bangla fidelity under
load; backup/restore and retention re-drills; security regression; concurrency tuning.

**Defects addressed:** F-OCR-002 (performance); verification of every prior batch
**Capabilities:** all · **Prerequisites:** REC-02 … REC-09

**Acceptance criteria**
1. Full backend, frontend, extension, native-host and companion suites pass **on Windows**,
   with commands, exit codes and durations recorded.
2. OCR batch completes under representative office load without timeout; concurrency is
   bounded and tuned.
3. Backup, restore, key-recovery and retention drills repeated and passed.
4. Security regression passes: token fail-closed, session expiry, CSRF, workspace
   isolation, upload and ZIP controls, sensitive-data logging review.
5. Runtime verification coverage reaches **≥ 90 %** of in-scope capabilities.
6. Performance baselines recorded on the owner's actual hardware.

**Required tests:** full regression, OCR load, recovery drills, security regression,
performance baselines.
**Effort:** 6–10 days · **Completion impact:** runtime verification → ≥ 90 %

---

## REC-11 — Release Candidate & Authorized Pilot Readiness

**Objective:** assemble the release candidate and satisfy the non-engineering gates.

**Scope:** RC build, pilot documentation, operator training material, and the DEC-14
authorization package.

**Capabilities:** DEC-14, C36 · **Prerequisites:** REC-02 … REC-10

**Acceptance criteria**
1. All P0 findings closed and verified; no P1 open against a pilot-critical path.
2. Every gate in deliverable 06 passes.
3. **Written owner authorization, IP assignment and privacy review (DEC-14) obtained
   before any real document enters the system.** This is not an engineering task and
   cannot be satisfied by code.
4. Real-document OCR validation performed **only** under that written authorization.
5. Operator documentation and a recovery runbook validated in practice.

**Required tests:** gate review, authorization evidence review, pilot dry run on
synthetic data.
**Effort:** 4–6 days (excluding owner/legal lead time)

---

## Summary

| Batch | Objective | Effort (days) | Gates |
|---|---|---|---|
| REC-02 | Environment & core recovery | 5–8 | **Blocks everything** |
| REC-03 | Security & data integrity | 8–12 | Blocks REC-05/06; **highest value** |
| REC-04 | Core workflow completion | 6–9 | |
| REC-05 | Browser autofill | 10–15 | Principal goal |
| REC-06 | Desktop autofill | 10–14 | Principal goal |
| REC-07 | Scanner & mobile | 8–12 (+2–3) | Needs hardware |
| REC-08 | UI/UX completion | 8–12 | |
| REC-09 | Packaging & distribution | 6–9 | |
| REC-10 | Regression, performance, security QA | 6–10 | |
| REC-11 | RC & pilot readiness | 4–6 | Needs DEC-14 |
| **Total** | | **71–107 days** | ≈ 14–21 engineer-weeks |

Projected on completion: overall approved implementation ~68 % → **~94 %**; in-scope MVP
78.6 % → **~98 %**; runtime verification 2.5 % → **≥ 90 %**.

Parallelisation: after REC-03, REC-05 ∥ REC-06 ∥ REC-07 ∥ REC-08 can proceed with
separate engineers, compressing the calendar to roughly 9–13 weeks with three engineers.
REC-09 → REC-10 → REC-11 must remain sequential.

**Awaiting Product Owner and Main Architect approval. No implementation has begun.**
