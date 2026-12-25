# -*- coding: utf-8 -*-
"""Build the REC-03 gap register from the accepted REC-02 register.

Every existing finding ID and column is preserved. Two REC-03 columns are
appended, and the findings REC-03 discovered are added with new IDs.
"""
import csv, io

SRC = "audit/SCANER-REC-02/05-SCANER-Master-Gap-Register-v2.csv"
DST = "audit/SCANER-REC-03/06-SCANER-Master-Gap-Register-v3.csv"

R = "RESOLVED in REC-03"
RESOLVED = {
 "F-SEC-001": (R, "modules/forms/router.py _check_bearer(db, request, session, "
   "scope) now resolves the token through modules/integration/tokens.py "
   "authenticate(), which fails closed on a missing, unknown, expired, revoked "
   "or wrong-scope token and re-checks workspace membership, role and account "
   "status on every request. tests/test_extension.py asserts 401 without a "
   "token; tests/test_rec03_security.py covers each rejection path."),
 "F-SEC-002": (R, "core/crypto.py gained _dpapi_protect/_dpapi_unprotect, a "
   "documented PROVIDER_ORDER (environment, os_keystore, synthetic_dev) and "
   "resolve_master_key(), which refuses to mint a key over a workspace that "
   "already holds encrypted data. evidence/dpapi-key-management.json records a "
   "measured provision in one process and retrieval of the identical key in a "
   "second, with the raw key absent from the 296-byte stored blob."),
 "F-SEC-003": (R, "modules/identity_access/mfa.py implements RFC 6238 TOTP on "
   "the standard library alone: enrolment, confirmation, verification with "
   "same-step replay refusal, hashed recovery codes, reset and lockout after "
   "8 failures. require_permission() raises auth.mfa_required until the "
   "session satisfies the factor. Migration b2c3d4e5f6a7 adds user_mfa and "
   "sessions.mfa_satisfied. Not deferred and the PRD was not weakened."),
 "F-SEC-004": (R, "Migration b2c3d4e5f6a7 adds integration_tokens (hashed "
   "token, explicit scopes, expiry, revocation) and pending_fills. "
   "modules/integration/contract.py consumes a pending fill with an atomic "
   "conditional UPDATE on consumed_at, so a replayed confirmation is refused."),
 "F-SEC-005": (R, "db/sqlcipher.py assert_encrypted() checks PRAGMA "
   "cipher_version, proves readability under the key and runs PRAGMA "
   "cipher_integrity_check; db/session.py applies it on first connect. "
   "Measured: cipher_version 4.22.0 community, keyed True, integrity ok; a "
   "wrong key raises SqlCipherError. evidence/migrations.txt section 2 shows "
   "migration refused outright when no key is configured."),
 "F-SEC-006": (R, "The key must stay in the statement text (PRAGMA key = ? is "
   "a syntax error in sqlcipher3 and the x'HEX' form would change key "
   "derivation and orphan existing databases). It is therefore contained: "
   "db/sqlcipher.py escape(), scrub(), guard() and connect() keep every keyed "
   "statement in one module and strip the key from exceptions; engine echo is "
   "off. Verified: a wrong-key failure reports 'file is not a database' with "
   "the key absent from the message."),
 "F-DATA-001": (R, "modules/admin/backup.py writes manifest.json, an "
   "HMAC-SHA256 manifest.sig, recovery.json (scrypt-derived KEK wrapping the "
   "master key and database key under AES-256-GCM), db/scaner.db and the "
   "vault objects. No plaintext key or recovery secret is stored. "
   "tests/test_backup_restore.py asserts the database and wrapped keys are "
   "present; the drill recovers both keys from the archive alone."),
 "F-DATA-002": (R, "restore_backup() verifies first, previews without "
   "writing, refuses a non-empty or active target, re-validates every member "
   "name through storage_keys.resolve (zip-slip), then restores into an "
   "isolated directory. evidence/recovery-drill-run.txt steps 3, 6 and 7 start "
   "the restored application and retrieve its documents."),
 "F-DATA-003": (R, "verify_backup() hashes every archive member against the "
   "signed manifest, cross-checks the manifest against the database, and "
   "separates verified (integrity) from complete (coverage) with explicit "
   "problems and incomplete_entries lists. tests/test_backup_restore.py proves "
   "detection of corrupted ciphertext, a modified manifest, a missing object, "
   "a missing database, an unsafe entry, a wrong passphrase and truncation."),
 "F-DATA-004": (R, "modules/admin/retention.py run_retention() applies "
   "configured periods and retention classes, honours legal holds, and returns "
   "counts derived from the work actually performed. Dry-run is the default "
   "and destroys nothing. tests/test_security_hardening.py now proves it with "
   "a real held document and a real expired one instead of asserting a "
   "hardcoded constant."),
 "F-DATA-005": (R, "create_backup() resolves the destination and refuses any "
   "path inside the data directory it is protecting. "
   "tests/test_backup_restore.py test_backup_refuses_destination_inside_the_"
   "vault; the drill writes to a backups directory outside both workspaces."),
 "F-DATA-006": (R, "modules/admin/retention.py sweep_expired_temporary() is "
   "called from jobs/worker.py maybe_sweep() every 300 seconds, so "
   "temporary-document and pending-output expiry is actually scheduled."),
 "F-EVID-001": (R, "modules/system/router.py defines STATE_VOCABULARY with "
   "nine distinct states and reports measured results; "
   "OSKeystoreProvider.status(probe=True) sets runtime_verified only after an "
   "actual DPAPI round-trip in that call, replacing the previous "
   "sys.platform == 'win32' self-assertion."),
 "F-DATA-007": (R, "core/storage_keys.py defines one canonical POSIX key "
   "format and rejects absolute paths, drive letters, UNC paths, traversal, "
   "blank segments, NUL, Windows reserved names and over-long keys. Migration "
   "a1b2c3d4e5f6 rewrites seven (table, column) pairs and leaves "
   "unconvertible rows untouched and reported. Proven on real populated data: "
   "evidence/migrations.txt section 4 shows 5/5 backslash keys rewritten and "
   "5 objects still decrypting to their recorded hash, 0 failed. The ZIP "
   "manifest was not normalised to make the test pass."),
}

