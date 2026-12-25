# SCANER API & Module Contracts (PH-03)

Base: `/api/v1`, JSON, OpenAPI-generated contracts in `packages/contracts`.
Auth: session cookie (web) or scoped bearer token (paired device, native
host). Mutations require CSRF token when cookie-authenticated, Host/Origin
validation always. Errors: RFC 9457 `application/problem+json` with stable
`code` (e.g. `profile.field_unverified`, `document.retention_hold`,
`job.not_cancellable`), human `title/detail` localized bn/en, `request_id`.
Pagination: cursor-based. Concurrency: `If-Match` with resource `version`
on profile/case updates. Idempotency-Key required on job-creating POSTs.

## Endpoint groups (contract sketch)

- **Auth/users:** `POST /auth/login|logout|lock`, `GET /auth/me`,
  `POST /users`, `PATCH /users/{id}`, role assignment (admin only).
- **Profiles:** CRUD `/profiles`; `GET/PUT /profiles/{id}/fields`;
  `POST /profiles/{id}/fields/{key}/verify` (explicit human verification);
  `GET /profiles/{id}/resolved-fields` (candidates + resolved + eligibility).
- **Documents:** `POST /documents` (upload), `GET /documents` (filter by
  profile/case/type/status), `GET /documents/{id}/versions`,
  `GET /documents/{id}/versions/{v}/content` (authorized, audited, range
  support for PDF.js), `DELETE /documents/{id}` (retention-aware).
- **Capture:** `POST /capture/pairing` (create QR token),
  `POST /capture/devices/{id}/upload` (scoped token),
  `GET /capture/inbox`, accept/reject intake items.
- **Processing jobs:** `POST /documents/{id}/jobs` with
  `{type: image_process|ocr|extract|pdf_op, params}` → `202 {job_id}`;
  `GET /jobs/{id}`, `POST /jobs/{id}/cancel`, `GET /jobs/events` (SSE).
- **Extraction review:** `GET /documents/{id}/extraction` (runs, candidates,
  resolved, checks); `POST /extraction/{run}/resolve` (human picks/edits a
  value → creates verification record; never edits candidates).
- **PDF tools:** `POST /pdf/operations` (merge/split/reorder/rotate/
  searchable/acroform_fill/encrypt) → job → new document version;
  `GET /pdf/forms/{document_id}/fields` (AcroForm discovery).
- **Cases:** CRUD `/cases`, link/unlink profiles/documents, status
  transitions with audit.
- **Templates:** CRUD `/templates`, template field mapping, render/fill job.
- **Autofill (native host only):** `POST /autofill/preview`
  `{origin, field_descriptors}` → mapping + proposed values + blocked
  reasons (unverified critical, sensitive field, existing value);
  `POST /autofill/confirm` `{preview_id}` → values released for fill +
  audit event. Preview tokens are single-use, short-lived, bound to origin
  and user session. Server enforces verified-only critical fields.
- **Audit/settings/backup:** `GET /audit` (admin, filtered),
  `GET/PUT /settings`, `POST /backup`, `POST /backup/restore` (admin,
  confirm + audit), `GET /health` (unauthenticated, minimal), `GET
  /system/info` (versions, storage, native tool status; authenticated).

## Module contract rules

Each module exposes an application service interface (Python protocol) and
domain events (`DocumentImported`, `ExtractionCompleted`,
`FieldVerified`, `JobFailed`, …). Modules never share ORM models; read
models are assembled in application services. Jobs reference entities by ID
only. All sensitive value access passes through profiles/extraction
services that enforce verification/eligibility and write audit records.
