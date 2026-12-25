# 08 — SCANER Production Readiness Gates (updated after REC-03)

Supersedes `audit/SCANER-REC-01/06-SCANER-Production-Readiness-Gates.md`. Gate and
requirement numbering is preserved exactly; only statuses and evidence change. REC-02
closed environment and startup items; REC-03 closed security and data-recovery items.

**Overall verdict is unchanged: NO-GO for production, real customer records and office
pilot use.**

---

## Gate 1 — Security

| # | Requirement | REC-01 | Now | Evidence |
|---|---|---|---|---|
| 1.1 | Production refuses plaintext fallback | PASS | **PASS** | `config.validate()`; migration refused with no key (`evidence/migrations.txt` §2) |
| 1.2 | Database encrypted at rest | PASS (library) | **PASS** | SQLCipher 4.22.0 community |
| 1.3 | Application opens the database encrypted | BLOCKED | **PASS** | `db/sqlcipher.py assert_encrypted` on first connect: `cipher_version` present, keyed, `cipher_integrity_check ok` (F-SEC-005) |
| 1.4 | Per-document AES-256-GCM with wrapped data keys | PASS (source) | **PASS** | unchanged |
| 1.5 | Master key held in the OS key store | FAIL | **PASS** | DPAPI provisioned and retrieved across processes; raw key absent from the stored blob (`evidence/dpapi-key-management.json`, F-SEC-002) |
| 1.6 | Scoped extension tokens enforced | FAIL | **PASS** | `integration.tokens.authenticate` fails closed on every path (F-SEC-001) |
| 1.7 | Token expiry and revocation durable | FAIL | **PASS** | `integration_tokens` table; hashed tokens, expiry, revocation, restart-durable (F-SEC-004) |
| 1.8 | RBAC and workspace isolation | PASS (source) | **PASS** | re-checked per request on the token path as well |
| 1.9 | Session expiry, revocation, lock | PASS (source) | **PASS** | unchanged |
| 1.10 | CSRF enforced on state change | PASS (source) | **PASS** | unchanged; **not disabled globally**; the token path carries no cookie |
| 1.11 | MFA | NOT MET | **PASS** | RFC 6238 TOTP, stdlib only; enrolment, replay refusal, recovery codes, reset, session gating (F-SEC-003) |
| 1.12 | Upload size and signature validation | PASS (source) | **PASS** | unchanged |
| 1.13 | ZIP traversal and decompression protection | PASS (source) | **PASS** | extended: `storage_keys.resolve` re-validates every restored member |
| 1.14 | Mobile upload bounded | FAIL | **FAIL** | F-MOB-005, unchanged — REC-07 |
| 1.15 | No sensitive values in logs | PARTIAL | **PASS (backend)** | key contained and scrubbed, `echo` off, wrong-key error carries no key (F-SEC-006). Mobile pairing token in the URL (F-MOB-003) remains — REC-07 |
| 1.16 | Audit logging | PASS (source) | **PASS** | 100 records survived restart; provenance survived restore |
| 1.17 | Diagnostics report only observed facts | FAIL | **PASS** | `STATE_VOCABULARY`, measured probes, `runtime_verified` only after a real round-trip (F-EVID-001) |
| 1.18 | Never fill passwords/OTP/CAPTCHA/signature/consent | PASS (browser) / FAIL (desktop) | **PASS (policy) / NOT OPERATIONAL (desktop)** | `field_policy.py` refuses five categories at authoring and proposal time, proved by PDF read-back (F-SEC-007). The desktop companion does not function at all (C41) |

**Gate 1: CONDITIONAL PASS.** Every REC-03 security item closed. Outstanding: 1.14 and
the mobile half of 1.15 (REC-07), and 1.18's desktop surface, which cannot pass until
C41 exists.

---

## Gate 2 — Data recovery and integrity

| # | Requirement | REC-01 | Now | Evidence |
|---|---|---|---|---|
| 2.1 | Backup includes the database | FAIL | **PASS** | consistent SQLCipher snapshot via the SQLite online backup API |
| 2.2 | Backup includes or documents key recovery | FAIL | **PASS** | `recovery.json`: both keys wrapped under a scrypt-derived KEK; procedure documented in deliverable 03 §4 |
| 2.3 | A restore path exists | NOT MET | **PASS** | `restore_backup()` + `/api/v1/admin/backup/restore` |
| 2.4 | Isolated restore demonstrated | NOT MET | **PASS** | drill steps 3, 6, 7: restored app started and authenticated against |
| 2.5 | Integrity verification compares recorded hashes | FAIL | **PASS** | every member hashed against the signed manifest; manifest cross-checked against the database; `verified` separated from `complete` |
| 2.6 | Retention policy enforced | FAIL | **PASS** | real policy run with classes, dry-run default, measured counts (F-DATA-004) |
| 2.7 | Legal hold honoured | PARTIAL | **PASS** | proved with a real held document, not a hardcoded constant |
| 2.8 | Temporary-file expiry enforced | PARTIAL | **PASS** | worker sweep every 300 s (F-DATA-006) |
| 2.9 | Originals immutable | PASS (source) | **PASS (runtime)** | original re-fetched by exact version id and re-hashed; `/integrity` `all_match` |
| 2.10 | Backups stored outside the protected store | FAIL | **PASS** | destination inside the data directory refused (F-DATA-005) |
| 2.11 *(new)* | A restored backup grants no authenticated access | — | **PASS** | sessions, integration tokens and pending fills cleared in the restored database; pre-backup cookie and token refused (F-SEC-008) |

**Gate 2: PASS.** The gate REC-01 called "the most serious in this audit" is closed:
a nine-step Windows recovery drill passed end to end, including recovery with the
original DPAPI key storage destroyed.

