# 02 — SCANER REC-03 Security Findings Resolution Register

**Branch:** `recovery/REC-03` · **Baseline:** `8cae0a5`
**Scope:** the 14 findings the roadmap assigned to REC-03, plus the findings REC-03
itself discovered.

For every finding: exact changed files, implementation evidence, tests, final status.

| ID | Sev | Capability | Final status |
|---|---|---|---|
| F-DATA-007 | P0 | C31/C34 | **RESOLVED** |
| F-DATA-001 | P0 | C34 | **RESOLVED** |
| F-DATA-002 | P0 | C34 | **RESOLVED** |
| F-DATA-003 | P0 | C34 | **RESOLVED** |
| F-DATA-004 | P0 | C34 | **RESOLVED** |
| F-DATA-005 | P2 | C34 | **RESOLVED** |
| F-DATA-006 | P2 | C34 | **RESOLVED** |
| F-SEC-001 | P0 | C36 | **RESOLVED** |
| F-SEC-002 | P0 | C36 | **RESOLVED** |
| F-SEC-003 | P1 | C35 | **RESOLVED** |
| F-SEC-004 | P1 | C36 | **RESOLVED** |
| F-SEC-005 | P1 | C31 | **RESOLVED** |
| F-SEC-006 | P2 | C36 | **RESOLVED** |
| F-EVID-001 | P1 | C36 | **RESOLVED** |
| F-SEC-007 | P0 | C26/C27 | **RESOLVED** (new, found in REC-03) |
| F-SEC-008 | P0 | C34/C36 | **RESOLVED** (new, found by the §4 drill) |
| F-BRW-001 | P0 | C25 | **PARTIALLY ADDRESSED** — auth boundary resolved; browser runtime remains REC-05 |
| F-TEST-005 | P1 | C36 | **OPEN** (mitigated, not fixed) — new, REC-05 |
| F-API-001 | P2 | C07/C21 | **OPEN** — new, REC-05 |
| F-API-002 | P2 | C31 | **OPEN** — new, REC-05 |
| F-API-003 | P3 | C26 | **OPEN** — new, REC-07 |

16 findings resolved. 5 registered and carried forward with their batch assignment.

---

## F-DATA-007 (P0) — `storage_key` stored a platform-specific path

**Required:** a canonical platform-independent relative key format, safe migration of
existing Windows and POSIX keys, preserved ciphertext/IDs/versions/provenance,
rejection of unsafe paths, consistent resolution across vault, backup, restore and
retention.
*"Do not merely normalize the ZIP manifest to make the failing test pass."*

**Changed files**

- `src/app/backend/src/scaner/core/storage_keys.py` (new, 165 lines)
- `src/app/backend/migrations/versions/a1b2c3d4e5f6_canonical_storage_keys.py` (new)
- `src/app/backend/src/scaner/modules/documents/service.py` (modified)
- `src/app/backend/src/scaner/modules/ocr/router.py` (modified)

**Implementation.** One canonical format: forward slashes, relative, NFC-normalised.
`normalize`, `is_canonical`, `from_path`, `resolve`, `archive_name`,
`key_from_archive_name`. `UnsafeStorageKey` is raised for absolute paths, drive
letters, UNC paths, `.`/`..`, blank segments, NUL bytes, Windows reserved device names
and keys over 300 characters. `resolve()` re-validates containment, which is also what
makes zip-slip impossible on restore. `_store_encrypted` derives keys through
`from_path(path, settings.data_dir)`; `read_version_bytes` and `_shred` resolve
through `resolve()`.

**Migration.** Rewrites 7 `(table, column)` pairs across `document_versions`,
`ocr_results`, `extraction_results` and `identity_results`. It carries an inline
fallback normaliser so it runs even when `scaner` is not importable. Rows it cannot
convert are **left untouched and reported**, never rewritten blindly.