PARTIAL = {
 "F-BRW-001": ("PARTIALLY ADDRESSED in REC-03; remains REC-05",
   "The authentication boundary this finding names is built: the native host "
   "and extension can now authenticate with a scoped token and no cookie, and "
   "CSRF remains in force on session-authenticated routes. The browser runtime "
   "itself is out of REC-03 scope and has no runtime evidence, so the finding "
   "stays open against REC-05 and C25 keeps a score of 0.00."),
}

NEW = [
 {"Finding ID": "F-SEC-007", "Capability ID": "C26/C27", "Domain": "G Form filling",
  "Severity": "P0", "Group": "Policy violation",
  "Finding": "Legally binding consent fields were mapped and filled automatically",
  "Expected behaviour": "Consent, declarations and legally binding acceptance are never proposed or filled automatically, in any surface",
  "Actual behaviour": "The REC-02-era block pattern was re-matched empirically: password|otp|captcha|signature|pin does not match consent, consent_given, declaration, i_agree or accept_terms, so all of them were FILLED. The REC-02 verification script mapped consent to consent_given and asserted only that notes was blocked, so a consent checkbox was proposed, filled, and the run still reported PASS.",
  "Source evidence": "app/backend/src/scaner/modules/forms/router.py BLOCKED pattern (pre-REC-03); audit/SCANER-REC-02/verify_core_workflow.py consent mapping",
  "Impact": "The product could place a legally binding acceptance on a form on the subject's behalf without a human act. This is the single most serious policy violation found in any batch.",
  "Root cause": "The block list was a short regex of field-name fragments with no category model, and the verification script asserted the wrong thing, concealing it.",
  "Recommended correction": "A shared, categorised field policy applied at authoring time and at proposal time across every surface",
  "Dependencies": "None", "Effort": "S",
  "Required verification": "Authoring refusal, proposal refusal and PDF read-back proving the field stays unset",
  "Batch": "REC-03",
  "REC-02 status": "Not known in REC-02 (the REC-02 script concealed it)",
  "REC-02 evidence": "Not applicable.",
  "REC-03 status": R,
  "REC-03 evidence": "modules/forms/field_policy.py classifies credential, "
    "one_time_code, captcha, signature and legal_acceptance with explicit "
    "token boundaries (plain \\\\b fails on otp_code because _ is a word "
    "character, which this classifier was caught on and corrected). "
    "create_template refuses a blocked mapping outright; _propose and "
    "extension_preview record a block_record instead of a value. "
    "evidence/core-workflow-run.txt step 7 reads the output PDF back and "
    "proves the consent field is unset. Ordinary checkboxes and radios remain "
    "supported."},
 {"Finding ID": "F-SEC-008", "Capability ID": "C34/C36", "Domain": "L Security",
  "Severity": "P0", "Group": "Broken functionality",
  "Finding": "A restored backup hands out live sessions and integration tokens",
  "Expected behaviour": "Restoring a backup grants no authenticated access; everyone re-authenticates and every integration is re-authorised against the restored workspace",
  "Actual behaviour": "The backup copies the sessions, integration_tokens and pending_fills tables like any other data, so a session cookie or scoped token captured before the backup authenticated against the restored copy and returned documents.",
  "Source evidence": "Found by the REC-03 section 4 recovery drill, step 9: a pre-backup session cookie returned 200 with full document data against the restored instance.",
  "Impact": "Anyone holding an old cookie or token, or any copy of an archive, gains authenticated access to a restored workspace without credentials.",
  "Root cause": "Credential tables were treated as ordinary owner data by the backup and restore paths.",
  "Recommended correction": "Clear credential tables in the restored database only, and report measured counts",
  "Dependencies": "F-DATA-002", "Effort": "S",
  "Required verification": "Replay a pre-backup cookie and a pre-backup token against the restored application and require refusal",
  "Batch": "REC-03",
  "REC-02 status": "Not known in REC-02 (no restore operation existed to test)",
  "REC-02 evidence": "Not applicable.",
  "REC-03 status": R,
  "REC-03 evidence": "modules/admin/backup.py REVOKED_ON_RESTORE and "
    "_revoke_restored_credentials() clear sessions, integration_tokens and "
    "pending_fills in the RESTORED database only, reporting per-table counts "
    "and failing loudly if the database cannot be opened. "
    "tests/test_backup_restore.py test_restore_revokes_sessions_and_"
    "integration_tokens also asserts the active workspace keeps its session. "
    "evidence/recovery-drill-run.txt step 9: anonymous refused, pre-backup "
    "session refused, pre-backup token refused, rows cleared "
    "{'sessions': 2, 'integration_tokens': 1, 'pending_fills': 0}."},
 {"Finding ID": "F-TEST-005", "Capability ID": "C36", "Domain": "P Testing",
  "Severity": "P1", "Group": "Weak verification",
  "Finding": "Test modules share one data directory, so state leaks between modules and between runs",
  "Expected behaviour": "Each test module runs against its own disposable workspace",
  "Actual behaviour": "tests/conftest.py sets one SCANER_DATA_DIR for the whole session. A failed run left MFA enrolled and gated a later module; an order-dependent queue[0] selection in test_admin_sharing.py picked another module's collection.",
  "Source evidence": "app/backend/tests/conftest.py; failures observed while building the REC-03 suite",
  "Impact": "Tests can pass or fail according to execution order and to residue from earlier runs, which weakens every verification claim built on them.",
  "Root cause": "A single session-scoped data directory shared by all modules.",
  "Recommended correction": "Give each test module its own data directory, or reset the workspace between modules",
  "Dependencies": "None", "Effort": "M",
  "Required verification": "Run the suite in a randomised order and require the same result",
  "Batch": "REC-05",
  "REC-02 status": "Not known in REC-02",
  "REC-02 evidence": "Not applicable.",
  "REC-03 status": "OPEN (mitigated, not fixed)",
  "REC-03 evidence": "Mitigated where it broke REC-03 work: the MFA tests "
    "clear their own rows and test_admin_sharing.py now selects its own "
    "collection by id. The shared directory itself is unchanged and the "
    "finding stays open against REC-05."},
 {"Finding ID": "F-API-001", "Capability ID": "C07/C21", "Domain": "N API",
  "Severity": "P2", "Group": "Gap",
  "Finding": "A job's result identifiers are not reachable over HTTP",
  "Expected behaviour": "A client can obtain the exact artefact a job produced from that job",
  "Actual behaviour": "Workers record ocr_result_id and identity_result_id in Job.result_json, but modules/jobs/router.py serialize() omits result_json and no module exposes it, so a client must list results and guess.",
  "Source evidence": "app/backend/src/scaner/modules/jobs/router.py serialize(); modules/ocr/router.py run_ocr_job()",
  "Impact": "Every client is pushed towards selecting an artefact from an unrelated list, the exact pattern that made the REC-02 verification script unreliable.",
  "Root cause": "The generic job serializer predates job types that produce artefacts.",
  "Recommended correction": "Expose the job result payload, or add per-module job-result endpoints",
  "Dependencies": "None", "Effort": "S",
  "Required verification": "Create a job and read its artefact id back from the job itself",
  "Batch": "REC-05",
  "REC-02 status": "Not known in REC-02",
  "REC-02 evidence": "Not applicable.",
  "REC-03 status": "OPEN (worked around explicitly, not hidden)",
  "REC-03 evidence": "audit/SCANER-REC-03/verify_core_workflow.py "
    "result_for_job() filters candidates on their own job_id and treats "
    "anything but exactly one match as an error, with the reason documented in "
    "its docstring. No first-item selection was used."},
 {"Finding ID": "F-API-002", "Capability ID": "C31", "Domain": "N API",
  "Severity": "P2", "Group": "Gap",
  "Finding": "A specific document version cannot be downloaded",
  "Expected behaviour": "A caller can download any stored version by id, as it can preview one",
  "Actual behaviour": "GET /documents/{id}/download always serves current_version and silently ignores a version_id query parameter; only /preview honours it.",
  "Source evidence": "app/backend/src/scaner/modules/documents/router.py download() and preview()",
  "Impact": "A caller asking for the original can be served a derivative without any error, which is how the strengthened verification script first produced a false immutability failure.",
  "Root cause": "The download endpoint was never given the version parameter the preview endpoint has.",
  "Recommended correction": "Accept version_id on download, or reject unknown query parameters",
  "Dependencies": "None", "Effort": "S",
  "Required verification": "Download a named earlier version and compare its hash",
  "Batch": "REC-05",
  "REC-02 status": "Not known in REC-02",
  "REC-02 evidence": "Not applicable.",
  "REC-03 status": "OPEN",
  "REC-03 evidence": "The verification script now fetches exact versions "
    "through /preview?version_id= and additionally asserts the server-side "
    "/integrity report, so immutability is proved despite the gap."},
 {"Finding ID": "F-API-003", "Capability ID": "C26", "Domain": "N API",
  "Severity": "P3", "Group": "Gap",
  "Finding": "A single form template cannot be fetched by id",
  "Expected behaviour": "GET /forms/templates/{id} returns one template",
  "Actual behaviour": "Only the list endpoint exists, so callers filter client-side.",
  "Source evidence": "app/backend/src/scaner/modules/forms/router.py",
  "Impact": "Minor; encourages list-and-pick selection.",
  "Root cause": "Endpoint never added.", "Dependencies": "None", "Effort": "S",
  "Required verification": "Fetch a template by id",
  "Batch": "REC-07",
  "REC-02 status": "Not known in REC-02",
  "REC-02 evidence": "Not applicable.",
  "REC-03 status": "OPEN",
  "REC-03 evidence": "The recovery drill's _template_by_id() filters on the "
    "exact id and errors on anything but one match."},
]

