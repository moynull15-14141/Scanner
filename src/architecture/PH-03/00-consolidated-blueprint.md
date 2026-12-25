# SCANER PH-03 — Consolidated Software Architecture & Development Blueprint

Status: Proposed for Main Architect review. No production repository was
initialized, no production dependency installed, and no feature implemented
in PH-03. PH-02 is accepted with limitations; those limitations are carried
forward in §12. Office hardware verification is a deployment gate, not a
blocker for this design.

Architect-directed baseline: React + TypeScript + Vite; Python + FastAPI;
SQLAlchemy + Alembic; local SQLite; encrypted document storage; OpenCV;
Tesseract; pypdf; ReportLab; PDF.js; persistent SQLite-backed job queue;
TypeScript Manifest V3 extension. Local-first modular monolith. PostgreSQL,
cloud, and multi-user infrastructure are future expansion paths only.

Note on the master PRD: no PRD document was present in the workspace or
memory available to the Implementation Agent. Modules below are derived from
the PH-02 accepted scope and the PH-03 assignment entities. A PRD
traceability reconciliation is the first PH-04.01 task; module names may be
renamed to PRD terminology without changing boundaries.

## 1. System context

One office machine (initially) runs: the SCANER local service (FastAPI +
job worker, one process group), the web UI served by that service on
localhost, encrypted SQLite + encrypted document store on local disk, and
bundled native tools (Tesseract, OpenCV). The browser extension talks to the
service through a native-messaging host. A phone may pair for capture over
the local network. A scanner companion is deferred until hardware is known.
No component requires internet access for core workflows; no external AI API
is used.

Trust boundaries: (a) browser UI/extension = untrusted client, all
authorization server-side; (b) documents = untrusted input, parsed with
resource limits; (c) localhost network = not automatically trusted, every
request authenticated and origin/host validated; (d) local disk = encrypted
at rest, keys in OS key store.

## 2. Monorepo and package boundaries

See `01-repository-tree.md`. Rules:

- `apps/web` (React/TS/Vite) and `apps/extension` (TS MV3) depend only on
  `packages/contracts` (generated API types + shared enums) and
  `packages/ui` (web only). They never import backend code.
- `services/api` (FastAPI) is a modular monolith: `modules/<name>` packages
  with `domain/`, `application/`, `infrastructure/`, `api/` layers.
  Cross-module calls go through application service interfaces or domain
  events; no module imports another module's infrastructure or ORM models.
- `packages/contracts` is generated from the FastAPI OpenAPI schema plus
  hand-written shared enums; generation is a CI step, output is committed.
- Native binaries (Tesseract + language data + shared libraries) live under
  `vendor/native/<platform>` at packaging time, never committed as loose
  system dependencies; versions pinned in `vendor/native/manifest.json`.
- Dependency direction: apps → contracts; api modules → shared kernel
  (`core`) → nothing; infrastructure implements domain ports. Enforced by
  import-linter (Python) and ESLint boundaries (TypeScript) in CI.

## 3. Core modules and implementation sequence

| # | Module | Responsibility | Depends on |
|---|---|---|---|
| 1 | core/platform | config, logging, errors, IDs, clock, crypto ports | — |
| 2 | identity-access | users, roles, permissions, sessions, pairing tokens | core |
| 3 | profiles | person profiles, verified field values, verification workflow | identity-access |
| 4 | documents | document store, versions, metadata, retention, deletion | core, identity-access |
| 5 | capture | upload, mobile pairing/capture intake, scan-to-folder intake | documents |
| 6 | image-processing | detection, crop, perspective, deskew, enhancement, quality gates | documents, jobs |
| 7 | ocr | Tesseract execution, language config, word boxes/confidence | documents, jobs |
| 8 | extraction | field candidates, MRZ parser, consistency checks, safe resolution | ocr, profiles |
| 9 | pdf-tools | A4 generation, merge/split/reorder/rotate, searchable PDF, AcroForm, passwords | documents, jobs |
| 10 | cases | case files grouping documents/profiles/tasks/status | profiles, documents |
| 11 | templates | document/form templates, field mapping templates | profiles, pdf-tools |
| 12 | autofill | extension API, site mappings, preview/fill sessions, audit | profiles, identity-access |
| 13 | jobs | persistent queue, worker, retries, progress events | core |
| 14 | audit | append-only audit records and queries | core |
| 15 | backup | encrypted backup/restore, retention enforcement | documents, core |
| 16 | settings | workspace settings, retention policy, device registry | identity-access |

