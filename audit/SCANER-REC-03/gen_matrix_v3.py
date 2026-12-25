# -*- coding: utf-8 -*-
"""Build the REC-03 capability matrix from the accepted REC-02 matrix.

Preserves every C01-C40 row and column, appends the approved C41, and adds
four REC-03 columns. Scores change only where REC-03 delivered the work the
REC-02 'Remaining work' column named, never because a test went green.
"""
import csv, io

SRC = "audit/SCANER-REC-02/04-SCANER-Master-Capability-Matrix-v2.csv"
DST = "audit/SCANER-REC-03/05-SCANER-Master-Capability-Matrix-v3.csv"

# capability -> (new state, new score, new verification state,
#                rec03 tier, rec03 windows state, evidence, change)
UPDATES = {
    "C31": (None, None,
            "Runtime verified (Windows): keyed engine, cipher_version and "
            "integrity assertions exercised against a live SQLCipher database",
            "R", "Runtime verified",
            "db/sqlcipher.py assert_encrypted (cipher_version 4.22.0 community, "
            "keyed True, integrity_check ok; wrong key raises SqlCipherError "
            "without echoing the key); evidence/migrations.txt section 3; "
            "db/session.py creator asserts on first connect",
            "F-DATA-007 canonical storage keys (core/storage_keys.py + "
            "migration a1b2c3d4e5f6); F-SEC-005 SQLCipher availability and "
            "integrity assertion; F-SEC-006 key containment and scrubbing. "
            "Score already 1.00 and unchanged; verification tier raised S->R."),
    "C34": ("Complete", "1.00",
            "Runtime verified (Windows): nine-step backup and recovery drill "
            "passed end to end, including recovery without DPAPI",
            "R", "Runtime verified",
            "evidence/recovery-drill-run.txt (9/9); modules/admin/backup.py; "
            "modules/admin/retention.py; tests/test_backup_restore.py 18 "
            "passed; tests/test_rec03_security.py retention and legal-hold "
            "tests; jobs/worker.py maybe_sweep",
            "F-DATA-001/002/003/005 (consistent encrypted snapshot, wrapped "
            "key recovery, authenticated manifest, destination outside the "
            "vault, isolated restore) and F-DATA-004/006 (real policy "
            "retention, legal holds, dry-run, expiry sweep). Every item the "
            "REC-02 'Remaining work' column named is delivered and measured. "
            "Score 0.00 -> 1.00."),
    "C35": ("Complete", "1.00",
            "Test verified (Windows): MFA enrolment, verification, replay "
            "refusal, recovery codes, reset and session gating; scoped-token "
            "authorization. Live-server MFA enrolment not exercised.",
            "T", "Test verified",
            "modules/identity_access/mfa.py (stdlib RFC 6238 TOTP, no new "
            "dependency); migration b2c3d4e5f6a7 (user_mfa, "
            "sessions.mfa_satisfied); tests/test_rec03_security.py 27 passed; "
            "modules/integration/tokens.py authenticate() re-checks "
            "membership, role and account status on every request",
            "F-SEC-003 MFA implemented rather than deferred, per the brief's "
            "instruction not to weaken the approved PRD. Score 0.50 -> 1.00. "
            "Not raised to runtime-verified: no live-session enrolment run."),
    "C36": ("Complete", "1.00",
            "Runtime verified (Windows): DPAPI protect/unprotect measured in "
            "separate processes; diagnostics report measured state",
            "R", "Runtime verified",
            "evidence/dpapi-key-management.json (296-byte wrapped blob, raw "
            "key absent from the file, identical key retrieved in a second "
            "process, probe_performed true); core/crypto.py PROVIDER_ORDER and "
            "key_management_status; modules/system/router.py STATE_VOCABULARY; "
            "modules/forms/router.py _check_bearer fail-closed",
            "F-SEC-002 (DPAPI wired into real key retrieval with documented "
            "precedence and no silent regeneration), F-SEC-001 (fail-closed "
            "bearer check) and F-EVID-001 (diagnostics measured, not "
            "hardcoded). Score 0.50 -> 1.00."),
    "C38": ("Partial", "0.50",
            "Test verified (Windows): one scoped-token service boundary with "
            "issue, authenticate, revoke and expiry, shared by four clients",
            "T", "Test verified",
            "modules/integration/{tokens,contract,router}.py; migration "
            "b2c3d4e5f6a7 (integration_tokens, pending_fills); "
            "tests/test_rec03_security.py; tests/test_extension.py 3 passed "
            "(401 without a token, success with one, immediate revocation)",
            "F-SEC-004 persistent scoped tokens and pending fills. A single "
            "boundary now serves the browser extension, native host, desktop "
            "companion and Quick Insert, with no duplicate eligibility "
            "engine. Score 0.00 -> 0.50; the platform itself stays deferred."),
    "C25": (None, None, None, "B", "Not operational",
            "modules/forms/router.py _check_bearer and extension_preview/"
            "confirm now authenticate through modules/integration/tokens.py; "
            "tests/test_extension.py proves token-only requests work and "
            "untokened ones are refused",
            "F-BRW-001's authentication boundary is resolved, but the browser "
            "runtime is explicitly out of REC-03 scope and has no runtime "
            "evidence of any kind. Score deliberately unchanged at 0.00: the "
            "capability is still not operational for a user."),
    "C27": (None, None, None, "R", "Runtime verified",
            "modules/forms/field_policy.py; evidence/core-workflow-run.txt "
            "step 7 (read-back: mapped field filled, consent field unset); "
            "tests/test_forms.py",
            "F-SEC-007 (new): sensitive and legally binding fields are now "
            "refused at template-authoring time and at proposal time. Score "
            "unchanged at 1.00."),
    "C20": (None, None, None, "R", "Runtime verified",
            "evidence/core-workflow-run.txt steps 4-5 (3 fields simulated-"
            "verified, 4 left unverified, 3/4 eligible); shared _readiness "
            "engine reused by the integration boundary",
            "No implementation change. Verified through the strengthened "
            "workflow script, which no longer promotes OCR alternatives."),
}

