# 03 — SCANER REC-03 Backup, Restore & Key Recovery Evidence

**Mission:** SCANER-REC-03 §4 (Production-Grade Backup & Restore), §5 (Encryption &
Windows Key Management)
**Branch:** `recovery/REC-03` · **Baseline:** `8cae0a5`
**Environment:** Windows 10 Pro 19045, Python 3.12.13, SQLCipher 4.22.0 community,
not elevated
**Workspaces used:** disposable synthetic directories only. No owner workspace was
read or written at any point.

---

## 1. What a backup now contains

`src/app/backend/src/scaner/modules/admin/backup.py` — format `scaner-backup/2`.

| Member | Contents | Protection |
|---|---|---|
| `manifest.json` | entry list, storage keys, sizes, SHA-256 of each member, recorded plaintext hashes, schema revision, app version | signed |
| `manifest.sig` | HMAC-SHA256 over the manifest bytes | key derived from the owner passphrase |
| `recovery.json` | master key and SQLCipher database key, each wrapped with AES-256-GCM under a scrypt-derived KEK | `n=2^15, r=8, p=1`; passphrase ≥ 12 chars |
| `db/scaner.db` | consistent snapshot of the live database | SQLCipher, taken with the SQLite online backup API, not a file copy |
| `vault/<canonical storage key>` | every encrypted object and version | already AES-256-GCM; keys in canonical POSIX form |

**No plaintext key, recovery secret or sensitive metadata is written to the archive.**
The archive carries no DPAPI blob and no key file — asserted by the drill, step 4:

```
archive carries no key storage; DPAPI key files deleted
(['source-workspace\master-key.dpapi']); key resolution FAIL-CLOSED: RuntimeError
```

The destination must lie outside the data directory it protects (F-DATA-005);
`create_backup()` resolves the path and refuses otherwise.

---

## 2. Verification separates integrity from coverage

`verify_backup()` reports two distinct facts, because conflating them is how the
previous implementation became tautological (F-DATA-003):

- `verified` — every member hashes to its signed manifest entry, and the manifest
  signature itself validates.
- `complete` — every database record that should have an object in the archive has
  one. Orphaned database rows are listed in `incomplete_entries`, not reported as
  integrity failures.

`problems` carries the specific reason for any failure.

### Negative paths proved by test

`src/app/backend/tests/test_backup_restore.py` — **18 passed**.

| Scenario | Result |
|---|---|
| Corrupted ciphertext in a vault member | detected |
| Modified manifest | detected (signature) |
| Missing object | detected |
| Missing database | detected |
| Unsafe archive entry (zip slip) | rejected |
| Wrong recovery passphrase | rejected |
| Truncated archive | rejected |
| Destination inside the vault | refused |
| Passphrase under 12 characters | refused |
| Restore of a failed archive | refused, nothing unpacked |
| Restore into the active workspace | refused |
| Restore preview | writes nothing |
| Restore into an isolated directory | ciphertext decrypts to the original bytes under the recovered key |
| Restore revokes sessions and integration tokens | measured counts; active workspace unaffected |

> A successful manifest check alone is not a successful restore. The isolated-restore
> test decrypts restored ciphertext and compares plaintext hashes; the drill below
> starts the restored application and authenticates against it.

---

## 3. The restore workflow

`restore_backup()` implements the sequence the brief requires:

1. **Select** — archive path supplied by the caller.
2. **Verify integrity** — a failed archive is never unpacked.
3. **Inspect contents** — `inspect_backup()` summarises without extracting.
4. **Preview destination** — `confirm=False` returns what *would* happen and writes
   nothing.
5. **Explicit confirmation** — `confirm=True` is required.
6. **Restore into an isolated directory** — the target must be empty, must not be the
   active data directory and must not be inside it. Every member name is re-validated
   through `storage_keys.resolve()`, so a crafted name cannot escape.
7. **Validate the restored application** — the drill starts it and reads documents back.

**The active workspace is never overwritten automatically.** `active_workspace_modified`
is reported as `false` and the refusal is tested.

---

## 4. Owner-controlled recovery that does not depend on DPAPI

