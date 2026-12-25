# 09 — SCANER REC-03 Remaining Blockers & Executive Summary

**Mission:** SCANER-REC-03 — Critical Security, Data Integrity & Shared Autofill
Foundation
**Branch:** `recovery/REC-03` · **Baseline:** `8cae0a5`
**Platform:** Windows 10 Pro 19045, not elevated
**Verdict: NO-GO for production, real customer records and office pilot use.**
Unchanged, and stated independently of this batch's success.

---

## 1. One-page summary

| Measure | After REC-02 | After REC-03 |
|---|---|---|
| Capabilities in the register | 40 | **41** (C41 added, score 0.00) |
| Overall implementation | 119/175 = 68.0 % | **130.5/180 = 72.5 %** |
| Core MVP implementation | 110/140 = 78.6 % | **120.0/145 = 82.8 %** |
| Runtime evidence, overall (runtime-only) | — | **70/169 = 41.4 %** |
| Runtime evidence, overall (incl. test-verified) | — | **104/169 = 61.5 %** |
| Runtime evidence, core MVP (runtime-only) | — | **70/145 = 48.3 %** |
| Runtime evidence, core MVP (incl. test-verified) | — | **95/145 = 65.5 %** |
| Findings in the register | 75 | **81** (6 new) |
| Findings closed | 20 | **36** |
| P0 findings open | 17 | **12** |
| Backend tests passing | 48 | **93** |
| Gate 2 (data recovery) | FAIL — "most serious" | **PASS** |

Implementation percentages and runtime evidence coverage are computed and reported
separately. **No score was raised because a test went green**: C25 stays at 0.00
despite its blocking authentication defect being fixed, because the capability still
does not work for a user.

---

## 2. What REC-03 actually delivered

**Sixteen findings closed, nine of them P0.** The full per-finding record — changed
files, implementation evidence, tests, final status — is deliverable 02.

1. **Portable vault storage (F-DATA-007).** One canonical POSIX storage-key format
   with a rejecting validator, and a migration proved lossless on real populated data:
   7 keys rewritten, 0 skipped, **5 objects still decrypt to their recorded hash, 0
   failed**. The ZIP manifest was not normalised to make the failing test pass.

2. **Production-grade backup and restore (F-DATA-001/002/003/005).** A consistent
   SQLCipher snapshot taken with the online backup API, every encrypted object, an
   HMAC-signed manifest, and both keys wrapped under a scrypt-derived KEK. Verification
   separates integrity from coverage. Restore previews without writing, refuses the
   active workspace, and unpacks into an isolated directory with zip-slip revalidation.

3. **A real Windows recovery drill — 9/9.** Including destroying the DPAPI key
   storage, recovering both keys from the archive with the owner passphrase alone,
   starting the restored application on those keys, authenticating, and comparing
   hashes, fields, versions, mappings and provenance.

4. **Windows key management (F-SEC-002/005/006).** DPAPI wired into real retrieval with
   a documented provider order, measured across separate processes, with silent key
   regeneration prevented. SQLCipher opening asserted. The database key contained in
   one module and scrubbed from every error.

5. **One authentication and autofill service boundary (F-SEC-001/004).** Fail-closed
   scoped tokens with hashed storage, explicit scopes, expiry and durable revocation;
   atomic single-use preview bindings; eligibility revalidated at confirmation. Cookie
   sessions and CSRF untouched. No duplicate eligibility engine.

6. **MFA (F-SEC-003).** Implemented, not deferred: RFC 6238 TOTP on the standard
   library alone, with enrolment, replay refusal, recovery codes, reset and session
   gating.

7. **Retention and lifecycle (F-DATA-004/006).** A real policy run with retention
   classes, legal holds, a dry-run default and measured counts, plus a scheduled
   expiry sweep.

8. **Honest diagnostics (F-EVID-001).** Nine distinct states; `runtime_verified` set
   only after a real round-trip.

### Two P0 defects REC-03 found itself

**F-SEC-007 — legally binding consent fields were being filled.** The Architect asked
whether the backend actually proposes or fills `consent_given`. Measured rather than
read: the REC-02 guard `password|otp|captcha|signature|pin` does **not** match
`consent`, `consent_given`, `declaration`, `i_agree` or `accept_terms` — all were
**FILLED** — and the REC-02 verification script asserted only that `notes` was blocked,
so a consent checkbox was filled and the run still reported **PASS**. Now refused at
authoring time and proposal time across every surface, with PDF read-back proof.

**F-SEC-008 — a restored backup handed out live sessions and tokens.** Step 9 of the
mandatory drill failed on its first run: a session cookie captured before the backup
returned HTTP 200 with full document data against the restored workspace. Sessions,
integration tokens and pending fills are now cleared in the restored database only.

