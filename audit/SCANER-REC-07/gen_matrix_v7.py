# -*- coding: utf-8 -*-
"""Build the REC-07 capability matrix from the accepted REC-06 matrix.

Methodology unchanged since REC-02, as section 12 requires:

    weights          P0=5, P1=3, P2=2, P3=1
    scores           Complete 1.00, Partial 0.50, Missing/Defective 0.00
    coverage         runtime-only    = weight at tier R
                     runtime or test = weight at tier R or T
                     denominator     = total capability weight, all 41 rows

Release-scope classifications are untouched. No weight, score definition or
verification definition is changed, and nothing is proposed here; section 12
says to report any proposed scoring change separately, and this batch
proposes none.

Two things about this batch's numbers are worth saying before the numbers
appear, because both look like under-reporting and neither is.

**Only one row moves.** C05, the desktop scanner connector, goes from
Defective 0.00 to Partial 0.50. Everything REC-07 built lands in C05 and
C06, and C06 was already at 0.50 for a mobile channel that existed; the
scoring scale has no step between 0.50 and 1.00, so a channel that went
from present-but-broken to working-but-unverified-against-a-phone cannot be
shown as movement in this scale. That is a limit of the scale, recorded
rather than worked around by inventing a step.

**No verification tier moves.** Section 12 forbids upgrading a capability to
runtime-verified because one adapter or synthetic fixture passed. The
synthetic scanner adapter is exercised end to end and the real WIA path
reaches COM, enumerates and reports its state honestly -- but no page has
come off a physical scanner and no phone has paired, so C05 and C06 stay at
tier T. Runtime coverage therefore reads exactly as it did in REC-06, which
is the true statement about this environment.
"""
import csv
import io
import json

SRC = "audit/SCANER-REC-06/06-SCANER-Master-Capability-Matrix-v6.csv"
DST = "audit/SCANER-REC-07/06-SCANER-Master-Capability-Matrix-v7.csv"
SCANNER_JOURNEY = "audit/SCANER-REC-07/evidence/scanner-journey.json"
MOBILE_JOURNEY = "audit/SCANER-REC-07/evidence/mobile-journey.json"

#: Each item C05's 'Remaining work' column named, and the observation that
#: covers it. Asserted against the journey files: a claim with no passing
#: observation behind it stops this script.
C05_SCOPE = {
    "Repair device selection":
        "2. the operator selects a device by the identifier discovery gave",
    "Correct image-format GUID":
        "9. the acquired image's real format is validated by signature",
    "Pass paper and duplex to the adapter":
        "    requested settings and applied settings are both recorded, "
        "separately",
    "Add progress":
        "8. progress is observable while it runs",
    "Add cancellation":
        "    the job is caught while actually running",
}

#: The one item C05 still asks for, and why it is not claimed.
C05_BLOCKED = (
    "Hardware test with recorded make and model. No device of WIA class "
    "Image is attached to this machine and the Windows Image Acquisition "
    "service is stopped. What was measured against real WIA is that the "
    "adapter reaches COM, enumerates, returns an empty list and says why "
    "-- which is F-SCAN-006's subject and is recorded as verified -- and "
    "that two absent identifiers are refused rather than substituted. No "
    "page has been acquired from physical hardware, TWAIN remains "
    "explicitly unsupported under section 5.6, and that is why this row is "
    "Partial at tier T rather than Complete at tier R.")

#: capability -> (state, score, verification state, tier, windows state)
UPDATES = {
    "C05": (
        "Partial", "0.50",
        "Test-verified and runtime-verified against the synthetic adapter "
        "and against live WIA discovery; physical acquisition "
        "environment-blocked",
        "T", "Hardware unverified"),
}

REMAINING = {
    "C05": ("Hardware acquisition from a named scanner with its make and "
            "model recorded (F-SCAN-001, F-SCAN-002, F-SCAN-004, all "
            "partially resolved and counted as unresolved); a two-device "
            "selection test; a real TWAIN adapter, or the explicit "
            "unsupported status retained under section 5.6. Every code "
            "defect the v6 row named is corrected. Deliverable 09 is the "
            "owner's checklist for the hardware half."),
    "C06": ("Email, watched-folder and cloud channels remain post-pilot. "
            "Desktop clipboard image import is named in REC-07 section 3 "
            "and is not implemented; registered as F-INT-001 for REC-08 "
            "rather than quietly delivered or quietly dropped. The mobile "
            "channel's remaining step is a transfer from a real phone on "
            "an approved network (F-MOB-004, F-MOB-006, F-MOB-007, all "
            "partially resolved)."),
}