**Evidence — proved on real populated data, not on a normalised manifest.**
`evidence/migrations.txt` §4: a copy of the REC-02 workspace was reconstructed at
revision `25ea77d00143` with its keys in the Windows backslash form the legacy code
wrote. After `alembic upgrade head` (exit 0):

```
storage keys rewritten: 7 changed, 0 skipped
document_versions: 5 keys, 0 with backslashes
POST-MIGRATION PROOF: 5 objects decrypt under the recorded key and
match their recorded plaintext hash, 0 failed
```

**Tests.** `tests/test_ph1203.py` (backup/manifest cross-check), `tests/test_backup_restore.py`
(unsafe entry rejection), the full suite 93 passed.

---

## F-DATA-001 / 002 / 003 / 005 (P0, P0, P0, P2) — backup and restore

Full detail, including the nine-step drill, is in deliverable **03**. In summary:

**Changed files**

- `src/app/backend/src/scaner/modules/admin/backup.py` (new, 743 lines)
- `src/app/backend/src/scaner/modules/admin/router.py` (modified — `/backup/archive`,
  `/backup/verify`, `/backup/inspect`, `/backup/restore`)
- `src/app/backend/src/scaner/db/sqlcipher.py` (new — `connect`, used by the snapshot
  and the revocation step)

**F-DATA-001.** Archive `scaner-backup/2` carries a consistent SQLCipher snapshot
taken with the SQLite **online backup API** (not a file copy), every encrypted vault
object and version, the signed manifest, and `recovery.json` holding the master key and
database key each wrapped with AES-256-GCM under a scrypt-derived KEK
(`n=2^15, r=8, p=1`, passphrase ≥ 12 chars). No plaintext key or recovery secret is
written. The archive provably carries no DPAPI blob (drill step 4).

**F-DATA-002.** `restore_backup()` — verify, inspect, preview, explicit confirm,
isolated target, zip-slip re-validation. The active workspace is refused as a target.

**F-DATA-003.** `verify_backup()` hashes every member against the HMAC-signed manifest
and cross-checks the manifest against the database, separating `verified` (integrity)
from `complete` (coverage). Corrupted ciphertext, modified manifests, missing objects,
missing databases, unsafe entries, wrong passphrases and truncation are all detected.

**F-DATA-005.** `create_backup()` resolves the destination and refuses any path inside
the data directory it protects.

**Tests.** `tests/test_backup_restore.py` — 18 passed.
**Runtime.** `evidence/recovery-drill-run.txt` — 9/9.

---

## F-DATA-004 (P0) and F-DATA-006 (P2) — retention and lifecycle

**Changed files**

- `src/app/backend/src/scaner/modules/admin/retention.py` (new, 212 lines)
- `src/app/backend/src/scaner/modules/admin/router.py` (modified — `RetentionBody`
  with `dry_run=True` by default)
- `src/app/backend/src/scaner/modules/jobs/worker.py` (modified — `maybe_sweep`)

**Implementation.** `run_retention(db, workspace_id, actor, dry_run=True)` applies
configured periods and `RETENTION_CLASSES` multipliers (`standard` 1.0, `extended`
3.0, `short` 0.25, `permanent` None), honours legal holds, treats derivatives
consistently with their parents, and returns counts **derived from the work actually
performed** — the previous endpoint returned a hardcoded `legal_hold_protected: true`.
Dry-run is the default and destroys nothing. Audit records carry actual actions,
protected items, failures and skips.
`sweep_expired_temporary(db)` is called from the worker every
`SWEEP_INTERVAL_SECONDS = 300`, so temporary-document and pending-output expiry is
genuinely scheduled rather than lazy-on-access.

**Tests.** `tests/test_security_hardening.py` was an F-TEST-003-pattern test — it
asserted the hardcoded constant. Rewritten to use a **real held document** and a **real
expired document**: the dry run destroys nothing, the applied run protects the held one
and removes the other. Retention tests run only against disposable synthetic
workspaces.

