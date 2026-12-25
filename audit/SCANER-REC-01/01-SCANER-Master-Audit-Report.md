# 01 — SCANER Master Audit Report

**Mission ID:** SCANER-REC-01 · **Priority:** P0 · **Date:** 2026-12-25
**Product Owner:** Md Moynul Hasan · **Environment:** Owner's local Windows 10 Pro PC
**Baseline:** Master PRD v0.9 (PH-01.03), accepted PH-01.04; bundle HEAD `bc0dcf1`

---

## 1. Executive summary

SCANER is a **real, substantial and coherently architected codebase**, not a shell. The
document pipeline — capture, scan correction, OCR orchestration, classification,
configurable extraction, MRZ/NID resolution, verified-field registry, profile
eligibility, PDF tooling and AcroForm/overlay form filling — is genuinely implemented,
with a disciplined separation of candidate, resolved and human-verified data, and a
shared eligibility engine (`_readiness`) that PDF form filling really does consume.

That core is, however, **not what the project reported itself to be**. This audit found
that the two capabilities named as *principal product goals* — browser smart autofill
(Domain H) and Windows system-wide autofill (Domain I) — are **non-functional end to
end**, each broken by more than one independent defect, and that **data recovery does
not exist**: the backup archive omits the database and the key material, and there is no
restore path at all. Several defects that earlier phase reports recorded as corrected in
PH-12.05A/12.05B are **reproducibly present**.

The decisive findings:

| # | Finding | Evidence |
|---|---|---|
| 1 | **Browser autofill cannot authenticate.** The native host sends no session cookie and no CSRF header; `current_session()` requires the cookie and `check_csrf()` requires the header. Every call returns 401/403. There is no configuration in which the extension can reach the backend. | F-BRW-001 |
| 2 | **Inline autofill also sends an invalid payload** — no `profile_id`, no `mappings` — so it would fail 422 even with working auth. The inline panel has no profile selector at all. | F-BRW-002, F-BRW-004 |
| 3 | **Windows companion crashes on every use.** `focused_control()` returns a `dict`; the adapter requires attributes. Reproduced: `AttributeError: 'dict' object has no attribute 'label'`. Its password guard is inert for the same reason, and `set_value()` — the only actual insertion mechanism — has **no caller anywhere**. | F-DESK-001/002/003 |
| 4 | **Backups cannot restore.** The archive contains vault ciphertext and a manifest; `scaner.db` and the master key are absent, and no restore endpoint exists. `backup_verify` only checks the archive against its own manifest and never compares the hashes it carries. | F-DATA-001/002/003 |
| 5 | **Retention is a no-op** that reports success: it touches only shares and collections, never a document, and returns a hardcoded `legal_hold_protected: true`. `retention_days` is read nowhere. | F-DATA-004 |
| 6 | **The scoped extension token fails open** — `_check_bearer` returns early when the header is absent, so the token boundary does not exist. **DPAPI is still not wired** to key retrieval; it is referenced only by a status endpoint that self-reports `runtime_verified` from `sys.platform`. | F-SEC-001/002, F-EVID-001 |
| 7 | **The product cannot be installed on this machine.** `pip install -r requirements.lock.txt` fails (exit 1, 567 s): `pydantic_core` and `pillow` have no Python 3.14 support and only 3.14 is present. The built `frontend/dist` is **absent**, so a successful install would still serve no interface. | F-PKG-001/002 |
| 8 | **Mobile capture posts to a route that does not exist** (404), **auto-confirms its own pairing** without the required desktop approval, and still carries the pairing token in the URL. | F-MOB-001/002/003 |

Two genuinely positive findings deserve equal prominence:

- **SQLCipher works on Windows.** `sqlcipher3==0.7.0` has a cp314 Windows wheel and was
  **runtime-verified** in isolation: v4.22.0, no plaintext on disk, wrong key and absent
  key both rejected. A long-standing release gate is closed at library level.
- **The frontend is sound.** `npm ci`, `tsc --noEmit` and `vite build` all exit 0 from a
  clean copy, so the missing `dist/` is recoverable rather than fatal.

**Verdict: NO-GO** for Windows installation, office pilot and commercial production.
Core MVP functionality is **CONDITIONAL GO** once the P0 register is cleared and verified
on Windows. Full reasoning is in deliverable 06.