DEFAULT_EVIDENCE = "No REC-03 change; see the REC-02 evidence column."
DEFAULT_CHANGE = ("Out of REC-03 scope (security, data integrity and the "
                  "shared autofill foundation). Carried forward unchanged.")

C41 = {
    "Capability ID": "C41",
    "Capability area": "System-wide Windows autofill and quick insert",
    "PRD priority": "P0",
    "Release scope": "In scope",
    "Weight": "5",
    "Implementation state": "Defective",
    "Score": "0.00",
    "Verification state": "Not operational",
    "Primary evidence": ("app/desktop/ (tkinter/comtypes companion skeleton); "
                         "no focused-field detection, no Fill This Field, no "
                         "Fill All Matched Fields, no global shortcut, no "
                         "application mappings, no controlled clipboard "
                         "fallback"),
    "Remaining work": ("Windows UI Automation focused-field detection; "
                       "verified-profile suggestions; Fill This Field; Fill "
                       "All Matched Fields; global shortcut; per-application "
                       "mappings; controlled clipboard fallback; then Windows "
                       "runtime validation"),
    "REC-02 verification tier": "N",
    "REC-02 Windows verification state": "Not applicable (added after REC-02)",
    "REC-02 Windows evidence": "Not applicable; this capability was approved in REC-03.",
    "REC-02 implementation change": "Not applicable; added in REC-03.",
    "REC-03 verification tier": "B",
    "REC-03 Windows verification state": "Not operational",
    "REC-03 evidence": ("None. The shared service boundary in "
                        "modules/integration/ is the foundation C41 will "
                        "consume, but no C41 behaviour exists or was run."),
    "REC-03 implementation change": ("Added to the register under the Main "
                                     "Architect's governance decision. "
                                     "Implementation score 0.00, assigned to "
                                     "batch REC-06. NOT implemented in "
                                     "REC-03, as instructed."),
}

rows = list(csv.DictReader(io.open(SRC, encoding="utf-8")))
assert len(rows) == 40, len(rows)
fields = list(rows[0].keys()) + ["REC-03 verification tier",
                                 "REC-03 Windows verification state",
                                 "REC-03 evidence",
                                 "REC-03 implementation change"]
for row in rows:
    cid = row["Capability ID"]
    state, score, verif, tier, winstate, evidence, change = UPDATES.get(
        cid, (None, None, None, row["REC-02 verification tier"],
              "Carried forward (" + row["REC-02 Windows verification state"]
              + ")", DEFAULT_EVIDENCE, DEFAULT_CHANGE))
    if state:
        row["Implementation state"] = state
    if score:
        row["Score"] = score
    if verif:
        row["Verification state"] = verif
    row["REC-03 verification tier"] = tier
    row["REC-03 Windows verification state"] = winstate
    row["REC-03 evidence"] = evidence
    row["REC-03 implementation change"] = change

rows.append({k: C41.get(k, "") for k in fields})

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)

def totals(subset):
    weight = sum(int(r["Weight"]) for r in subset)
    score = sum(int(r["Weight"]) * float(r["Score"]) for r in subset)
    return score, weight, (100 * score / weight if weight else 0)

core = [r for r in rows if r["Release scope"].strip() == "In scope"]
print(f"rows written: {len(rows)}")
s, w, p = totals(rows);  print(f"OVERALL   {s:.1f}/{w} = {p:.1f}%")
s, w, p = totals(core);  print(f"CORE MVP  {s:.1f}/{w} = {p:.1f}%")

RUNTIME = {"R": 1.0, "T": 0.5, "S": 0.0, "N": None, "B": 0.0, "F": 0.0}
def coverage(subset):
    rel = [r for r in subset if RUNTIME[r["REC-03 verification tier"]] is not None]
    weight = sum(int(r["Weight"]) for r in rel)
    got = sum(int(r["Weight"]) * RUNTIME[r["REC-03 verification tier"]] for r in rel)
    strict = sum(int(r["Weight"]) for r in rel
                 if r["REC-03 verification tier"] == "R")
    return got, strict, weight
g, st, w = coverage(rows)
print(f"RUNTIME EVIDENCE (overall):  runtime-only {st}/{w} = {100*st/w:.1f}%; "
      f"incl. test-verified {g}/{w} = {100*g/w:.1f}%")
g, st, w = coverage(core)
print(f"RUNTIME EVIDENCE (core MVP): runtime-only {st}/{w} = {100*st/w:.1f}%; "
      f"incl. test-verified {g}/{w} = {100*g/w:.1f}%")