`recover_keys(archive, passphrase)` unwraps both keys from `recovery.json` using only
the owner's passphrase. It does not consult DPAPI, the Windows account, or anything on
the original machine.

Measured, drill step 5:

```
wrong passphrase refused; master key (32 bytes) and database key recovered
from the archive, independent of DPAPI
```

### Documented recovery procedure

1. Copy the archive to the recovery machine.
2. `POST /api/v1/admin/backup/verify` with the archive path and passphrase; require
   `verified: true`.
3. `POST /api/v1/admin/backup/inspect` and read the entry list.
4. `POST /api/v1/admin/backup/restore` with `confirm: false` and read the preview.
5. Repeat with `confirm: true` and an **empty** target directory outside the active
   data directory.
6. Set `SCANER_DATA_DIR` to the target, `SCANER_DB_KEY` to the recovered database key
   and `SCANER_MASTER_KEY_B64` to the recovered master key.
7. Start the application and authenticate. Everyone must sign in again: the restore
   clears sessions and integration tokens (F-SEC-008).

---

## 5. Mandatory Windows recovery drill — all nine steps

Script: `audit/SCANER-REC-03/recovery_drill.py`
Raw output: `audit/SCANER-REC-03/evidence/recovery-drill-run.txt`
Command:

```
./src/app/backend/.venv/Scripts/python.exe \
    audit/SCANER-REC-03/recovery_drill.py --i-understand-this-is-synthetic
```

Without the flag the drill refuses to run. It creates, encrypts, backs up and restores
whole workspaces, so it must never be pointed at real records.

| # | Step | Result | Measured outcome |
|---|---|---|---|
| 1 | Populated synthetic **encrypted** workspace | PASS | 2 documents, 1 profile, 1 template, 1 integration token; SQLCipher key from the environment, master key provisioned through **real DPAPI** into `master-key.dpapi` |
| 2 | Generate a backup | PASS | `drill.scanerbak`, 509 758 bytes, 2 entries, `verified=True`, `complete=True`, destination outside the vault |
| 3 | Restore into a fresh isolated directory | PASS | preview wrote nothing; the active workspace was refused as a target; 2 entries restored; database restored |
| 4 | Simulate loss of DPAPI key storage | PASS | archive proved to carry no key storage; DPAPI key file deleted; key resolution **failed closed** (`RuntimeError`) rather than minting a new key |
| 5 | Recover with the approved mechanism | PASS | wrong passphrase refused; 32-byte master key and the database key recovered from the archive alone |
| 6 | Start the restored application | PASS | healthy on port 8772 **using recovered keys only** |
| 7 | Authenticate and retrieve documents | PASS | authenticated; 2 documents listed; the original version's bytes retrieved by exact version id |
| 8 | Compare hashes, fields, versions, mappings, provenance | PASS | bytes identical; version records identical; `/integrity` `all_match`; 2 profile fields identical; form mappings identical; 9 audit records restored, 2 of them provenance for the compared document |
| 9 | Restored sessions and tokens grant no unintended access | PASS | anonymous refused; pre-backup session cookie refused (`auth.unauthenticated`); pre-backup integration token refused (`integration.token_invalid`); rows cleared on restore `{'sessions': 2, 'integration_tokens': 1, 'pending_fills': 0}` |

**9/9 steps passed.**

### Step 9 found a P0 defect

On its first run, step 9 **failed**: a session cookie captured before the backup
returned HTTP 200 with full document data against the restored workspace. The backup
copies `sessions`, `integration_tokens` and `pending_fills` like any other table.

Registered as **F-SEC-008** and fixed: `REVOKED_ON_RESTORE` and
`_revoke_restored_credentials()` clear those tables **in the restored database only**,
report per-table counts, and raise rather than continue if the restored database cannot
be opened. Regression test
`test_restore_revokes_sessions_and_integration_tokens` also asserts that the active
workspace keeps its own session.

---

## 6. Windows key management (§5)

Evidence: `audit/SCANER-REC-03/evidence/dpapi-key-management.json`