EVIDENCE = {
    "C05": ("Rebuilt around a shared adapter interface "
            "(scanner/adapters.py) with three adapters that are kept "
            "distinguishable: a synthetic one that writes 'SYNTHETIC SCAN "
            "-- NOT A REAL DOCUMENT' on every page and reports "
            "hardware=false, a real WIA adapter, and a TWAIN adapter that "
            "refuses honestly with 501 scanner.twain_not_implemented "
            "rather than pretending. Acquisition is a job on the existing "
            "worker, so it does not hold an HTTP worker while paper moves, "
            "and it publishes progress and honours cancellation through "
            "the existing jobs API. Settings are validated against the "
            "selected device before a job exists, so an unsupported "
            "setting is a 422 naming it rather than a silent substitution. "
            "Evidence: tests/test_scanner.py, 28 passed, 0 skipped -- "
            "including one that runs against live COM; "
            "evidence/scanner-journey.json, 26 observations, 0 failed, "
            "with the hardware steps recorded as blocked rather than "
            "passed; evidence/device-security.json, which covers the "
            "scanner requirements of sections 5.1 to 5.4 by requirement. "
            "Four defects found in the real WIA path that its tests could "
            "not see are registered as F-SCAN-007 through F-SCAN-010."),
    "C06": ("The mobile channel was rebuilt as a separate, narrowly scoped "
            "capture service (mobile/capture_app.py): ten routes, no "
            "session handling, and nothing of the main backend reachable "
            "from it, so section 6.1's 'do not expose the complete "
            "backend' is structural rather than a flag. Transport is "
            "HTTPS with a workspace CA and a short-lived leaf issued "
            "before the listener starts, with no plaintext fallback. "
            "Pairing is two secrets, not one: the QR carries a request "
            "secret that can only ask, and approval on the desktop mints a "
            "separate capture credential staged for the phone's next poll "
            "-- so 'a QR code is not permission to access the document "
            "vault' is enforced by them being different secrets. Accepted "
            "captures enter the existing intake pipeline and remain "
            "unverified and unattached. Evidence: tests/test_mobile.py 44 "
            "passed, tests/test_qr.py 23 passed, tests/test_rec04_intake.py "
            "12 passed; evidence/mobile-journey.json, 49 observations, 0 "
            "failed, including a client that does not trust the CA being "
            "refused, a real one-minute capture-window expiry, and "
            "revocation that cannot be approved back into life. The score "
            "does not move because the other channels are still absent and "
            "the scale has no step between 0.50 and 1.00."),
}

DEFAULT_EVIDENCE = "No REC-07 change; see the REC-06 evidence column."
DEFAULT_CHANGE = ("Out of REC-07 scope (physical scanners, mobile capture "
                  "and secure device integration). Carried forward "
                  "unchanged.")

CHANGES = {
    "C05": ("The connector was replaced, not repaired. Device identifiers "
            "are now the same thing on both sides of the API -- discovery "
            "publishes them and acquisition accepts them, routed by the "
            "prefix before the colon -- and there is no path left that "
            "falls back to the first available scanner."),
    "C06": ("Transfer moved off the main backend onto its own capture "
            "service, the single pairing token became a request secret and "
            "a capture credential, and terminal pairing states became "
            "terminal."),
    "C41": ("Unchanged by REC-07. The companion's 94 tests pass and no "
            "regression was demonstrated."),
    "C25": ("Unchanged by REC-07. The browser matcher's 31 tests pass. "
            "F-BRW-017, F-BRW-018 and F-BRW-019 are carried forward to "
            "REC-08 as section 11 requires; twenty successful Chrome "
            "permission observations would still not by themselves close "
            "F-BRW-018."),
}

NOT_ADVANCED = {
    "C12": "Advanced retrieval remains unassigned to a batch.",
    "C22": "Relationships and groups remain unassigned to a batch.",
    "C28": "Internal form builder remains unassigned to a batch.",
    "C33": "Review signatures and approvals remain unassigned to a batch.",
}

with io.open(SRC, encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))
assert len(rows) == 41, len(rows)

BASELINE = {r["Capability ID"]: (r["Score"], r["REC-06 verification tier"])
            for r in rows}

fields = list(rows[0].keys()) + [
    "REC-07 verification tier", "REC-07 Windows verification state",
    "REC-07 evidence", "REC-07 implementation change",
]

