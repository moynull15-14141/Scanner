# SCANER Entity Relationship Design (PH-03)

Conventions: UUID PKs; `created_at`/`updated_at` UTC; identifiers as strings;
sensitive value columns encrypted (SQLCipher database and/or field-level
AES-256-GCM — see blueprint §7); Alembic-only migrations.

```mermaid
erDiagram
  users ||--o{ user_roles : has
  roles ||--o{ user_roles : grants
  roles ||--o{ role_permissions : has
  permissions ||--o{ role_permissions : in
  users ||--o{ sessions : owns
  users ||--o{ paired_devices : pairs
  profiles ||--o{ profile_fields : has
  profiles ||--o{ documents : "attached to"
  documents ||--o{ document_versions : has
  documents ||--o{ extraction_runs : processed_by
  extraction_runs ||--o{ field_candidates : produces
  profiles ||--o{ resolved_fields : has
  field_candidates }o--o{ resolved_fields : "evidence for"
  resolved_fields ||--o{ verifications : verified_by
  cases ||--o{ case_profiles : includes
  profiles ||--o{ case_profiles : in
  cases ||--o{ case_documents : includes
  documents ||--o{ case_documents : in
  templates ||--o{ template_fields : defines
  jobs ||--o{ job_events : emits
  users ||--o{ audit_records : actor
  documents ||--o{ retention_events : subject
```

## Entities

- **users**: id, username (unique), display_name, password_hash (Argon2id),
  status, last_login_at, failed_login_count, locked_until.
- **roles / permissions / user_roles / role_permissions**: RBAC; seeded
  roles admin/operator/viewer; permissions as stable strings
  (`documents.read`, `profiles.verify`, `autofill.fill`, `admin.users`, …).
- **sessions**: id, user_id, token_hash, created/expires/last_seen, ip/ua
  summary; revocable.
- **paired_devices**: id, user_id, name, token_hash, scope
  (capture_upload), paired_at, expires_at, revoked_at, fingerprint.
- **profiles**: id, display_name, status, notes_encrypted, version
  (optimistic concurrency), created_by.
- **profile_fields**: id, profile_id, field_key (e.g. `person.full_name`),
  value_encrypted, value_type, source (manual/extraction/import),
  human_verified (bool), verified_by, verified_at. Unique
  (profile_id, field_key) for current value; history in
  **profile_field_history**.
- **documents**: id, profile_id (nullable), title, document_type, status,
  current_version_id, retention_class, created_by, source
  (upload/capture/scan_folder/generated).
- **document_versions**: id, document_id, version_no, storage_key,
  sha256_plaintext, size_bytes, mime_type, page_count, encryption_key_id,
  created_by, derived_from_version_id, operation (original/crop/ocr_pdf/
  merge/…). Originals immutable; every transformation is a new version.
- **extraction_runs**: id, document_version_id, engine versions/config
  (tesseract version, language, psm), status, started/finished, job_id.
- **field_candidates**: id, extraction_run_id, field_key, source
  (visual_ocr/mrz_parser/manual), raw_text_encrypted,
  normalized_value_encrypted, alternatives_json_encrypted, region_json,
  region_status, confidence, validation_json, review_status.
- **resolved_fields**: id, profile_id, field_key, normalized_value_encrypted
  (nullable), review_status (accepted/needs_review/missing/conflict/
  invalid/ambiguous), machine_validation_json, resolution_basis,
  human_verified, autofill_eligible (derived, stored for query with
  recomputation on verification change). Unique (profile_id, field_key).
- **resolved_field_candidates**: link table preserving evidence.
- **verifications**: id, resolved_field_id/profile_field_id, verified_by,
  verified_at, method (visual_check/manual_entry/batch_review), note.
- **cases**: id, title, status, priority, due_at, assigned_to, version.
- **case_profiles / case_documents**: link tables with role/added_by.
- **templates**: id, name, kind (pdf_form/document/mapping), file_version_id,
  status; **template_fields**: template_id, field_key, target_name,
  required, transform rules.
- **site_mappings** (autofill): id, origin_pattern, field_map_json,
  created_by, last_used_at. Stores mapping only, never profile values.
- **jobs**: id, type, payload_json (IDs only, no sensitive values), status,
  priority, attempts, max_attempts, run_after, heartbeat_at, progress,
  error_code, created_by, idempotency_key (unique).
- **job_events**: id, job_id, event, detail_json, at.
- **audit_records**: id, actor_user_id (nullable for system), action,
  object_type, object_id, origin (ui/extension/api/system), metadata_json
  (no identity values/document text), at. Append-only: no update/delete
  grants in application code; hash-chained (`prev_hash`, `record_hash`).
- **retention_events**: id, document_id, policy, action
  (scheduled/deleted/crypto_shredded), at, actor.
- **backups**: id, created_at, location, size, checksum, schema_version,
  verified_at.
- **settings**: key, value_json, updated_by/at (retention policy, language,
  capture options; no secrets).

## Migration strategy

Alembic revisions reviewed like code; startup applies pending migrations
only after an automatic pre-migration encrypted backup snapshot; each
revision ships upgrade + downgrade with CI round-trip tests on a seeded
database; destructive changes use expand→migrate→contract across releases;
schema version recorded in `backups` and audit. SQLite-specific features
avoided in models to preserve the PostgreSQL path.