rows = list(csv.DictReader(io.open(SRC, encoding="utf-8")))
assert len(rows) == 75, len(rows)
fields = list(rows[0].keys()) + ["REC-03 status", "REC-03 evidence"]
for row in rows:
    fid = row["Finding ID"]
    if fid in RESOLVED:
        row["REC-03 status"], row["REC-03 evidence"] = RESOLVED[fid]
    elif fid in PARTIAL:
        row["REC-03 status"], row["REC-03 evidence"] = PARTIAL[fid]
    elif row["REC-02 status"].startswith("RESOLVED"):
        # Corrected in REC-04. This branch previously fell through to the
        # blanket OPEN below, which silently reverted all 20 findings REC-02
        # had resolved -- 5 of them P0 -- so the register's own column
        # contradicted the narrative totals that were reported alongside it.
        # A resolution is only undone by a demonstrated regression, and none
        # was demonstrated for any of them.
        row["REC-03 status"] = "RESOLVED in REC-02 (carried forward)"
        row["REC-03 evidence"] = (
            "Resolved in REC-02 and not re-opened: no regression was observed "
            "in the REC-03 suite or in any REC-03 runtime check. See the "
            "REC-02 evidence column for what was done.")
    else:
        row["REC-03 status"] = f"OPEN (not in REC-03 scope; batch {row['Batch']})"
        row["REC-03 evidence"] = "Not addressed in REC-03; carried forward unchanged."
rows.extend({k: n.get(k, "") for k in fields} for n in NEW)

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader(); writer.writerows(rows)

import collections
print("findings:", len(rows))
print("by severity:", dict(collections.Counter(r["Severity"] for r in rows)))
print("resolved in REC-03 itself:",
      sum(1 for r in rows if r["REC-03 status"] == R))
print("cumulatively resolved:",
      sum(1 for r in rows if r["REC-03 status"].startswith("RESOLVED")))
print("open:", sum(1 for r in rows
                   if not r["REC-03 status"].startswith("RESOLVED")))
print("P0 open:", sum(1 for r in rows
                      if r["Severity"] == "P0"
                      and not r["REC-03 status"].startswith("RESOLVED")))
print("by batch:", dict(collections.Counter(r["Batch"] for r in rows)))
