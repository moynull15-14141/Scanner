# 07 — SCANER REC-03 Windows Runtime Verification Matrix

**Environment:** Windows 10 Pro 19045 (not elevated) · Python 3.12.13
(`src/app/backend/.venv`) · Node v24.15.0 / npm 11.12.1 via fnm · SQLCipher 4.22.0
community · Tesseract 5.4.0.20240606 (workspace-local, ben+eng+osd)
**Branch:** `recovery/REC-03` · **Baseline:** `8cae0a5`

## Verification tiers

| Tier | Meaning |
|---|---|
| **R** Runtime verified | Exercised against a live Windows HTTP server or a real OS facility, with recorded output |
| **T** Test verified | Exercised by the automated suite on Windows |
| **S** Source-only | Code read; not executed in this batch |
| **B** Blocked / not operational | Cannot be exercised; capability does not function |
| **N** Not applicable | Deferred or out of scope |

State vocabulary used by the product's own diagnostics
(`modules/system/router.py STATE_VOCABULARY`): Implemented · Source-only ·
Test verified · Runtime verified · Partial · Environment-blocked · Failed ·
Not operational · Not applicable.

---

## 1. Mandatory verification (§11) — exact commands and results

| # | Requirement | Command | Result |
|---|---|---|---|
| 1 | Full backend regression suite | `./.venv/Scripts/python.exe -m pytest tests -q` | **93 passed**, 116.67 s (saved run 123.81 s) — `evidence/backend-test-suite.txt` |
| 2 | Frontend typecheck | `npx tsc --noEmit` (PowerShell) | **TYPECHECK OK** |
| 3 | Frontend production build | `npm run build` (PowerShell) | **✓ built in 2.32 s**, 46 modules, `dist/index.html` + assets |
| 4 | Fresh database migration | `alembic upgrade head` on an empty **encrypted** workspace | exit 0, 2 s, **35 tables**, revision `b2c3d4e5f6a7`, `cipher_version 4.22.0 community` |
| 5 | Existing-data upgrade | `alembic upgrade head` on a reconstructed pre-REC-03 copy of the REC-02 workspace | exit 0, 1 s, **7 keys rewritten, 0 skipped**, 0 backslashes remaining, **5 objects decrypt and match their recorded hash, 0 failed** |
| 6 | Live synthetic core workflow | `verify_core_workflow.py --i-understand-this-is-synthetic` | **8/8 steps passed** against the live server on `127.0.0.1:8765` |
| 7 | Encrypted backup + isolated restore drill | `recovery_drill.py --i-understand-this-is-synthetic` | **9/9 steps passed** |
| 8 | Recovery without the original DPAPI storage | drill steps 4–6 | wrong passphrase refused; both keys recovered from the archive; restored app started on recovered keys only |
| 9 | Archive tampering and corruption rejection | `pytest tests/test_backup_restore.py` | corrupted ciphertext, modified manifest, missing object, missing database, unsafe entry, truncation — all rejected |
| 10 | Retention and legal-hold tests | `pytest tests/test_security_hardening.py tests/test_rec03_security.py` | passed with a real held document and a real expired document |
| 11 | Scoped-token authentication and authorization | `pytest tests/test_extension.py tests/test_rec03_security.py` | passed; token-only requests succeed with no session cookie |
| 12 | Missing / expired / revoked / replayed / wrong-scope token rejection | `pytest tests/test_rec03_security.py` | every path rejected with a distinct code |
| 13 | Workspace isolation and stale-confirmation tests | `pytest tests/test_rec03_security.py` | passed; atomic single-use consumption |
| 14 | Sensitive-field blocking | `pytest tests/test_forms.py` + live PDF read-back | authoring refused, proposal blocked, **consent field unset in the output PDF** |
| 15 | MFA tests | `pytest tests/test_rec03_security.py` | enrolment, gating, replay refusal, recovery, reset |
| 16 | SQLCipher runtime check | `assert_encrypted` against a live keyed database | `cipher_version 4.22.0 community`, `keyed True`, `integrity_check ok`; wrong key raises without leaking the key |
| 17 | DPAPI runtime check | two-process protect/unprotect probe | identical key retrieved across processes; raw key absent from the 296-byte blob — `evidence/dpapi-key-management.json` |
| 18 | Restart persistence | `launcher.py restart` then re-authenticate and re-verify | server restarted (pid 14788 → 5480); 16 documents, 4 profiles, 100 audit records intact; **5/5 sampled documents decrypt and match their recorded hash** — `evidence/restart-persistence.txt` |

> **The F-DATA-007 regression failure is corrected through actual functional
> implementation**, not by normalising the manifest: see requirement 5 above and
> deliverable 02.

### Not performed