Sequence: platform + identity-access + jobs skeleton first (runnable
foundation), then documents, profiles, capture, image-processing, ocr,
extraction, pdf-tools, cases, templates, autofill, backup/settings hardening.
Each module ships integrated (API + UI + tests) before the next begins.

## 4. Data design

See `02-entity-relationship-design.md`. Principles: UUID primary keys;
created/updated timestamps (UTC); soft-delete only where retention policy
requires it, otherwise crypto-shredding; identifiers stored as strings
(leading zeros preserved); candidate and resolved field values in separate
tables; every sensitive read/write audited; Alembic migrations are the only
schema-change path, applied at startup after backup snapshot, with
downgrade scripts tested in CI. SQLite WAL mode; single-writer discipline
through the service; PostgreSQL-compatible types via SQLAlchemy (no
SQLite-only types in domain models) to keep the future path open.

## 5. API, errors, jobs, frontend communication

See `03-api-module-contracts.md`. REST/JSON under `/api/v1`, OpenAPI as the
contract source; RFC 9457 problem+json errors with stable machine codes;
cursor pagination; idempotency keys on mutating job-creating endpoints;
Server-Sent Events for job progress (localhost-friendly, no WebSocket
requirement); optimistic concurrency via `version` fields on profiles/cases.
Long work (OCR, PDF, image processing, backup) always runs as persistent
jobs: `queued → running → succeeded/failed/cancelled`, heartbeat, bounded
retries with backoff, crash recovery requeues stale `running` jobs, and
per-job resource limits. The web UI never calls native tools directly.

## 6. Application shell and workflows

Shell: left navigation (Dashboard, Cases, Profiles, Documents, Capture,
PDF Tools, Templates, Jobs, Audit, Settings), top bar (workspace, user,
lock, job indicator), main workspace with list/detail split views. Bengali/
English UI toggle with complete string catalogues (no mixed-language
screens). PDF.js viewer embedded for document preview with candidate-region
overlays.

Principal workflows:
1. Capture/import → quality gate → crop/deskew (manual corners if needed)
   → OCR job → extraction candidates → human verification → resolved
   profile fields.
2. Case work: create case → attach profiles/documents → checklist/status →
   generate/fill documents from templates → export PDF.
3. PDF tools: select documents/pages → operation → job → versioned output
   document (originals never mutated).
4. Autofill: user opens site → extension requests profile via native
   messaging → preview in extension → explicit confirm → fill → audit event
   (origin + field keys, never values).
5. Admin: users/roles, retention policy, backup/restore, audit review,
   device pairing management.

## 7. Security design

- **Authentication:** local accounts, Argon2id password hashing, session
  cookies (HttpOnly, SameSite=Strict) for the web UI, short idle timeout,
  lock screen, rate-limited login, optional OS-keychain-backed unlock token.
  First-run admin creation; no default credentials.
- **Encryption:** SQLCipher for the SQLite database is preferred, subject to
  a PH-04.01 packaging-compatibility spike (Windows wheel/bundling). If
  SQLCipher packaging fails, the fallback is field-level AES-256-GCM
  encryption of sensitive columns plus encrypted document files — **never a
  plaintext production fallback**. Document files are always encrypted
  individually (AES-256-GCM, per-document data key wrapped by a master key).
- **Key management:** master key generated on first run, stored in the OS
  key store (Windows DPAPI/Credential Manager, Linux Secret Service,
  macOS Keychain); recovery key shown once for offline safekeeping;
  key rotation re-wraps data keys; keys never logged or stored beside data.
- **Authorization:** role-based permissions (admin, operator, viewer) plus
  per-object checks in application services; extension and pairing tokens
  are scoped, expiring, and revocable.
- **Retention/deletion:** per-class retention policy, scheduled enforcement
  job, secure deletion by destroying per-document keys (crypto-shredding)
  plus file overwrite where the filesystem allows, deletion audited.