**Limitations stated, not claimed away.** `PHYSICAL_ERASURE_LIMITS` documents that
SSD wear-levelling, copy-on-write filesystems, shadow copies and historical backups
mean **physical deletion is not guaranteed**. No such guarantee is made anywhere.

---

## F-SEC-001 (P0) — scoped token check failed open

**Changed files:** `modules/forms/router.py`, `modules/integration/tokens.py` (new),
`modules/integration/router.py` (new).

The old `_check_bearer` returned early when the header was absent. It now resolves
through `tokens.authenticate()`, which fails closed on every rejection path and
re-checks membership, role and account status per request. See deliverable **04** §2.

**Tests.** `tests/test_extension.py` was rewritten — it previously proved the endpoint
worked **with no token at all**. It now asserts 401 without a token, success with one,
and immediate revocation. `tests/test_rec03_security.py` covers each rejection path.

---

## F-SEC-002 (P0) — DPAPI not connected to key retrieval

**Changed files:** `src/app/backend/src/scaner/core/crypto.py`.

`_dpapi_protect` / `_dpapi_unprotect` added; `OSKeystoreProvider` wired into a
documented `PROVIDER_ORDER`; `resolve_master_key()` fails closed and refuses to mint a
key over a workspace that already holds encrypted data.

**Evidence.** `evidence/dpapi-key-management.json` — provisioned in one process,
identical key retrieved in a **separate** process, raw key absent from the 296-byte
blob, `probe_performed: true`. This tests actual key protection and retrieval, not the
presence of Windows-specific source code. Drill step 4 proves the fail-closed path.

---

## F-SEC-003 (P1) — MFA absent

**Changed files:** `modules/identity_access/mfa.py` (new, 295 lines),
`modules/identity_access/router.py`, `db/models.py`, migration `b2c3d4e5f6a7`.

Implemented, not deferred, and the approved PRD was not weakened. RFC 6238 TOTP on the
**standard library alone** — no new dependency, no paid service. Secure enrolment
(secret sealed under the master key), verification with same-step replay refusal,
10 hashed recovery codes, reset, lockout after `MAX_FAILED_ATTEMPTS = 8`.
`require_permission` raises `auth.mfa_required` until the session satisfies the factor,
so an authenticated-but-unverified session is authorised for nothing except completing
MFA. Endpoints: `/mfa/status`, `/mfa/enroll`, `/mfa/confirm`, `/mfa/verify`,
`/mfa/reset`.

**Tests.** `tests/test_rec03_security.py` — enrolment, gating, replay refusal (the
test asserts `mfa.code_already_used` explicitly, then advances one step), recovery
codes, reset.

---

## F-SEC-004 (P1) — tokens and previews were process memory only

**Changed files:** migration `b2c3d4e5f6a7`, `db/models.py`,
`modules/integration/tokens.py`, `modules/integration/contract.py`,
`modules/forms/router.py`.

`integration_tokens` stores a SHA-256 hash, explicit scopes, expiry and revocation;
`pending_fills` persists single-use preview bindings with a 120-second TTL. Both
survive restart. Confirmation consumption is atomic (conditional UPDATE on
`consumed_at`), so replay is refused.

---

## F-SEC-005 (P1) — SQLCipher opening never asserted

**Changed files:** `db/sqlcipher.py` (new), `db/session.py`.

`assert_encrypted()` checks `PRAGMA cipher_version`, proves readability under the key,
and runs `PRAGMA cipher_integrity_check`; applied on first connect. Measured: correct
key → `{'cipher_version': '4.22.0 community', 'keyed': True, 'integrity_check': 'ok'}`;
wrong key → `SqlCipherError`. Migration with no key is refused outright
(`evidence/migrations.txt` §2) — no silent plaintext fallback.

---

## F-SEC-006 (P2) — database key interpolated into SQL text

**Changed files:** `db/sqlcipher.py` (new), `db/session.py`,
`modules/admin/backup.py`.