A caution on the completion numbers in §7: because the backend cannot be installed on
this host, **no capability is runtime-verified on the target platform at application
level**. The implementation percentages rest substantially on source inspection, and the
prior Linux "8 passed" result could not be reproduced and is not counted as Windows
evidence. The numbers describe code that exists; they are not evidence that it runs here.

---

## 2. Project context and authority

The approved PRD v0.9 defines **40 capability areas (C01–C40)** with explicit P0/P1/P2
priorities, **22 UX refinements (U01–U22)** and **15 owner decisions (DEC-01–15)**, staged
across the master roadmap **PH-00 → PH-14**. These are preserved unchanged by this audit;
no requirement was added, reinterpreted or removed.

Where documents disagreed, the conflict is recorded rather than resolved:

| Conflict | Record |
|---|---|
| Handover states `app/frontend/` ships a "bundled `dist/`" | `dist/` does not exist and is gitignored (F-PKG-001) |
| `install.ps1` states "no frontend build required" | Node and a build are mandatory (F-PKG-001) |
| Handover states Python 3.12; "Node only if rebuilding frontend" | Both are mandatory; only 3.14 is installed (F-PKG-002) |
| Handover lists DPAPI, extension handlers, companion profiles, mobile token, placeholder host paths as corrected in 12.05A/B | All reproducibly present (F-SEC-002, F-BRW-003/004, F-DESK-008, F-MOB-003, F-PKG-004) |
| `companion/__main__.py` docstring claims destination revalidation | No revalidation exists (F-DESK-006) |
| `admin/router.py` docstring claims temporary documents are shredded by retention | No document is examined (F-DATA-004) |

---

## 3. Repository state

| Property | Finding |
|---|---|
| Working directory | `d:\office\scaner` — **not a Git repository** (F-REPO-001) |
| History | Recovered intact from `SCANER-Repository.bundle`: "records a complete history", **35 commits**, `be90d5f` (PH-04.01) → `bc0dcf1` (handover) |
| Branch / HEAD | `master` / `bc0dcf1` — matches the handover exactly |
| Working-tree drift | **None.** `diff -rq --strip-trailing-cr` against HEAD is clean; the apparent whole-file differences are CRLF-vs-LF only |
| Owner changes | **None present, none made** |
| Completeness | Backend, frontend, extension, companion, packaging, docs, architecture, PRD, feasibility and screenshots all present |
| Missing from source | `frontend/dist` (F-PKG-001); `feasibility/tools` Tesseract binaries (excluded by design); `backend/.venv`, `node_modules` (expected) |
| **Governance gap** | The Git root is `app/` only. **No commit ever tracked `prd/`, `architecture/` or `feasibility/`** — the authoritative PRD and PH-03 architecture are unversioned loose files (F-REPO-002) |

Scale, which is itself evidence: backend 50 files / 6,567 lines; frontend 17 / 2,470;
**extension 349 lines total; companion 225 lines total**; packaging 130 lines. Domains H
and I are described in the PRD and roadmap as principal goals with ~24 and ~17 required
behaviours each; the implementations are too small to contain them, and inspection
confirms that they do not.

---

## 4. Architecture assessment

The intended design is sound and largely realised: a local-first modular monolith,
FastAPI + SQLAlchemy + Alembic (16 migrations), React/TS/Vite, module-per-domain with
routers and services, AES-256-GCM per-item data keys wrapped by a master key, immutable
originals with derivative provenance, and a reusable readiness/eligibility engine.

**§7's central question — do PDF, browser and desktop autofill share one verified-profile
eligibility architecture? Answer: no.**

- **PDF form filling:** consumes `_readiness` directly (`forms/router.py:250`). ✅
- **Browser autofill:** uses the same `extension_preview` eligibility path. ✅ *in design* —
  but unreachable, because the native host cannot authenticate (F-BRW-001).
- **Windows companion:** calls `GET /api/v1/profiles` and reads `profile["approved_fields"]`.
  It **never** touches the preview endpoint or `_readiness`. ❌ It would therefore fill from
  raw profile data with no verification, eligibility, expiry or supersession filtering —
  an architectural inconsistency *and* a DEC-09 violation (F-DESK-004).

Other structural findings: configuration is captured at import time via dataclass field
defaults (F-ARCH-001); the database engine is constructed on module import (F-ARCH-002);
extension tokens and pending previews live in process memory only (F-SEC-004); and
`aliases.json` is shipped twice but read by nothing, while the browser and desktop each
hardcode divergent alias maps (F-DOC-001).

