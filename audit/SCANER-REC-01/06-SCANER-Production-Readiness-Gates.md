# 06 — SCANER Production Readiness Gates

**Mission:** SCANER-REC-01 · **Date:** 2026-12-25
**Rule:** each gate is assessed independently of the completion percentages. A high
implementation score does not pass a gate; observed evidence does.

Status values: **PASS** (evidence observed) · **FAIL** (evidence observed to the
contrary) · **BLOCKED** (could not be assessed in this environment) · **NOT MET**
(required work absent).

---

## Gate 1 — Security

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 1.1 | Production refuses plaintext fallback | **PASS** | `config.validate()` raises without `SCANER_DB_KEY` when `env=production`; `get_master_key()` refuses a key file in production |
| 1.2 | Database encrypted at rest | **PASS (library)** | SQLCipher 4.22.0 runtime-verified on Windows: no plaintext on disk, wrong key and absent key rejected (05 §4) |
| 1.3 | Application opens the database encrypted | **BLOCKED** | `make_engine()` cannot run (backend uninstallable); no `cipher_version` assertion exists (F-SEC-005) |
| 1.4 | Per-document AES-256-GCM with wrapped data keys | **PASS (source)** | `core/crypto.py` fresh data key per item, wrapped by master key |
| 1.5 | Master key held in the OS key store | **FAIL** | DPAPI provider exists but is never called by `get_master_key()`; only a status endpoint references it (F-SEC-002) |
| 1.6 | Scoped extension tokens enforced | **FAIL** | `_check_bearer` returns early when the header is absent — fails open (F-SEC-001) |
| 1.7 | Token expiry and revocation durable | **FAIL** | In-memory dicts; lost on restart; revoke requires no token (F-SEC-004) |
| 1.8 | RBAC and workspace isolation | **PASS (source)** | `require_permission` + per-workspace scoping throughout |
| 1.9 | Session absolute and idle expiry, revocation, lock | **PASS (source)** | `identity_access` sessions, lock/unlock, idle-activity migration |
| 1.10 | CSRF enforced on state change | **PASS (source)** | `check_csrf` on mutating endpoints |
| 1.11 | MFA | **NOT MET** | PRD C35 requires it; absent (F-SEC-003) |
| 1.12 | Upload size and signature validation | **PASS (source)** | 25 MB cap, magic-byte table, 50 MP, 200-page caps |
| 1.13 | ZIP traversal and decompression protection | **PASS (source)** | Traversal check and compressed-size summing |
| 1.14 | Mobile upload bounded | **FAIL** | Whole body buffered before the size check (F-MOB-005) |
| 1.15 | No sensitive values in logs | **PARTIAL** | No obvious secret logging; DB key interpolated into SQL text (F-SEC-006); client puts pairing token in the URL (F-MOB-003) |
| 1.16 | Audit logging | **PASS (source)** | `audit()` across modules |
| 1.17 | Diagnostics report only observed facts | **FAIL** | `runtime_verified` derived from `sys.platform`; `legal_hold_protected` hardcoded (F-EVID-001, F-DATA-004) |
| 1.18 | Never fill passwords/OTP/CAPTCHA/signature/consent | **PASS (browser) / FAIL (desktop)** | Browser blocks by regex and type; desktop guard is inert against the real control type (F-DESK-002) |

**Gate 1: FAIL.** 1.5, 1.6, 1.7, 1.11, 1.14, 1.17 and 1.18 (desktop) must close.

---

## Gate 2 — Data recovery and integrity

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 2.1 | Backup includes the database | **FAIL** | Archive holds vault ciphertext + manifest only (F-DATA-001) |
| 2.2 | Backup includes or documents key recovery | **FAIL** | No key material, no escrow, no recovery documentation (F-DATA-001) |
| 2.3 | A restore path exists | **NOT MET** | No restore endpoint anywhere (F-DATA-002) |
| 2.4 | Isolated restore demonstrated | **NOT MET** | Cannot be demonstrated; nothing to restore with |
| 2.5 | Integrity verification compares recorded hashes | **FAIL** | `backup_verify` checks the archive against its own manifest; `sha256_plaintext` never compared (F-DATA-003) |
| 2.6 | Retention policy enforced | **FAIL** | No document examined; `retention_days` read nowhere (F-DATA-004) |
| 2.7 | Legal hold honoured | **PARTIAL** | Enforced in `_shred`; retention endpoint asserts it without performing it (F-DATA-004) |
| 2.8 | Temporary-file expiry enforced | **PARTIAL** | Lazy on access only; never scheduled (F-DATA-006) |
| 2.9 | Originals immutable | **PASS (source)** | Immutable originals with derivative provenance; **runtime assertion still owed** |
| 2.10 | Backups stored outside the protected store | **FAIL** | Archive written into the same vault (F-DATA-005) |

