# 01 — SCANER REC-03 Implementation & Verification Report

**Mission ID:** SCANER-REC-03 — Critical Security, Data Integrity & Shared Autofill
Foundation
**Branch:** `recovery/REC-03`, created from the approved baseline `8cae0a5`
**Repository:** `D:\office\scaner` · **Application:** `src/app`
**Platform:** Windows 10 Pro 19045, not elevated
**Verdict carried forward unchanged: NO-GO for production, real customer records and
office pilot use.**

---

## 1. Main Architect decision and governance (§1, §2)

All prior deliverables were read before any change: `audit/SCANER-REC-01/` (7
documents) and `audit/SCANER-REC-02/` (7 documents plus the verification script).
History, requirements, owner files and recorded decisions are preserved; nothing was
deleted or overwritten.

**C41 — System-wide Windows Autofill & Quick Insert** is registered under the
Architect's governance decision:

| Field | Value |
|---|---|
| Priority | P0 |
| Release scope | In scope |
| Weight | 5 |
| Implementation score | **0.00** |
| State | Defective / Not operational |
| Batch | **REC-06** |

Covered scope recorded for C41: Windows UI Automation, focused-field detection,
verified-profile suggestions, *Fill This Field*, *Fill All Matched Fields*, a global
shortcut, per-application mappings and a controlled clipboard fallback. **None of it is
implemented in REC-03, as instructed.** C01–C40, U01–U22, DEC-01–15 and every existing
finding ID are preserved.

The brief's post-decision baseline reconciles exactly against the accepted REC-02
matrix: **Overall 119/180 = 66.1 %, Core MVP 110/145 = 75.9 %** before any REC-03 work
is counted.

---

## 2. Implementation — exact changed files

### New source files

| File | Lines | Purpose |
|---|---|---|
| `src/app/backend/src/scaner/core/storage_keys.py` | 165 | canonical POSIX storage keys; rejecting validator (F-DATA-007) |
| `src/app/backend/src/scaner/db/sqlcipher.py` | 139 | keyed connections, key containment, `assert_encrypted` (F-SEC-005/006) |
| `src/app/backend/src/scaner/modules/admin/backup.py` | 743 | encrypted backup, verify, inspect, recover, restore (F-DATA-001/002/003/005, F-SEC-008) |
| `src/app/backend/src/scaner/modules/admin/retention.py` | 212 | real policy retention and expiry sweep (F-DATA-004/006) |
| `src/app/backend/src/scaner/modules/forms/field_policy.py` | 131 | shared sensitive-field classifier (F-SEC-007) |
| `src/app/backend/src/scaner/modules/identity_access/mfa.py` | 295 | stdlib RFC 6238 TOTP (F-SEC-003) |
| `src/app/backend/src/scaner/modules/integration/__init__.py` | 9 | shared service boundary |
| `src/app/backend/src/scaner/modules/integration/tokens.py` | 220 | scoped tokens: issue, authenticate, revoke, purge (F-SEC-001/004) |
| `src/app/backend/src/scaner/modules/integration/contract.py` | 261 | propose, pending bindings, atomic confirm |
| `src/app/backend/src/scaner/modules/integration/router.py` | 190 | the boundary's endpoints |

### New migrations

| File | Revision | Down-revision |
|---|---|---|
| `migrations/versions/a1b2c3d4e5f6_canonical_storage_keys.py` | `a1b2c3d4e5f6` | `25ea77d00143` |
| `migrations/versions/b2c3d4e5f6a7_integration_boundary_and_mfa.py` | `b2c3d4e5f6a7` | `a1b2c3d4e5f6` |

Single head: `b2c3d4e5f6a7`. 35 tables after a fresh upgrade.

### Modified source files

| File | Δ | Change |
|---|---|---|
| `core/crypto.py` | +310 | DPAPI protect/unprotect, `PROVIDER_ORDER`, `resolve_master_key`, `key_management_status` |
| `db/models.py` | +69 | `IntegrationToken`, `PendingFill`, `UserMfa`, `Session.mfa_satisfied` |
| `db/session.py` | +19/−… | keyed creator applies `apply_key` + `assert_encrypted`; `echo=False` |
| `main.py` | +2 | registers the integration router |
| `modules/admin/router.py` | +197 | `/backup/archive`, `/backup/verify`, `/backup/inspect`, `/backup/restore`, retention with `dry_run=True` |
| `modules/documents/service.py` | +16 | canonical keys on store, read and shred |
| `modules/forms/router.py` | +165 | field policy, fail-closed bearer, persistent pending fills |
| `modules/identity_access/router.py` | +88 | MFA gating and five MFA endpoints |
| `modules/jobs/worker.py` | +30 | scheduled expiry sweep |
| `modules/ocr/router.py` | +7 | canonical keys |
| `modules/system/router.py` | +146 | `STATE_VOCABULARY`, measured diagnostics |

