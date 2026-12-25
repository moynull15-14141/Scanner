# SCANER PH-04 Implementation Batch Plan (proposed, one module at a time)

Each batch: integrated API + UI + tests, acceptance criteria met, stop for
Main Architect acceptance before the next. No batch expands scope silently.

- **PH-04.01 Runnable foundation.** Monorepo init, PRD traceability
  reconciliation, FastAPI + React shell, config/logging/errors, SQLite +
  Alembic, SQLCipher packaging spike (decision gate for ADR-004), auth
  (admin bootstrap, login/lock), job queue skeleton + SSE, CI (lint,
  typecheck, tests, licence scan, import boundaries), health/system info.
  Acceptance: clean checkout runs locally; login works; a demo job runs
  end-to-end; encryption-at-rest verified; no plaintext fallback.
- **PH-04.02 Documents & encrypted store.** Upload, versions, PDF.js
  viewing, metadata, retention classes, secure deletion, audit events.
- **PH-04.03 Profiles & verification.** Profile CRUD, fields, explicit
  verification workflow, field history, bn/en UI completeness.
- **PH-04.04 Capture intake.** Upload inbox, scan-to-folder watcher,
  quality gates, manual crop corners; mobile pairing design spike only
  (device validation deferred).
- **PH-04.05 Image processing + OCR jobs.** OpenCV pipeline, Tesseract
  bundled native stack, word boxes/confidence, job progress/cancel/retry.
- **PH-04.06 Extraction & review.** Candidates, MRZ parser, consistency
  checks, safe resolution, review UI with region overlays, verification
  from review. PH-02 fixture suites as regression corpora.
- **PH-04.07 PDF tools.** A4 generation, merge/split/reorder/rotate,
  searchable PDF, AcroForm discovery/fill, authorized passwords, versioned
  outputs. XFA/signed limitations surfaced in UI.
- **PH-04.08 Cases & templates.** Case workspace, linking, status,
  template management and document generation/filling.
- **PH-04.09 Extension + native messaging.** TypeScript MV3 extension,
  native host, preview/confirm protocol, site mappings, real Chrome/Edge
  testing on synthetic sites; verified-only enforcement proven by tests.
- **PH-04.10 Backup/restore, settings, hardening.** Encrypted backup,
  restore drill, retention enforcement, security checklist, authz/CSRF/
  origin test suite, performance smoke.
- **PH-04.11 Windows packaging.** Signed installer with bundled native
  dependencies, native-host registration, smoke tests on clean Windows VM,
  update/uninstall behaviour. Office hardware verification gate before any
  deployment claim; scanner companion only if hardware facts arrive.

Release gates after PH-04.11: module acceptance all green, restore drill,
security sign-off, licence notices generated, office hardware verification,
Main Architect approval.