**Gate 2: FAIL — the most serious gate in this audit.**

> An office could run SCANER, accumulate human-verified identity data, and discover at
> the first disk failure, ransomware event or Windows profile loss that **no backup can
> be restored**. With DPAPI's current-user scope, loss of the Windows profile destroys
> every document permanently. This must be closed before any real data is entrusted to
> the system — ahead of all feature work.

---

## Gate 3 — Platform compatibility

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 3.1 | Installs on the owner's Windows PC | **FAIL** | `pip install` exit 1 after 567 s; `pydantic_core`/`pillow` unbuildable on Python 3.14 (05 §3) |
| 3.2 | Required interpreter available | **FAIL** | Project requires 3.12; only 3.14 present |
| 3.3 | SQLCipher available on Windows | **PASS** | cp314 wheel installs and encrypts (05 §4) |
| 3.4 | Frontend builds on Windows | **PASS** | `npm ci`, `tsc --noEmit`, `vite build` all exit 0 (05 §5) |
| 3.5 | Application serves a UI | **FAIL** | `frontend/dist` absent; `main.py` mounts the UI only if it exists (F-PKG-001) |
| 3.6 | Tesseract with Bengali available | **FAIL** | Not installed; bundled discovery is Linux-only (F-ENV-001, F-OCR-001) |
| 3.7 | Migrations and runtime share a data directory | **FAIL** | Installer and launcher diverge (F-PKG-003) |
| 3.8 | Native host registered for Chrome and Edge | **FAIL** | Placeholder manifest registered; path targets `.py`, which Chrome cannot execute (F-PKG-004) |
| 3.9 | Clean-package startup independent of the dev directory | **BLOCKED** | Backend uninstallable; proven only for the frontend build |

**Gate 3: FAIL.**

---

## Gate 4 — Device validation

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 4.1 | Physical scanner acquisition with make and model recorded | **NOT MET** | No hardware evidence exists anywhere in the project |
| 4.2 | Discovered device can be selected | **FAIL** | `wia:<id>` is never resolvable in `ADAPTERS` → 404 (F-SCAN-001) |
| 4.3 | Requested settings applied | **FAIL** | Paper size and duplex recorded in metadata but never passed to the adapter (F-SCAN-004) |
| 4.4 | Acquired format matches the record | **FAIL** | BMP format GUID stored as `.png` (F-SCAN-003) |
| 4.5 | Progress and cancellation | **NOT MET** | Synchronous acquisition (F-SCAN-005) |
| 4.6 | ADF and duplex verified | **NOT MET** | Device-dependent, never tested |
| 4.7 | TWAIN status disclosed | **PASS** | Explicitly unimplemented and labelled — honest |
| 4.8 | Synthetic vs real clearly distinguished | **PASS** | `hardware_verified: false` returned throughout — good practice |
| 4.9 | Real-phone mobile transfer | **NOT MET** | Binds 127.0.0.1; no TLS; `scaner://` payload unopenable by a phone (F-MOB-004) |
| 4.10 | Browser extension validated in real Chrome/Edge | **NOT MET** | Cannot authenticate (F-BRW-001) |
| 4.11 | Desktop companion validated on Windows | **FAIL** | Crashes on first use; reproduced (F-DESK-001) |

**Gate 4: FAIL.** A scanner adapter boundary is not scanner acquisition, and no physical
device evidence exists for any capability.

---

## Gate 5 — Performance

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 5.1 | OCR batch completes under office load | **FAIL (carried)** | Hardcoded 120 s timeout, no concurrency bound; the recorded PH-10.02 timeout is unresolved (F-OCR-002) |
| 5.2 | Performance baselines on target hardware | **BLOCKED** | Backend uninstallable |
| 5.3 | Frontend first-load cost reasonable | **PARTIAL** | 1.34 MB unsplit PDF worker (F-UX-005) |
| 5.4 | Long operations are cancellable | **PARTIAL** | Job cancellation exists; scanner acquisition is not cancellable (F-SCAN-005) |
| 5.5 | Bounded resource use under batch load | **FAIL** | No concurrency limit; unbounded native-host spawning in the extension (F-BRW-006) |