| Item | Reason |
|---|---|
| Persistence across a **genuine Windows restart** | Rebooting the owner's PC was not authorised. Verified across separate OS processes and a full application restart instead. **Owner-pending.** |
| Any browser or desktop autofill runtime | Explicitly out of REC-03 scope. |
| Physical secure erasure | Not claimable without evidence; documented as a limitation. |

---

## 2. Core workflow, step by step (live server)

`evidence/core-workflow-run.txt` — all eight steps against `http://127.0.0.1:8765`.

```
PASS  0. authenticate (synthetic workspace only)      role=admin workspace='REC-03 Synthetic Verification Workspace'
PASS  1. import (immutable original, hash recorded)   sha256=2a6f770cbb24... verified byte-identical
PASS  2. scan correction (derivative, original untouched)  original immutable (hash re-verified)
PASS  3. OCR of the CORRECTED version (ben+eng)       words=36 mean_confidence=91.6 ground-truth values present
PASS  4. field review (SIMULATED human verification)  SIMULATED-verified=3 left_unverified(uncertain)=4
PASS  5. profile from verified identity + readiness   eligible=3/4 (unverified correctly excluded)
PASS  6. PDF operation (image_to_pdf, confirmed output)  pending confirmed once, replay refused
PASS  7. form filling (read-back verified)            read-back full_name OK; notes empty; consent unset; proposed=1 blocked=1

8/8 steps passed (8 attempted)
```

### Weaknesses corrected in the script (§10)

| Requirement | How it is met |
|---|---|
| Refuse non-approved or non-synthetic workspaces | Runs only with `--i-understand-this-is-synthetic`; refuses otherwise with a printed warning |
| Use exact document, version and job-result identifiers | Exact ids throughout; `result_for_job()` filters candidates on their own `job_id` and errors on anything but one match |
| Never select the first item of an unrelated list | No `[0]` selection from any listing anywhere in the script |
| Carry corrected versions into OCR and extraction | `state["corrected_version"]` is passed as `version_id` to the OCR job and the PDF operation; the OCR result's `version_id` is asserted to match |
| Validate against synthetic ground truth | Fixture hash checked against the corpus; OCR text asserted to contain the expected surname, given names and document number |
| Clearly identify simulated human verification | Step 4 is titled "SIMULATED human verification" and reports `SIMULATED-verified=` |
| Never promote uncertain OCR alternatives | A field with no resolved value is left unverified; `alternatives[0]` is never taken (the REC-02 script did take it) |
| Assert original immutability by hash comparison | The original is re-fetched **by exact version id** through `/preview` and re-hashed, plus the server-side `/integrity` report is asserted `all_match` |
| Require successful pending-output confirmation | Step 6 proves the pending preview exists, that no document id is published before confirmation, that confirmation succeeds, that a second confirmation is refused (`pdf.no_pending`), and that the confirmed document is byte-identical to the preview |
| PDF field read-back with expected values | Step 7 reads the output PDF back and compares values |
| Forbidden and unverified fields remain unfilled | Step 7 asserts `notes` empty and `consent` unset, and that the consent mapping is refused at authoring time |

---

## 3. Capability verification states after REC-03

Per-capability detail, including evidence strings, is in
`05-SCANER-Master-Capability-Matrix-v3.csv` columns *REC-03 verification tier*,
*REC-03 Windows verification state* and *REC-03 evidence*.

| Tier | Capabilities |
|---|---|
| **R** Runtime verified (14) | C01, C02, C07, C13, C16, C19, **C20**, C21, C26, **C27**, **C31**, **C34**, **C36**, C39 |
| **T** Test verified (16) | C03, C05, C06, C09, C10, C11, C14, C17, C18, C23, C24, C29, C30, C32, **C35**, **C38** |
| **S** Source-only (5) | C04, C08, C15, C37, C40 |
| **B** Not operational (2) | **C25**, **C41** |
| **N** Not applicable (4) | C12, C22, C28, C33 |

Capabilities in bold changed tier or score in REC-03.

### Runtime evidence coverage — reported separately from implementation score

| Measure | Overall | Core MVP (in scope) |
|---|---|---|
| Runtime-verified weight only | **70 / 169 = 41.4 %** | **70 / 145 = 48.3 %** |
| Including test-verified weight at 0.5 | **104 / 169 = 61.5 %** | **95 / 145 = 65.5 %** |

REC-02 finished at 37.1 % weighted runtime (74.3 % including test-verified) over the
40-capability register. The denominators changed with C41's addition, so the two
batches' percentages are not directly comparable; the count of runtime-verified
capabilities rose from 13 to 14, and C34 moved from **TEST FAILS on Windows** to
**Runtime verified**.