```json
{
  "process_1_provision": "uvF2CHubSBCG...",
  "key_file_written": true,
  "key_file_bytes": 296,
  "process_2_retrieve": "uvF2CHubSBCG...",
  "same_key_across_processes": true,
  "raw_key_present_in_file": false,
  "blob_larger_than_key": true,
  "provider_status_probed": {
    "provider": "windows_dpapi", "available": true,
    "stored_key_present": true, "state": "runtime_verified",
    "runtime_verified": true, "probe_performed": true,
    "detail": "DPAPI protect/unprotect round-trip succeeded in this process."
  },
  "key_management_status": {
    "provider_order": ["environment", "os_keystore", "synthetic_dev"],
    "active_provider": "os_keystore", "master_key_resolved": true,
    "state": "runtime_verified"
  }
}
```

This tests **actual key protection and retrieval**, not the presence of
Windows-specific source code:

- a key was provisioned through `CryptProtectData` in one process;
- the **identical** key was retrieved through `CryptUnprotectData` in a **separate**
  process;
- the 296-byte stored blob **does not contain the raw 32-byte key**;
- `runtime_verified` is set only after a real round-trip in that call.

### Provider precedence

`core/crypto.py` `PROVIDER_ORDER = ("environment", "os_keystore", "synthetic_dev")`

1. `SCANER_MASTER_KEY_B64` — the controlled alternative, always honoured first, used
   for recovery and for CI.
2. Windows DPAPI (`master-key.dpapi`, current-user scope).
3. A synthetic development key file — only when
   `SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1`, never in production.

### Silent key regeneration is prevented

`resolve_master_key(settings, allow_create=None)` defaults `allow_create` to
`not workspace_has_encrypted_data`. When the workspace already holds encrypted
objects and no provider can supply a key, it raises rather than generating one, because
a new key would make existing documents permanently unreadable. Proved by drill step 4.

*Limitation, stated plainly:* `_workspace_has_encrypted_data()` scans `vault`,
`quick-tools`, `ocr` and `scan-pending` for `*.enc`. It cannot detect encrypted
**column** values, because reading them would require the very key that is missing.

### SQLCipher is asserted, not assumed

`db/sqlcipher.py` `assert_encrypted()` checks `PRAGMA cipher_version`, proves the
schema is readable under the key, and runs `PRAGMA cipher_integrity_check`.
`db/session.py` applies it on first connect. Measured:

```
correct key -> {'cipher_version': '4.22.0 community', 'keyed': True, 'integrity_check': 'ok'}
wrong key   -> SqlCipherError; leaks key? False
               "Verifying the database key failed: DatabaseError: file is not a database"
```

Migration with no key configured is refused outright
(`evidence/migrations.txt` §2) — there is no silent plaintext fallback.

### Key disclosure containment (F-SEC-006)

`PRAGMA key = ?` is **not supported** by the driver — tested directly:
`sqlcipher3.dbapi2.OperationalError: near "?": syntax error`. The `x'HEX'` raw-key
form would change key derivation and orphan every existing passphrase-keyed database.
The key must therefore remain in the statement text, so it is **contained** instead:

- every keyed statement lives in `db/sqlcipher.py` (`escape`, `apply_key`, `connect`);
- `guard()` converts any driver exception into a key-free error;
- `scrub()` removes the key and any `PRAGMA ... key = '...'` text from messages;
- SQLAlchemy `echo` is off.

---

## 7. Limitations and what was *not* verified

| Item | Status |
|---|---|
| Persistence across a **genuine Windows restart** | **NOT PERFORMED.** Rebooting the owner's PC was not authorised. Verified instead across separate OS processes (above) and across a full application restart (`evidence/restart-persistence.txt`: 5/5 sampled documents decrypt and match their recorded hash after `launcher.py restart`). The reboot step remains owner-pending. |
| Physical / secure erasure of deleted bytes | **NOT CLAIMED.** See `modules/admin/retention.py PHYSICAL_ERASURE_LIMITS`. |
| Historical backups | Retention does not reach into archives already written. An archive written before a deletion still holds the data. |
| DPAPI scope | Current-user. Loss of the Windows profile still destroys the DPAPI copy — which is precisely why the passphrase recovery path exists and is drilled. |
| Key escrow to a second party | Not implemented; out of scope. |