**Gate 5: FAIL / largely BLOCKED.**

---

## Gate 6 — Legal, privacy and authorization

| # | Requirement | Status | Evidence |
|---|---|---|---|
| 6.1 | DEC-14 written office authorization | **NOT MET** | Recorded as outstanding in `docs/outstanding-work.md`; no authorization record exists |
| 6.2 | IP assignment | **NOT MET** | No record |
| 6.3 | Privacy review | **NOT MET** | No record |
| 6.4 | No real customer data used to date | **PASS** | Only synthetic fixtures; no customer data found in the repository |
| 6.5 | No real portal access | **PASS** | No evidence of portal integration or access |
| 6.6 | Consent and disclosure records | **PARTIAL** | Sharing and collection carry scope and expiry; consent records incomplete (C36 partial) |
| 6.7 | Retention compliance enforceable | **FAIL** | Retention is a no-op that reports success (F-DATA-004) |
| 6.8 | Checksum and license inventory published | **NOT MET** | Neither exists (F-PKG-006) |

**Gate 6: NOT MET.** 6.1–6.3 are owner and legal actions, not engineering work, and have
lead time. They should start now, in parallel with REC-02/03.

---

## Gate 7 — Pilot readiness (PH-13)

| # | Requirement | Status |
|---|---|---|
| 7.1 | All P0 findings closed and verified | **NOT MET** — 22 open |
| 7.2 | Gates 1–6 pass | **NOT MET** — all fail or are unmet |
| 7.3 | Recovery drill demonstrated | **NOT MET** — Gate 2 |
| 7.4 | Operator documentation validated | **NOT MET** — Windows owner guide exists but is unexecuted |
| 7.5 | Device evidence recorded | **NOT MET** — Gate 4 |
| 7.6 | DEC-14 authorization obtained | **NOT MET** — Gate 6 |
| 7.7 | Real-document OCR validated under authorization | **NOT MET** — blocked by 7.6 |

**Gate 7: NO-GO.**

---

## Gate 8 — Commercial production (PH-14)

| # | Requirement | Status |
|---|---|---|
| 8.1 | Pilot completed successfully | **NOT MET** |
| 8.2 | Reproducible signed distributable | **NOT MET** (F-PKG-006) |
| 8.3 | Upgrade and uninstall preservation | **NOT MET** (F-PKG-005) |
| 8.4 | Dependency and license inventory | **NOT MET** |
| 8.5 | Support, recovery and incident runbooks | **NOT MET** |
| 8.6 | Entitlement/edition model frozen | **NOT MET** — DEC-02/11 direction only |
| 8.7 | Multi-machine compatibility matrix | **NOT MET** |

**Gate 8: NO-GO.**

---

## Consolidated verdict

| Gate | Verdict |
|---|---|
| 1 Security | **FAIL** |
| 2 Data recovery and integrity | **FAIL — most serious** |
| 3 Platform compatibility | **FAIL** |
| 4 Device validation | **FAIL** |
| 5 Performance | **FAIL / BLOCKED** |
| 6 Legal, privacy, authorization | **NOT MET** |
| 7 Pilot readiness | **NO-GO** |
| 8 Commercial production | **NO-GO** |

### Decision

- **Core MVP functionality — CONDITIONAL GO.** The document core is genuinely built and
  architecturally sound. It becomes a GO once REC-02, REC-03 and REC-04 complete and the
  core is runtime-verified on Windows.
- **Windows installation — NO-GO.** Cannot install; ships no interface.
- **Office pilot — NO-GO.** No recovery, no device evidence, no DEC-14 authorization.
- **Commercial production — NO-GO.** No distributable, no license inventory, no pilot.

**Overall: NO-GO.**

Three things should start immediately and in parallel, because they are independent and
on the critical path:

1. **REC-02** — install Python 3.12 and Tesseract, restore Git, produce `dist/`. Until
   this lands, nothing beyond source inspection can be verified.
2. **REC-03** — make backups restorable. This is the highest-value fix in the project.
3. **DEC-14 authorization, IP assignment and privacy review** — owner and legal actions
   with lead time that no amount of engineering can shorten.
