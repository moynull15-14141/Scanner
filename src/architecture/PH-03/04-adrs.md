# SCANER Architectural Decision Records (PH-03, proposed)

- **ADR-001 Local-first modular monolith.** One FastAPI service + SQLite +
  encrypted local store; PostgreSQL/cloud deferred. Rationale: office
  privacy, offline operation, PH-02 evidence, operational simplicity.
- **ADR-002 React + TypeScript + Vite SPA/PWA** served by the local service;
  PDF.js for viewing. No SSR framework needed locally.
- **ADR-003 SQLAlchemy + Alembic**, PostgreSQL-compatible models, WAL mode,
  migration-after-backup startup policy.
- **ADR-004 Encryption at rest.** SQLCipher preferred subject to PH-04.01
  packaging spike; fallback field-level AES-256-GCM + per-document file
  encryption. No plaintext production fallback, ever.
- **ADR-005 OS-backed key management.** Master key in DPAPI/Credential
  Manager/Secret Service/Keychain; recovery key for backup/restore;
  per-document data keys for crypto-shredding.
- **ADR-006 Candidate/resolved separation** (PH-02.04A) as a domain
  invariant; human verification distinct from machine validation;
  unverified critical fields never autofill-eligible, enforced server-side.
- **ADR-007 Persistent SQLite-backed job queue** with heartbeat, bounded
  retries, crash recovery, SSE progress. No Redis in MVP.
- **ADR-008 Native messaging for the extension** in production; per-site
  permission, preview-first, single-use preview tokens, no values at rest
  in the extension, no auto-submit, sensitive fields blocked.
- **ADR-009 Localhost hardening.** Loopback bind, Host allow-list, Origin
  checks, CSRF tokens, DNS-rebinding defence; LAN only for opt-in paired
  capture with scoped tokens.
- **ADR-010 Bundled native dependencies.** Tesseract/Leptonica/libgif and
  peers pinned and bundled with checksums; installer smoke tests; system
  libraries never assumed (PH-02 libgif incident).
- **ADR-011 Scanner deferred behind capture port.** Scan-to-folder MVP;
  WIA/TWAIN/SANE companion only after office hardware verification.
- **ADR-012 Licensing allow-list.** Permissive + OFL only in the shipped
  bundle; GPL components (Poppler) excluded; CI licence scan + generated
  third-party notices.
- **ADR-013 Audit without sensitive values.** Append-only, hash-chained
  audit records containing actions/IDs/origins, never document text or
  identity values.
- **ADR-014 Originals immutable.** Every transformation creates a new
  encrypted document version with provenance; retention/deletion acts on
  versions and keys, audited.