`PRAGMA key = ?` is **not supported**: tested directly, the driver raises
`OperationalError: near "?": syntax error`. The `x'HEX'` raw-key form would change key
derivation and orphan every existing passphrase-keyed database. The key therefore stays
in statement text and is **contained**: all keyed statements live in one module,
`guard()` strips the statement from exceptions, `scrub()` redacts the key and any
`PRAGMA ... key = '...'` text, `echo` is off.

*Correction made during the batch:* `source.execute("PRAGMA key = ?", (db_key,))` had
been written into `backup.py` before the behaviour was tested; it was replaced with
`cipher.apply_key`.

**Verified:** a wrong-key failure reports `file is not a database` with the key absent
from the message — *leaks key? False*.

---

## F-EVID-001 (P1) — the product self-reported verification it had not performed

**Changed files:** `modules/system/router.py`, `core/crypto.py`.

`STATE_VOCABULARY` defines nine distinct states — Implemented, Source-only, Test
verified, Runtime verified, Partial, Environment-blocked, Failed, Not operational,
Not applicable — and `system_info(request, probe=False)` reports **measured** sqlcipher,
key-management, MFA and token state. `OSKeystoreProvider.status(probe=True)` sets
`runtime_verified` only after a real DPAPI round-trip in that call, replacing the
previous `sys.platform == "win32"` self-assertion.

---

## F-SEC-007 (P0, new) — legally binding consent fields were filled

Found by answering the Architect's §7 question with a measurement rather than a reading.
Full evidence in deliverable **04** §5. Changed files:
`modules/forms/field_policy.py` (new), `modules/forms/router.py`,
`tests/test_forms.py`, `audit/SCANER-REC-03/verify_core_workflow.py`.

---

## F-SEC-008 (P0, new) — a restored backup handed out live sessions and tokens

Found by the §4 drill, step 9, which failed on its first run. Full evidence in
deliverable **03** §5. Changed files: `modules/admin/backup.py`
(`REVOKED_ON_RESTORE`, `_revoke_restored_credentials`), `db/sqlcipher.py`
(`connect`), `tests/test_backup_restore.py`.

---

## Findings registered and carried forward

| ID | Why it is not closed here |
|---|---|
| F-BRW-001 | The authentication boundary is resolved; the browser runtime is explicitly out of REC-03 scope and has no runtime evidence. Stays REC-05; C25 keeps 0.00. |
| F-TEST-005 | Test modules share one `SCANER_DATA_DIR`, so state leaks between modules and runs. Mitigated where it broke REC-03 work (MFA tests clear their rows; `test_admin_sharing.py` selects its own collection by id). The shared directory is unchanged. REC-05. |
| F-API-001 | `Job.result_json` is not exposed over HTTP, so a client cannot obtain a job's exact artefact id. Worked around **explicitly** in the verification script (`result_for_job` filters on `job_id` and errors on anything but one match), not hidden. REC-05. |
| F-API-002 | `/documents/{id}/download` silently ignores `version_id`; only `/preview` honours it. This produced a false immutability failure while strengthening the script. REC-05. |
| F-API-003 | No `GET /forms/templates/{id}`. REC-07. |

---

## F-TEST-003 pattern — tests that enforced defective behaviour

REC-03 §10 required inspecting the suite for tests that enforce defective behaviour,
inspect source strings instead of execution, or mock away the failing interface. Four
instances were found and **strengthened — none deleted, skipped or weakened**:

| File | What it did | What it does now |
|---|---|---|
| `tests/test_forms.py` | asserted a **consent** field gets filled | asserts the mapping is refused, and reads the PDF back to prove consent is unset |
| `tests/test_extension.py` | proved the endpoint worked **with no token** | asserts 401 without a token, success with one, immediate revocation |
| `tests/test_security_hardening.py` | asserted a hardcoded `legal_hold_protected: true` | real held document + real expired document; dry run destroys nothing |
| `tests/test_admin_sharing.py` | order-dependent `queue[0]` from a shared data directory | selects its own collection by id |

Suite size went from 48 to **93 passing tests**.
