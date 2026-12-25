# SCANER PH-02 — Final Feasibility Consolidation (PH-02.08)

## Batch verdicts

| Batch | Scope | Verdict | Key evidence |
|---|---|---|---|
| PH-02.01 | Environment & fixtures | PASS WITH LIMITATIONS | VM inventoried; office/scanner UNKNOWN; no OCR/Docker/GPU initially |
| PH-02.02 | Image processing | PASS WITH LIMITATIONS | Clean 4/4 IoU ≥0.995; blurred 0.949; cluttered 0.961; low-contrast/clipped abstain to manual |
| PH-02.03 | Local OCR | PASS WITH LIMITATIONS | Recommended config CER 0.0114, WER 0.0147, fields 68/69, ~0.78 s/page, ~217 MB RSS |
| PH-02.04 | Identity extraction | PASS WITH LIMITATIONS | MRZ parser unit tests 7/7; candidate extraction strong; resolution later corrected |
| PH-02.04A | Safe resolution correction | PASS WITH LIMITATIONS | Candidate 77/78; safe resolution 78/78; abstention 23/23; incorrect resolved 0 |
| PH-02.05 | PDF & forms | PASS WITH LIMITATIONS | 15/15 tests: A4, merge/split/reorder/rotate, searchable EN/BN/mixed, AcroForm, password, compression −62.6% |
| PH-02.06 | Browser autofill | PASS WITH LIMITATIONS | MV3 prototype; 15/15 synthetic-DOM tests; no real Chrome/Edge available |
| PH-02.07 | Devices/security/licensing | PASS WITH LIMITATIONS | Local-first feasible; devices/scanners research-only; permissive licensing |
| PH-02.08 | Consolidation | PASS WITH LIMITATIONS | Ready for PH-03 architecture design, subject to blockers below |

## Confirmed capabilities (runtime-tested, synthetic)

Document detection/crop/perspective/deskew with quality gates and manual
fallback; local Tesseract English/Bangla/mixed OCR with boxes/confidence;
TD3 MRZ parsing with all check digits and explicit failures; visual/MRZ
consistency checking; Bangla/English NID-like extraction with Bengali-digit
and leading-zero preservation; safe candidate/resolved separation with
abstention and autofill gating; image-to-A4 PDF, merge/split/reorder/
rotate/extract, basic compression, native/scanned/searchable PDF
(English/Bangla/mixed), editable extracted text, AcroForm discovery/filling,
authorized-password PDF handling; MV3 autofill mapping/preview/fill logic
including dynamic forms, ambiguous/manual mapping, React-controlled inputs,
existing-value protection, and sensitive-field blocking.

## Recommended technology stack

- **Frontend:** React + Vite SPA (local web UI served by the backend;
  PWA capture shell). Alternative: Next.js if a hosted cloud product is
  later approved — not needed for local-first MVP.
- **Backend:** Python + FastAPI local service (reuses OpenCV/Tesseract/PDF
  ecosystem proven in PH-02). Alternative: Node/NestJS would force OCR/PDF
  sidecars in Python anyway.
- **Database:** SQLite (WAL) local-first, encrypted (SQLCipher or
  field-level encryption); PostgreSQL only for optional cloud/multi-user.
- **Storage:** Encrypted local filesystem document store with per-document
  keys; S3-compatible object storage only for opt-in cloud.
- **OCR:** Tesseract 5.x workspace-bundled, `eng` for English-only,
  `ben+eng` default for Bangla/mixed, `--psm 6`, 300 dpi, word boxes and
  confidence retained. Alternatives (PaddleOCR/EasyOCR/cloud OCR) rejected
  for MVP: weight, licensing/privacy, offline requirements.
- **Image processing:** OpenCV classical pipeline from PH-02.02 with manual
  four-corner fallback; no ML model justified yet.
- **PDF:** pypdf + ReportLab (generation, forms, searchable layer, merge/
  split/rotate/encrypt). Alternative/complement: pikepdf/qpdf for repair and
  stronger encryption if PH-03 requires it. Avoid bundling Poppler (GPL).
- **Background processing:** In-process/SQLite-backed job queue for MVP
  (sequential OCR jobs, progress, retry); Redis + worker only for cloud scale.
- **Browser extension:** Manifest V3, `activeTab`/`scripting`/`storage`,
  per-site optional host permissions, preview-first fill, native-messaging
  or token-authenticated localhost companion communication.
- **Companion service:** Optional local agent for WIA/TWAIN (Windows) and
  SANE (Linux) scanner access; scan-to-folder fallback.

## Architecture: local-first, optional cloud

Local-first single-machine deployment: browser UI + extension ↔ localhost
FastAPI service ↔ SQLite + encrypted document store; OCR/PDF jobs run
locally and offline. Optional cloud later: same API hosted with PostgreSQL +
object storage + queue, client-side encryption for documents/profiles,
explicit per-document opt-in sync. No external AI API in either mode for MVP.

## Reusable experimental components vs production rewrite

Reusable as reference/seed code (with tests): MRZ parser and check digits,
safe resolution rules and field schema v2, OCR configuration and fixture
generators, image-detection pipeline parameters, PDF operations, extension
mapping/fill logic and safety gates, synthetic fixture suites as regression
tests. Production rewrite required: application structure, authentication,
encryption/key management, database schema/migrations, job queue, UI,
installer/updater with bundled native dependencies, extension packaging and
store compliance, audit logging, backup/restore, and all device/scanner
integration.

## Unresolved limitations and deployment blockers

1. Office hardware, scanner model/driver, and installation permissions are
   UNKNOWN — deployment compatibility is unproven.
2. No real-device validation: phone capture, physical scanner, real
   Chrome/Edge extension loading, and printed-document capture are untested.
3. Synthetic rendered fixtures only; real scans/photos, handwriting, stamps,
   seals, small print, and damaged documents will degrade OCR/extraction.
4. Low-contrast/clipped detection, table-layout OCR, MRZ filler OCR, and
   visual 0/O ambiguity require manual/review paths permanently.
5. XFA forms and signed-PDF validation/preservation are unsupported.
6. Bangla PDF text generation shaping (ReportLab) needs production checking;
   searchable-layer extraction was verified, visual shaping was not.
7. Native-dependency bundling is mandatory (libgif incident); installer and
   update signing are unbuilt.
8. Security controls are specified, not implemented or penetration-tested.

## MVP priorities

1. Local service + encrypted store + user auth + audit log.
2. Capture/upload → crop/deskew → OCR → candidate extraction → human
   verification → resolved profile (PH-02.04A rules enforced).
3. PDF toolkit: image-to-A4, merge/split/reorder/rotate, searchable PDF,
   AcroForm fill, password handling.
4. Extension autofill with per-site permission and preview (verified
   profiles only).
5. Installer with bundled Tesseract/OpenCV/PDF stack and smoke tests.
6. Real-hardware validation sprint (office PC, scanner, phone, Chrome/Edge)
   before any production threshold is claimed.

Deferred to module development: cloud sync/multi-user, XFA, signature
validation, handwriting OCR, ML document detection, TWAIN depth beyond the
companion spike, mobile native apps, payments/licensing enforcement.

## Readiness for PH-03

**Ready for PH-03 architecture design** with the blockers above carried as
explicit design inputs. PH-03 must not finalize deployment architecture
until office hardware/scanner facts are supplied and a real-device
validation batch is scheduled. No production application was initialized in
PH-02 and architecture is not finalized without Main Architect approval.

## Overall PH-02 verdict

**PASS WITH LIMITATIONS** — feasibility is established for a local-first
SCANER MVP on synthetic evidence; production readiness is not established.