Code quality is otherwise good: no `dangerouslySetInnerHTML` or `innerHTML` anywhere in
product code (**defect #12 genuinely resolved** — the two `innerHTML` hits are in local
synthetic test fixtures); upload controls are real (25 MB cap, magic-byte signatures,
50 MP pixel bound, 200-page cap, ZIP traversal and decompression-ratio guards); and the
production fail-closed check in `config.validate()` is correctly implemented.

---

## 5. Previously identified defect re-audit

Per §6, all 25 historical findings were reinspected rather than trusted.

| # | Historical defect | Status | Evidence |
|---|---|---|---|
| 1 | Missing migrations in distributions | **Resolved** | 16 versions present and committed |
| 2 | Linux absolute dependency paths | **Partially resolved** | Lock file clean; OCR root layout still Linux-only (F-OCR-001) |
| 3 | Invalid frontend rebuild commands | **Reproducibly present** | `install.ps1` claims no build needed; `dist` absent (F-PKG-001) |
| 4 | Migration / launcher data-directory inconsistency | **Reproducibly present** | F-PKG-003 |
| 5 | Placeholder native-host paths and extension IDs | **Reproducibly present** | Placeholders remain and are the file `install.ps1` registers (F-PKG-004) |
| 6 | DPAPI not connected to key retrieval | **Partially resolved** | Provider implemented; still never called by `get_master_key` (F-SEC-002) |
| 7 | Browser inline controls missing/incorrect handlers | **Partially resolved** | Handlers exist; two of four actions unrouted (F-BRW-003) |
| 8 | Profile search / document-instance selection unconnected | **Reproducibly present** | F-BRW-004, F-DESK-005 |
| 9 | Inline preview payload inconsistent with backend schema | **Reproducibly present** | F-BRW-002 |
| 10 | Native-host action routing mismatches | **Reproducibly present** | F-BRW-003 |
| 11 | Cached rather than live destination validation | **Resolved** | Server binds origin/tab/fingerprint; client re-detects before writing |
| 12 | Unsafe HTML rendering | **Resolved** | No `innerHTML` in product code |
| 13 | Companion empty profiles / invalid callback types | **Reproducibly present** | F-DESK-008 |
| 14 | Windows UIA object/dictionary mismatches | **Reproducibly present** | Reproduced at runtime (F-DESK-001) |
| 15 | Scanner discovery vs selected-device acquisition | **Reproducibly present** | F-SCAN-001/002 |
| 16 | Mobile frontend/backend API mismatch | **Reproducibly present** | F-MOB-001 |
| 17 | Mobile pairing token leakage | **Partially resolved** | Backend fixed; client still puts it in the URL (F-MOB-003) |
| 18 | Secure LAN transport not implemented | **Reproducibly present** | F-MOB-004 |
| 19 | Backups omitting the database / unrestorable | **Reproducibly present** | F-DATA-001/002/003 |
| 20 | Retention settings without document cleanup | **Reproducibly present** | F-DATA-004 |
| 21 | OCR batch timeout and resource handling | **Reproducibly present** | F-OCR-002 |
| 22 | Bangla searchable-PDF fidelity | **Unverifiable** | Environment-blocked (no Tesseract, no backend) |
| 23 | Missing full localization | **Reproducibly present** | F-UX-002 |
| 24 | Partial workspace UI workflows | **Reproducibly present** | F-UX-001/003/004 |
| 25 | Tests/fixtures missing from packages | **Resolved** | Tests and synthetic fixtures present |

**Resolved 5 · Partially resolved 4 · Reproducibly present 15 · Unverifiable 1.**

The pattern matters more than the count: the recurring failure is that a fix was applied
to **one side of an interface** (backend endpoint, provider class, server-side token
handling) while the **consumer** was left unchanged, and the accompanying test exercised
only the side that changed. `companion/tests/test_adapter.py` passes against
`SyntheticControl` and therefore cannot see the defect that makes the real companion
crash. Nothing in the test suite can observe the browser or desktop end-to-end paths.

---

## 6. Capability audit summary by domain