### New tests

| File | Lines | Tests |
|---|---|---|
| `tests/test_backup_restore.py` | 432 | 18 |
| `tests/test_rec03_security.py` | 605 | 27 |

### Modified tests — strengthened, never weakened

`tests/test_forms.py` · `tests/test_extension.py` · `tests/test_security_hardening.py` ·
`tests/test_admin_sharing.py` · `tests/test_ph1203.py` ·
`tests/test_mvp_integration.py`. See deliverable 02 §"F-TEST-003 pattern".

### Audit deliverables

`audit/SCANER-REC-03/` — nine deliverables, two reproducible scripts
(`verify_core_workflow.py`, `recovery_drill.py`), two generator scripts, and
`evidence/` (5 recorded runs).

**Total:** 1 059 insertions and 232 deletions across 17 modified files, plus 14 new
source, migration and test files.

---

## 3. Section-by-section outcome

| § | Requirement | Outcome |
|---|---|---|
| 1 | Main Architect decision, branch, read prior deliverables | **Done** |
| 2 | Capability governance — add C41, preserve everything | **Done**, score 0.00, not implemented |
| 3 | Portable vault storage (F-DATA-007) | **Done** — canonical format, rejecting validator, migration proved lossless on real data |
| 4 | Production-grade backup & restore (F-DATA-001/002/003/005) + 9-step drill | **Done** — 9/9; found and fixed F-SEC-008 |
| 5 | Encryption & Windows key management (F-SEC-002/005/006) | **Done** — measured DPAPI, asserted SQLCipher, key contained |
| 6 | Auth & universal autofill service boundary (F-SEC-001/004, F-BRW-001 auth) | **Done** — one fail-closed boundary; CSRF not disabled globally; no duplicate engine |
| 7 | Universal autofill safety correction | **Done** — F-SEC-007 found and fixed with evidence |
| 8 | Retention & data lifecycle (F-DATA-004/006) | **Done** — real policy, dry-run default, limits documented |
| 9 | MFA & security diagnostics (F-SEC-003, F-EVID-001) | **Done** — MFA implemented, not deferred; nine measured states |
| 10 | Strengthen verification evidence | **Done** — 8/8 live; four F-TEST-003 instances corrected |
| 11 | Mandatory verification | **Done except a genuine Windows reboot** (not authorised) |
| 12 | Scope restrictions | **Observed in full** (§6 below) |
| 13 | Final deliverables | **This set** |

---

## 4. Verification summary

Full detail and exact commands: deliverable 07. Evidence files: `evidence/`.

| Verification | Result |
|---|---|
| Backend regression suite | **93 passed**, 116.67 s |
| Frontend typecheck | **OK** |
| Frontend production build | **✓ 2.32 s**, 46 modules |
| Fresh migration (encrypted) | exit 0, 35 tables, `cipher_version 4.22.0 community` |
| Existing-data upgrade (real data) | exit 0, 7 keys rewritten, **5/5 objects lossless** |
| Live core workflow | **8/8** against `127.0.0.1:8765` |
| Windows recovery drill | **9/9** |
| DPAPI two-process key check | identical key; raw key absent from the blob |
| Restart persistence | **5/5** sampled documents decrypt and match |
| Genuine Windows reboot | **not performed** — owner authorisation needed |

### Errors encountered and corrected during the batch

Recorded because they are part of the evidence, not despite it:

1. `PRAGMA key = ?` is unsupported (`OperationalError: near "?"`). A parameterised form
   had been written into `backup.py` before testing; replaced with `cipher.apply_key`
   and the key contained instead.
2. `field_policy` initially failed to block `otp_code` — `\b` treats `_` as a word
   character. Caught by running the classifier; token boundaries added and re-verified.
3. `hashlib.scrypt` raised `memory limit exceeded` at `n=2^15`; `maxmem` passed
   explicitly.
4. `verify_backup` counted orphaned database rows as integrity failures; `verified` and
   `complete` separated.
5. The workspace guard treated any non-empty database as encrypted data, blocking a
   freshly migrated empty workspace; narrowed to scanning for `*.enc`, with the
   limitation documented inline.
6. The strengthened script compared the wrong bytes because
   `/documents/{id}/download` silently ignores `version_id` — registered as F-API-002
   and the script switched to `/preview` plus the server-side `/integrity` report.
7. MFA tests failed on residue from an earlier run, and then on a correctly refused
   TOTP replay; both became explicit assertions rather than workarounds.