*Residual limitations, stated rather than claimed away:* physical/secure erasure is
not guaranteed on SSDs or copy-on-write filesystems; historical archives still hold
data deleted later; DPAPI remains current-user scope — which is why the passphrase
recovery path exists; there is no second-party key escrow.

---

## Gate 3 — Platform compatibility

| # | Requirement | REC-01 | Now | Evidence |
|---|---|---|---|---|
| 3.1 | Installs on the owner's Windows PC | FAIL | **PASS** | REC-02: Python 3.12.13 venv, editable install |
| 3.2 | Required interpreter available | FAIL | **PASS** | REC-02 |
| 3.3 | SQLCipher available on Windows | PASS | **PASS** | asserted at runtime now |
| 3.4 | Frontend builds on Windows | PASS | **PASS** | `tsc --noEmit` OK; `vite build` ✓ 2.32 s |
| 3.5 | Application serves a UI | FAIL | **PASS** | REC-02 screenshot; build re-verified here |
| 3.6 | Tesseract with Bengali available | FAIL | **PASS** | workspace-local 5.4.0, ben+eng+osd; OCR mean confidence 91.6 on the live run |
| 3.7 | Migrations and runtime share a data directory | FAIL | **PASS** | `core/paths.py` single resolver (REC-02) |
| 3.8 | Native host registered for Chrome and Edge | FAIL | **FAIL** | F-PKG-004 — REC-05; registration deliberately not performed (owner's browser profile untouched) |
| 3.9 | Clean-package startup independent of the dev directory | BLOCKED | **PARTIAL** | backend installs and starts; packaged distributable still owed (F-PKG-006) |

**Gate 3: CONDITIONAL PASS.** 3.8 and 3.9 remain.

---

## Gate 4 — Device validation

Unchanged from REC-01: **FAIL**. No physical device work was in REC-03 scope and no
hardware evidence exists. 4.10 (browser extension in real Chrome/Edge) and 4.11
(desktop companion) remain NOT MET; the authentication blocker beneath 4.10 is now
resolved, but no browser runtime was exercised.

---

## Gate 5 — Performance

Unchanged from REC-01: **FAIL / largely BLOCKED**, except that 5.2 is no longer
blocked by an uninstallable backend — baselines on target hardware are now *possible*
but have not been taken. F-OCR-002, F-UX-005, F-SCAN-005 and F-BRW-006 remain open.

---

## Gate 6 — Legal, privacy and authorization

| # | Requirement | REC-01 | Now |
|---|---|---|---|
| 6.1 | DEC-14 written office authorization | NOT MET | **NOT MET** — owner action, external gate |
| 6.2 | IP assignment | NOT MET | **NOT MET** — external gate |
| 6.3 | Privacy review | NOT MET | **NOT MET** — external gate |
| 6.4 | No real customer data used to date | PASS | **PASS** — synthetic fixtures and disposable workspaces only |
| 6.5 | No real portal access | PASS | **PASS** |
| 6.6 | Consent and disclosure records | PARTIAL | **PARTIAL** — but the product can no longer *create* a consent record on a subject's behalf (F-SEC-007) |
| 6.7 | Retention compliance enforceable | FAIL | **PASS** | F-DATA-004 closed |
| 6.8 | Checksum and license inventory published | NOT MET | **NOT MET** — F-PKG-006, REC-09 |

**Gate 6: NOT MET.** 6.1–6.3 remain owner and legal actions with lead time and are not
engineering work. They should proceed in parallel.

---

## Gate 7 — Pilot readiness (PH-13)

| # | Requirement | Now |
|---|---|---|
| 7.1 | All P0 findings closed and verified | **NOT MET** — 26 P0 findings exist; 14 closed (9 of them in REC-03), **12 open** |
| 7.2 | Gates 1–6 pass | **NOT MET** — 1 and 3 conditional, 4, 5 and 6 outstanding |
| 7.3 | Recovery drill demonstrated | **MET** — 9/9 on Windows |
| 7.4 | Operator documentation validated | **NOT MET** |
| 7.5 | Device evidence recorded | **NOT MET** |
| 7.6 | DEC-14 authorization obtained | **NOT MET** |
| 7.7 | Real-document OCR validated under authorization | **NOT MET** — blocked by 7.6 |

**Gate 7: NO-GO.**

---

## Gate 8 — Commercial production (PH-14)

Unchanged: **NO-GO**. 8.1–8.7 all remain NOT MET.

---

## Consolidated verdict after REC-03

| Gate | REC-01 | After REC-03 |
|---|---|---|
| 1 Security | FAIL | **CONDITIONAL PASS** |
| 2 Data recovery and integrity | **FAIL — most serious** | **PASS** |
| 3 Platform compatibility | FAIL | **CONDITIONAL PASS** |
| 4 Device validation | FAIL | **FAIL** |
| 5 Performance | FAIL / BLOCKED | **FAIL** |
| 6 Legal, privacy, authorization | NOT MET | **NOT MET** |
| 7 Pilot readiness | NO-GO | **NO-GO** |
| 8 Commercial production | NO-GO | **NO-GO** |

### Decision

**NO-GO for production, real customer records and office pilot use** — unchanged, and
stated independently of the batch's success.

What changed is the nature of the remaining risk. Before REC-03 an office could have
accumulated human-verified identity data and discovered at the first disk failure that
**no backup could be restored**. That specific catastrophe is now closed and drilled.
The remaining gaps are device validation, performance, packaging, the browser and
desktop surfaces, and the external legal gates — serious, but recoverable without data
loss.

DEC-14 authorization, IP assignment and privacy review remain external production
gates and are not satisfied by any engineering batch.
