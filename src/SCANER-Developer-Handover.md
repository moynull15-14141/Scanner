# SCANER Developer Handover

Date: 2026-12-25. Current commit: `bc0dcf1` (handover docs on top of d651b65) (master, clean tree, no remote,
never pushed/deployed). Previous: 6fdfa57 (12.05A), 2fadd24 (12.05).

## Structure
- `app/backend/` FastAPI source, Alembic `migrations/` (16 versions), tests/
- `app/frontend/` React+TS+Vite source + bundled `dist/`
- `app/extension/` MV3 extension, native-host/, test-site/ (multistep.html)
- `app/companion/` Windows UIA companion, Quick Insert, `__main__.py`
- `app/packaging/` launcher.py, windows/install.ps1
- `app/docs/` traceability, capability matrix, outstanding work, PH-12 audit,
  Windows owner guide, evidence matrix
- `app/screenshots/` 01-57 runtime evidence
- `architecture/PH-03/` blueprint, ERD, contracts, ADRs, batch plan
- `feasibility/` PH-02 experiments, synthetic fixtures, results (tools/ excluded:
  workspace-local Tesseract binaries, reinstall per guide)
- `prd/` approved PRD v0.9 + PH-01.04 acceptance

## Architecture / shared services
Local-first modular monolith. Modules: identity_access, documents (encrypted
vault), scan, ocr, extraction, identity (MRZ/NID safe resolution), profiles
(readiness/eligibility `_readiness` reused by forms/templates/cases/overlay),
pdf, forms (extension binding), cases, templates/batch, admin/sharing/
collection, scanner, mobile, system, jobs, audit. Candidate vs resolved vs
human-verified separation; verified-only autofill; immutable originals;
AES-256-GCM vault; SQLCipher production fail-closed; scoped extension tokens.

## Capability status
Implemented+synthetic-verified: auth/RBAC/vault, scan studio, OCR/extraction/
MRZ-NID, profiles, PDF tools/redaction/forms incl. flat overlay, cases/
packages, templates/batch, admin/sharing/collection, jobs/audit/settings,
dashboard/grouped UI light/dark/system, mobile pairing locally, synthetic scanner.
Partial: Bangla searchable-PDF shaping, component EN/BN labels, OCR batch
concurrency tuning, deep canvas polish, recipient workflow UI.
Source-only/unverified: Windows installer execution, DPAPI runtime, desktop
Chrome/Edge extension+native host, UIA companion+shortcut, WIA hardware,
real-phone LAN, SQLCipher on Windows, upgrade/uninstall preservation.
Missing: TWAIN (explicitly unimplemented), secure LAN transport completion,
DEC-14 office authorization/IP/privacy, real-document validation.

## Known defects PH-12.05 -> 12.05B (fixed unless noted)
12.05 zip omitted migrations, lockfile had absolute Linux path, guide filename
errors, extension handlers missing, innerHTML interpolation, WIA 501 stub,
keystore NotImplemented, companion empty profiles, mobile token in URL path,
installer required missing npm sources, inline panel buttons not created,
background auto-confirm risk. All corrected in 12.05A/12.05B with behavior
tests. Remaining: no genuine Windows/device runtime evidence for any of these.

## Windows setup
Python 3.12, Node only if rebuilding frontend. Extract zip;
`py -m venv app\backend\.venv`; pip install -r requirements.lock.txt;
pip install pywin32 comtypes (Windows-only); install Tesseract with Bengali,
set SCANER_TESSERACT_BIN; set SCANER_DATA_DIR explicitly (same for migrations
and launcher); production: SCANER_ENV=production + SCANER_DB_KEY +
SCANER_MASTER_KEY_B64 or DPAPI provider; alembic upgrade head;
`py app\packaging\launcher.py start`; http://127.0.0.1:8765.
Synthetic dev only: SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1.
Extension: load unpacked in Chrome and Edge separately, register native host
per extension/native-host/README.md with each browser's extension ID.

## Tests
`cd app\backend; .venv\Scripts\python -m pytest -q tests\test_ph1205b.py tests\test_extension.py tests\test_scanner.py tests\test_mobile.py`
Last observed (Linux, 2026-12-25): 8 passed. Frontend: `npm run build` clean.
Full suite is long/OCR-heavy; run focused suites per module.

## Gates / next order
1. Genuine Windows install + DPAPI + SQLCipher + upgrade preservation.
2. Chrome/Edge extension + native host on synthetic forms.
3. Companion UIA/shortcut in Notepad/synthetic forms; scanner hardware (record
   make/model); real-phone secure LAN or keep disabled.
4. PH-12.06: security regression, backup restore, retention, OCR performance,
   Bangla fidelity, final QA/RC.
5. PH-13 office pilot only after DEC-14 written authorization/IP/privacy.
Secret scan: no real credentials found; only clearly-labelled synthetic test
password in tests. No customer data included.