- **Backup/restore:** encrypted backup archive (database + document store +
  manifest + checksums) with a backup key derived from a user passphrase or
  the recovery key; restore into a clean directory, verify checksums and
  schema version, then swap; restore drills in release gates.
- **Untrusted input:** PDF/image parser resource limits (size, pages,
  pixels, time), decompression-bomb guards, no document script/macro
  execution, filename sanitization, content-type sniffing.

## 8. Localhost and extension communication

Service binds to `127.0.0.1` only by default (LAN binding only for paired
mobile capture, explicit opt-in). Every request: Host header allow-list
(`127.0.0.1`, `localhost`, configured name) to defeat DNS rebinding; Origin
check on mutating requests; CSRF token (double-submit) for cookie-authenticated
mutations; CORS denied except the extension origin via native messaging.
Production extension integration uses **native messaging**: a small signed
host binary registered per browser, length-prefixed JSON, extension ID
allow-list, requests proxied to the service with a scoped token; the
extension holds no profile data at rest and requests values only after user
action + site permission + preview. Localhost HTTP from the extension is a
development-only fallback, disabled in production builds.

## 9. Candidate/resolved separation and verification (PH-02.04A preserved)

Extraction produces `field_candidates` (source, raw text, normalized value,
alternatives, region, confidence, validation) and a separate
`resolved_fields` record. Conflicting, invalid-checksum, or
century-ambiguous values resolve to null with alternatives and a review
status; they can never become accepted automatically. Machine validation is
stored separately from human verification (`verified_by`, `verified_at`,
method). Critical identity fields are autofill-eligible only when
human-verified in the profile; the autofill API enforces this server-side
and returns blocked reasons for the preview UI. Profile verification is an
explicit user action per field (or per reviewed batch with per-field
records), never implied by extraction confidence.

## 10. Mobile capture, pairing, scanner, Windows packaging

Mobile capture (deferred device validation): PWA capture page served by the
service; pairing by QR code containing a one-time, short-lived token plus
service fingerprint; paired device gets a scoped upload-only token; uploads
land in capture intake with quality gates. LAN exposure is opt-in, TLS with
a locally generated certificate pinned during pairing where feasible.
Scanner integration stays deferred: scan-to-folder intake is the MVP path;
WIA/TWAIN/SANE companion is a later module behind the capture intake port,
gated on office hardware facts. Windows packaging: signed installer
(MSI/NSIS decision in PH-04 packaging batch) bundling Python runtime,
service, web UI build, Tesseract + language data + all native libraries,
native-messaging host registration, and a post-install smoke test (OCR one
synthetic page, parse one MRZ, generate one PDF, verify encryption at rest).
Auto-update with signed packages; data directory separate from install
directory; uninstall leaves data unless the user explicitly deletes it.

## 11. Testing, acceptance, licensing, release gates

Test strategy: unit tests per module domain; contract tests from OpenAPI;
integration tests with synthetic fixtures (PH-02 fixture suites become
regression corpora); extension tests in a real Chrome/Edge once available
(jsdom until then, labelled as such); migration up/down tests; backup/
restore drill tests; security tests (authz matrix, CSRF/origin/host checks,
token scope, encryption-at-rest verification); performance smoke on
reference hardware. Module acceptance: integrated API+UI, tests green,
audit events emitted, error codes documented, no plaintext sensitive data in
logs/fixtures, licence scan clean. Licensing controls: pinned lockfiles,
allow-list licence policy (permissive + OFL fonts), automated licence scan
in CI, third-party notices generated at packaging, GPL components (e.g.
Poppler) blocked from the bundle. Release gates: all module acceptance
criteria, installer smoke test on clean Windows VM, restore drill, security
checklist sign-off, office hardware verification for deployment claims,
Main Architect approval.

## 12. Carried-forward limitations

Office hardware/scanner unknown (deployment gate); synthetic-fixture
evidence only; no real-device validation yet; low-contrast/clipped
detection, table OCR, MRZ filler, and 0/O ambiguity need manual/review
paths; XFA and signed-PDF handling unsupported; Bangla PDF shaping to be
verified in production rendering; native bundling mandatory; security
controls designed, not yet implemented or penetration-tested.

## 13. PH-04 plan

See `05-ph04-batch-plan.md`: runnable foundation first, then one integrated
module at a time, each batch stopping for acceptance.