---

## 5. Scores — implementation and runtime evidence, computed separately

| Measure | Value |
|---|---|
| Overall implementation | **130.5 / 180 = 72.5 %** |
| Core MVP implementation (in scope) | **120.0 / 145 = 82.8 %** |
| Runtime evidence, overall — runtime-only | **70 / 169 = 41.4 %** |
| Runtime evidence, overall — incl. test-verified at 0.5 | **104 / 169 = 61.5 %** |
| Runtime evidence, core MVP — runtime-only | **70 / 145 = 48.3 %** |
| Runtime evidence, core MVP — incl. test-verified at 0.5 | **95 / 145 = 65.5 %** |

Score changes, and only where the work the REC-02 register named was actually
delivered:

| Capability | Before | After | Why |
|---|---|---|---|
| C34 Retention and archival management | Defective 0.00 | **Complete 1.00** | every item in its *Remaining work* delivered and drilled |
| C35 Identity access and org admin | Partial 0.50 | **Complete 1.00** | MFA implemented |
| C36 Audit, privacy and security centre | Partial 0.50 | **Complete 1.00** | DPAPI wired, bearer fail-closed, diagnostics measured |
| C38 Integration and developer platform | Missing 0.00 | **Partial 0.50** | a real shared boundary exists |
| C41 *(new)* | — | **Defective 0.00** | registered, deliberately not implemented |
| C25 Browser autofill | Defective 0.00 | **Defective 0.00** | **deliberately unchanged** — the blocking auth defect is fixed but the capability still does not work for a user |
| C31 Secure document vault | Complete 1.00 | **Complete 1.00** | score unchanged; verification tier raised Source-only → Runtime verified |

---

## 6. Scope restrictions — observed

| Restriction | Observed |
|---|---|
| No real customer documents or personal identity records | Only synthetic fixtures (`src/feasibility/fixtures/`) |
| No real visa portal interaction | None |
| No public deployment, repository push or publication | Nothing pushed; local commits only |
| No unauthorized system-wide installations | Nothing installed; the browser profile and registry were not touched; the native host was deliberately **not** registered |
| No destructive operation against owner data | Every workspace used was created by the scripts in a temporary directory and removed afterwards. The REC-02 workspace was **copied** before being used as migration input |
| No unrelated UI redesign | No frontend source changed |
| No full browser extension redesign or desktop companion completion | Neither attempted; both remain out of scope and unscored |
| No new external AI service or paid dependency | None. MFA uses the standard library; no package was added |
| Preserve the local-first architecture and shared services | The integration boundary reuses the existing readiness engine; no new service, no network egress |

Additional constraints honoured: no business-logic redesign, no refactor, no file
deleted, no user change overwritten, no irreversible operation, no sensitive value in
any report, no evidence claimed that was not observed.

DEC-14 authorization, IP and privacy review remain external production gates.

---

## 7. Deliverables

| # | File |
|---|---|
| 1 | `01-SCANER-REC-03-Implementation-and-Verification-Report.md` *(this document)* |
| 2 | `02-SCANER-REC-03-Security-Findings-Resolution-Register.md` |
| 3 | `03-SCANER-REC-03-Backup-Restore-and-Key-Recovery-Evidence.md` |
| 4 | `04-SCANER-REC-03-Authentication-and-Universal-Autofill-Service-Contract.md` |
| 5 | `05-SCANER-Master-Capability-Matrix-v3.csv` — C01–C41, 41 rows |
| 6 | `06-SCANER-Master-Gap-Register-v3.csv` — 81 findings |
| 7 | `07-SCANER-REC-03-Windows-Runtime-Verification-Matrix.md` |
| 8 | `08-SCANER-REC-03-Production-Readiness-Gates.md` |
| 9 | `09-SCANER-REC-03-Remaining-Blockers-and-Executive-Summary.md` |

Supporting, reproducible:

- `verify_core_workflow.py` — strengthened eight-step workflow verification
- `recovery_drill.py` — the nine-step Windows recovery drill
- `gen_matrix_v3.py`, `gen_register_v3.py` — the generators that produced deliverables
  5 and 6 from the accepted REC-02 versions
- `evidence/core-workflow-run.txt`, `evidence/recovery-drill-run.txt`,
  `evidence/dpapi-key-management.json`, `evidence/migrations.txt`,
  `evidence/restart-persistence.txt`, `evidence/backend-test-suite.txt`

Both scripts refuse to run without an explicit synthetic-workspace acknowledgement.

---

**Stopping for Main Architect acceptance.** No REC-04 work has been started, and no
production readiness is declared.