Both were found by doing the work the brief asked for rather than by reading code.

---

## 3. Remaining blockers

### 3.1 Open P0 findings (12)

| ID | Batch | Finding |
|---|---|---|
| F-BRW-001 | REC-05 | Native host cannot authenticate to the backend *(auth boundary now resolved; browser runtime unverified)* |
| F-BRW-002 | REC-05 | Inline preview payload does not satisfy the backend schema |
| F-BRW-003 | REC-05 | Native host does not route two actions the background worker sends |
| F-BRW-004 | REC-05 | Inline panel has no profile or document-instance selection |
| F-PKG-004 | REC-05 | Native-host registration points at a placeholder manifest |
| F-DESK-001 | REC-06 | Companion crashes on every insertion attempt |
| F-DESK-002 | REC-06 | Password-control guard is inert |
| F-DESK-003 | REC-06 | ValuePattern insertion is dead code |
| F-DESK-004 | REC-06 | Companion bypasses the shared eligibility engine |
| F-MOB-001 | REC-07 | Mobile upload route does not exist |
| F-MOB-002 | REC-07 | Pairing is auto-confirmed without desktop approval |
| F-MOB-003 | REC-07 | Pairing token is placed in the request URL |

Open findings by batch: REC-05 12 · REC-06 9 · REC-07 15 · REC-08 5 · REC-09 3 ·
REC-10 1.

### 3.2 Verification owed

| Item | Why it is outstanding |
|---|---|
| **Persistence across a genuine Windows restart** | Rebooting the owner's PC was not authorised. Verified instead across separate OS processes and a full application restart (5/5 sampled documents decrypt and match after `launcher.py restart`). **Needs one owner-approved reboot to close.** |
| Browser extension runtime in real Chrome/Edge | Explicitly out of REC-03 scope; also requires loading an extension into a browser profile, which was not authorised |
| Desktop companion / C41 runtime | Does not exist; REC-06 |
| Physical scanner acquisition | No hardware evidence exists in the project |
| Performance baselines on target hardware | Now possible, not taken |
| Packaged distributable, checksums, licence inventory | F-PKG-006, REC-09 |

### 3.3 External gates, not engineering work

DEC-14 written office authorization, IP assignment and privacy review are **unmet and
cannot be satisfied by any batch**. They have lead time and should proceed in parallel
with REC-04 and REC-05.

### 3.4 Honest limitations carried forward

- **Physical deletion is not guaranteed.** SSD wear-levelling, copy-on-write
  filesystems and shadow copies mean retention removes references and ciphertext, not
  necessarily every physical byte. No guarantee is claimed anywhere.
- **Historical backups still hold deleted data.** An archive written before a deletion
  retains what was deleted afterwards. Archive rotation is an owner policy, not a
  product feature.
- **DPAPI is current-user scope.** Losing the Windows profile still destroys the DPAPI
  copy of the key. The passphrase recovery path exists precisely for this, and is the
  reason it is drilled rather than described.
- **There is no second-party key escrow.** If the owner loses both the DPAPI key and
  the recovery passphrase, the data is unrecoverable by design.
- **Tests share one data directory** (F-TEST-005), so order-dependence remains
  possible until REC-05 addresses it.

---

## 4. Governance record

**C41 — System-wide Windows Autofill & Quick Insert** was added to the register under
the Main Architect's decision: P0, in scope, weight 5, implementation score **0.00**,
state Defective / Not operational, batch **REC-06**. It is **not marked implemented**,
and nothing in REC-03 implements it. C01–C40, U01–U22, DEC-01–15 and every existing
finding ID are preserved unchanged.

The brief's stated post-decision baseline — Overall 119/180 = 66.1 %, Core MVP
110/145 = 75.9 % — reconciles exactly against the accepted REC-02 matrix before any
REC-03 work is counted. The figures in §1 are that baseline **plus** REC-03's delivered
work.

---

## 5. Recommended next batch

REC-04 as the roadmap defines it. The highest-value work now visible, in order:

1. **REC-05 — browser extension and native host.** The authentication boundary is
   built and tested; four P0 findings and one packaging P0 stand between it and a
   working headline feature. This is the cheapest remaining path to a capability a user
   can see.
2. **REC-06 — desktop companion and C41.** Four P0 findings; the shared contract it
   must consume already exists.
3. **REC-07 — mobile capture.** Three P0 findings including an auto-confirmed pairing.
4. **F-TEST-005** early in whichever batch comes first — every verification claim rests
   on the suite.

**Stopping here for Main Architect acceptance.** No REC-04 work has been started and no
production readiness is declared.