| Domain | State | Note |
|---|---|---|
| A Core foundation | **Mostly complete** | Auth/RBAC/sessions/CSRF/lock, 16 migrations, encrypted vault, background worker, EN/BN shell, themes. MFA absent (F-SEC-003) |
| B Smart scan | **Complete (source)** | Perspective/deskew/crop/threshold/quality, regions, batch, A4, immutable originals. Windows-unverified |
| C OCR | **Complete (source), environment-blocked** | Tesseract orchestration with ben+eng, boxes, confidence, raw preservation. No Tesseract installed |
| D Identity | **Complete (source)** | TD3 MRZ, check digits, explicit non-authenticity, human verification separation |
| E Profiles | **Complete (source)** | Real eligibility engine; verified alone never authorises reuse |
| F PDF productivity | **Mostly complete** | Merge/split/extract/rotate/compress/protect/redact/searchable. Bangla shaping partial; raster-only redaction |
| G Form mapping & PDF fill | **Complete (source)** | Versioned templates, AcroForm + flat overlay, preview/confirm, eligibility-gated |
| **H Browser autofill** | **DEFECTIVE — non-functional** | Four independent P0 breaks (F-BRW-001/002/003/004) |
| **I Windows autofill** | **DEFECTIVE — non-functional** | Crashes on first use; insertion mechanism has no caller; bypasses eligibility |
| J Cases & packages | **Complete (source)** | Checklist evidence, ordered manifest, ZIP/merged packages |
| K Templates & batch | **Partial** | Backend recipes/batch real; UI is hardcoded demonstration (F-UX-004); no rich layout |
| L Scanner | **Defective** | Discovery works; selected device 404s; BMP stored as `.png`; paper/duplex ignored; no progress/cancel. TWAIN honestly unimplemented |
| M Mobile capture | **Defective** | 404 upload, self-approved pairing, token in URL, no LAN transport, single page only |
| N Security & privacy | **Mixed** | Strong upload/ZIP/crypto/fail-closed work; token fails open, DPAPI unwired, **recovery absent** |
| O UI/UX | **Partial** | All 16 surfaces render real data — no blank placeholders — but Settings is read-only, Devices is status text, Templates/Batch are demos, ~⅓ of strings unlocalised |
| P Packaging | **Defective** | Cannot install; no UI shipped; data-dir divergence; placeholder host registration; no uninstall, build, checksums or license inventory |

Detail, per-capability states, verification states and evidence: **deliverable 02**.

---

## 7. Quantitative completion assessment

**Method.** Denominator = the approved C01–C40 inventory, each counted once (no
cross-domain double counting). Priority taken verbatim from PRD §5. Release scope = all
**P0** capabilities, per PRD §1 ("P0 includes the essential pilot scope"); **P1/P2 are
reported separately** as approved deferrals and do not inflate the in-scope score.
Weights P0=5, P1=3, P2=2, P3=1. Scores Complete=1.00, Partial=0.50, Missing/Defective=0.00.

### 7.1 Core functional MVP implementation — **78.6 %**

28 P0 capabilities × weight 5 = **denominator 140**

| State | Capabilities | Count | Weight×Score |
|---|---|---|---|
| Complete (1.00) | C02 C03 C04 C07 C09 C10 C11 C13 C16 C19 C20 C21 C23 C24 C26 C27 C29 C31 | 18 | 18 × 5.0 = **90.0** |
| Partial (0.50) | C01 C14 C18 C35 C36 C37 C39 C40 | 8 | 8 × 2.5 = **20.0** |
| Defective (0.00) | **C25** (browser autofill), **C34** (retention/backup) | 2 | **0.0** |

**110.0 ÷ 140 × 100 = 78.6 %**

### 7.2 Approved deferred capabilities (reported separately) — **25.7 %**

12 P1/P2 capabilities, weights: C05 3, C06 3, C08 3, C12 2, C15 3, C17 3, C22 3, C28 3,
C30 3, C32 3, C33 3, C38 3 = **denominator 35**

Partial (0.50): C06 C08 C15 C17 C30 C32 → 6 × 1.5 = 9.0 · Missing/Defective (0.00):
C05 C12 C22 C28 C33 C38 → 0.0 · **9.0 ÷ 35 × 100 = 25.7 %**

### 7.3 Overall approved product implementation — **68.0 %**

(110.0 + 9.0) ÷ (140 + 35) × 100 = **119.0 ÷ 175 × 100 = 68.0 %**

### 7.4 Component percentages