for row in rows:
    cid = row["Capability ID"]
    state, score, verif, tier, winstate = UPDATES.get(
        cid, (None, None, None, row["REC-06 verification tier"],
              "Carried forward ("
              + row["REC-06 Windows verification state"] + ")"))
    if state:
        row["Implementation state"] = state
    if score:
        row["Score"] = score
    if verif:
        row["Verification state"] = verif
    if cid in REMAINING:
        row["Remaining work"] = REMAINING[cid]
    row["REC-07 verification tier"] = tier
    row["REC-07 Windows verification state"] = winstate
    row["REC-07 evidence"] = EVIDENCE.get(cid, DEFAULT_EVIDENCE)
    row["REC-07 implementation change"] = CHANGES.get(
        cid, NOT_ADVANCED.get(cid, DEFAULT_CHANGE))

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)


def totals(subset, score_of=lambda r: float(r["Score"])):
    weight = sum(int(r["Weight"]) for r in subset)
    score = sum(int(r["Weight"]) * score_of(r) for r in subset)
    return score, weight, (100 * score / weight if weight else 0)


def coverage(subset, tier_of):
    weight = sum(int(r["Weight"]) for r in subset)
    runtime = sum(int(r["Weight"]) for r in subset if tier_of(r) == "R")
    either = sum(int(r["Weight"]) for r in subset if tier_of(r) in ("R", "T"))
    return runtime, either, weight


def report(label, subset, tier_of):
    runtime, either, weight = coverage(subset, tier_of)
    print(f"  {label:<10} runtime-only {runtime}/{weight} = "
          f"{100 * runtime / weight:.1f}%; runtime or test "
          f"{either}/{weight} = {100 * either / weight:.1f}%")


core = [r for r in rows if r["Release scope"].strip() == "In scope"]
print(f"rows written: {len(rows)}   ->  {DST}")

print()
print("ACCEPTED REC-06 BASELINE (the figures REC-07 builds on)")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(
        subset, lambda r: float(BASELINE[r["Capability ID"]][0]))
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, lambda r: BASELINE[r["Capability ID"]][1])

print()
print("IMPLEMENTATION -- REC-07")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(subset)
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")

print()
print("VERIFICATION COVERAGE -- REC-07")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, lambda r: r["REC-07 verification tier"])

print()
print("Tier distribution by weight:")
for column, name in (("REC-06 verification tier", "REC-06"),
                     ("REC-07 verification tier", "REC-07")):
    distribution = {}
    for row in rows:
        distribution[row[column]] = (distribution.get(row[column], 0)
                                     + int(row["Weight"]))
    print(f"  {name}: "
          + str({t: distribution[t] for t in ("R", "T", "S", "N", "B", "F")
                 if distribution.get(t)}))

below = [(r["Capability ID"], r["Score"]) for r in rows
         if float(r["Score"]) < 1.0]
print()
print(f"capabilities changed this batch: {sorted(UPDATES)}")
print(f"still below 1.00 ({len(below)}): {below}")

# -- C05's claim, checked against the journeys rather than asserted --------
observed = {}
for path in (SCANNER_JOURNEY, MOBILE_JOURNEY):
    for step in json.load(io.open(path, encoding="utf-8"))["steps"]:
        observed[step["step"]] = step["passed"]
missing = {item: step for item, step in C05_SCOPE.items()
           if not observed.get(step)}
assert not missing, ("C05 claims scope with no passing observation behind "
                     f"it: {missing}")
print()
print("C05 SCOPE, ITEM BY ITEM (from the v6 row's own 'Remaining work')")
for item, step in C05_SCOPE.items():
    print(f"  PASS  {item}")
    print(f"        <- {step}")
print()
print("C05 item NOT claimed:")
print("  " + C05_BLOCKED)

# The accepted baseline, asserted rather than retyped.
overall, weight, _ = totals(
    rows, lambda r: float(BASELINE[r["Capability ID"]][0]))
core_score, core_weight, _ = totals(
    core, lambda r: float(BASELINE[r["Capability ID"]][0]))
assert abs(overall - 150.5) < 1e-9, overall
assert abs(core_score - 140.0) < 1e-9, core_score
runtime, either, _ = coverage(rows,
                              lambda r: BASELINE[r["Capability ID"]][1])
assert (runtime, either) == (110, 163), (runtime, either)
print()
print("the accepted REC-06 baseline is reproduced exactly: 150.5/180 "
      "overall, 140/145 core, runtime 110/180, runtime-or-test 163/180")