| # | Component | Denominator | Complete | Partial | Missing/Defective | Calculation | % |
|---|---|---|---|---|---|---|---|
| 3 | Frontend/UI | 16 workspace surfaces, equal weight | 8 | 6 | 2 | (8 + 3.0) ÷ 16 | **68.8 %** |
| 4 | Backend/API | 17 modules, equal weight | 12 | 3 | 2 | (12 + 1.5) ÷ 17 | **79.4 %** |
| 5 | Browser integration | 24 Domain H behaviours | 5 | 5 | 14 | (5 + 2.5) ÷ 24 | **31.3 %** |
| 6 | Windows companion | 17 Domain I behaviours | 4 | 2 | 11 | (4 + 1.0) ÷ 17 | **29.4 %** |
| 7 | Scanner + mobile | 25 Domain L+M behaviours | 8 | 4 | 13 | (8 + 2.0) ÷ 25 | **40.0 %** |
| 8 | Security implementation | 28 Domain N controls | 17 | 3 | 8 | (17 + 1.5) ÷ 28 | **66.1 %** |
| 9 | Runtime verification coverage | 40 capabilities | 0 | 2 | 38 | (0 + 1.0) ÷ 40 | **2.5 %** |
| 10 | Packaging & distribution | 18 Domain P items | 4 | 2 | 12 | (4 + 1.0) ÷ 18 | **27.8 %** |

Frontend surfaces — Complete: Dashboard, Scan Studio, OCR/Identity Studio, Document
Vault, Profiles, Cases, PDF Tools, Form Filling. Partial: Templates, Batch, Sharing,
Jobs, Audit, Settings. Defective/Missing: Mobile Capture, Devices.

Backend modules — Complete: documents, scan, ocr, extraction, identity, profiles, pdf,
cases, templates, jobs, audit, system. Partial: identity_access (no MFA), forms
(extension sub-API unauthenticatable), mobile. Defective: scanner, admin.

**Runtime verification (#9) is the number to read first.** The only runtime-verified
items on this host are the SQLCipher library and the frontend build — both components,
neither a capability. Browser and desktop autofill are counted as 0 for implementation
*and* 0 for verification: the only end-to-end execution attempted (the companion) crashed.

**Browser and desktop component scores of 31 % and 29 % must not be read as partial
function. Their end-to-end functional completion is 0 %.** Pieces exist; the paths do not run.

---

## 8. Critical findings and readiness

**65 findings: 22 P0 · 31 P1 · 12 P2 · 0 P3.** Full register: deliverable 03.

Groups: missing functionality 14 · broken functionality 16 · partial implementation 11 ·
security/privacy 12 · integration mismatch 4 · packaging/environment 8 ·
UX limitation 2 · performance 4 · technical debt 6 · documentation/evidence 5.
(Findings carry one primary group; totals exceed 65 where a finding spans two.)

Readiness verdict, by gate (full analysis in deliverable 06):

| Gate | Verdict |
|---|---|
| Core MVP functionality | **CONDITIONAL GO** — strong core, blocked by C25, C34 and install |
| Windows installation | **NO-GO** — cannot install; ships no interface |
| Office pilot (PH-13) | **NO-GO** — no recovery, no DEC-14 authorization, no device evidence |
| Commercial production (PH-14) | **NO-GO** — no distributable, no license inventory |

**Overall: NO-GO.** The single most serious finding is not a feature gap but
**F-DATA-001/002: an office could run SCANER, accumulate verified identity data, and
discover at the first incident that no backup can be restored** — with DPAPI's
current-user scope meaning a lost Windows profile destroys every document permanently.
That must be fixed before any data is entrusted to the system, ahead of all feature work.

Recommended next batch: **REC-02 (Environment Setup & Core Application Recovery)**, then
**REC-03 (Critical Security & Data Integrity)**. Sequence: deliverable 04.

---

## 9. Audit constraints observed

Independent audit only. No business logic modified, no interface redesigned, nothing
refactored, no file deleted, no user change overwritten, nothing pushed or deployed. No
real customer or identity documents used; no real visa portal accessed. No registry
change, no global software install, no extension loaded into the owner's browser, no
device setting altered. Project source is byte-identical to bundle HEAD. All test
artifacts live in the session scratchpad; the only new project content is
`audit/SCANER-REC-01/`. Blocked checks are recorded as blocked, never worked around.

**Implementation has not begun and will not begin until the Product Owner and Main
Architect approve the recovery roadmap.**
