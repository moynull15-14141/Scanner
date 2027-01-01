# -*- coding: utf-8 -*-
"""Build the REC-05 capability matrix from the accepted REC-04 matrix.

Methodology unchanged from REC-02 through REC-04, deliberately: the brief
requires consistent implementation and verification denominators across
batches, so the weights, the score vocabulary and the tier-to-coverage mapping
are exactly as before.

    weights          P0=5, P1=3, P2=2, P3=1
    scores           Complete 1.00, Partial 0.50, Missing/Defective 0.00
    coverage         runtime-only    = weight at tier R
                     runtime or test = weight at tier R or T
                     denominator     = total capability weight, all 41 rows

A score moves only where this batch delivered the work the previous matrix's
'Remaining work' column named. It is never raised because a suite went green:
a score is a statement about the capability, not about the tests.

Two things this batch had to be careful about.

**C25 is the only score that moves.** It is tempting to raise C38 as well --
the integration platform gained discovery, invalidation, a published policy and
the browser session endpoints, and all of it was exercised by a real browser.
But C38 is 'Integration and developer platform', and the rest of it (the
documented developer surface) is untouched. Raising a capability because one
part of it was finished is how a matrix comes to describe a product nobody
has.

**C41 does not move at all**, and its phase assignment is reconciled rather
than reinterpreted. See PHASE_RECONCILIATION below.
"""
import csv
import io

SRC = "audit/SCANER-REC-04/06-SCANER-Master-Capability-Matrix-v4.csv"
DST = "audit/SCANER-REC-05/06-SCANER-Master-Capability-Matrix-v5.csv"


def _prior_scores():
    """Each capability's score as the accepted REC-04 matrix recorded it.

    Read from that file rather than restated here, so this script cannot
    quietly disagree with the matrix it continues.
    """
    with io.open(SRC, encoding="utf-8") as handle:
        return [(r["Capability ID"], r["Score"]) for r in csv.DictReader(handle)]


#: Section 2 of the brief: "Reconcile the inconsistent C41 phase assignment in
#: governance documents without removing its approved system-wide autofill
#: scope."
#:
#: The inconsistency, located: the accepted capability matrices (v3 and v4)
#: carry C41 against **REC-06**, as does the REC-03 autofill service contract,
#: which records desktop_companion and quick_insert as "out of scope (C41,
#: REC-06)". Three prose passages in the REC-04 deliverables instead assign it
#: to **REC-07** (03 §Completion matrix, 09 §G10 and 09 §5.1 table).
#:
#: Reconciled to REC-06, for two reasons rather than one. The authoritative
#: artefact is the capability matrix, and it has said REC-06 since C41 was
#: added. And the assignment is not arbitrary: C41 is system-wide Windows
#: autofill via the UI Automation companion, so it is the desktop companion's
#: capability and cannot be delivered in a batch that does not build the
#: companion. REC-07 was a drafting slip in REC-04's prose, inconsistent with
#: REC-04's own matrix row.
#:
#: The scope is unchanged: Windows UI Automation focused-field detection,
#: verified-profile suggestions, Fill This Field, Fill All Matched Fields, a
#: global shortcut, per-application mappings and a controlled clipboard
#: fallback all remain in C41, at P0, weight 5, score 0.00.
PHASE_RECONCILIATION = {
    "C41": {
        "assigned_batch": "REC-06",
        "previously_stated_as": ["REC-06 (matrices v3, v4; REC-03 contract)",
                                 "REC-07 (REC-04 deliverables 03 and 09)"],
        "scope_changed": False,
        "score_changed": False,
    },
}

# capability -> (new state, new score, new verification state,
#                rec05 tier, rec05 windows state, evidence, change)
UPDATES = {
    "C25": (
        "Complete", "1.00",
        "Runtime verified in both supported browsers: the operator journey "
        "driven end to end in Chrome 159 and Edge 159, with the filled "
        "controls read back out of the live DOM",
        "R", "Runtime verified",
        "audit/SCANER-REC-05/evidence/{msedge,chrome}/journey.json -- 60 of 60 "
        "observations in each browser. The journey: SCANER started, synthetic "
        "page opened, panel opened, connected, person searched and selected, "
        "28 controls detected, seven semantic matches checked against the "
        "expected SCANER field, six prohibited classes confirmed blocked, "
        "preview presented, nothing filled before confirmation, confirmation "
        "reporting filled/skipped/blocked/failed, and then the evidence that "
        "matters -- all seven values read back from the controls themselves, "
        "the pre-filled field untouched, no prohibited control populated and "
        "no submit event. Negative scenarios in the same file: a form changed "
        "after preview refused; a preview not surviving navigation or "
        "single-page route change; ambiguous labels offered as a choice; "
        "lookalike controls (username, nickname, company_name, notesignature) "
        "matching nothing; 200 DOM mutations adding no host calls; a stopped "
        "service reported with an actionable error and filling nothing; a "
        "correction remembered per site, versioned, unable to unblock a field, "
        "and removable. Plus tests/test_rec05_browser_contract.py 44 passed "
        "and extension/tests/match.test.mjs 27 passed.",
        "Implemented against the real contract, replacing a 403-line prototype "
        "that had never reached the backend. Closed F-BRW-001 (posted to two "
        "routes that do not exist, with no credential), F-BRW-002 (inline "
        "preview payload did not satisfy the schema), F-BRW-003 (two of four "
        "worker actions unrouted, each reported as an authentication "
        "failure), F-BRW-004 (no person or document-instance selection -- it "
        "had a raw Profile ID text box), F-BRW-005 (Fill Selected Fields not "
        "implemented), F-BRW-006 (a native-host process per DOM mutation), "
        "F-BRW-007 (content script re-injected on every detect), F-BRW-009 "
        "(fingerprint was target and type only, so relabelling a field left "
        "it unchanged) and F-PKG-004 (registration pointed at a manifest full "
        "of REPLACE_WITH placeholders). Twelve further defects and "
        "limitations were found while building and verifying this, and all "
        "twelve are in the register: ten found and fixed inside this batch, "
        "two recorded as disclosed limitations that are NOT closed -- "
        "F-BRW-017, the shipped package's permission bubble being undrivable "
        "by the harness, so the journey ran on a verification build differing "
        "by one manifest key, and F-BRW-018, one Chrome observation in four "
        "where the access grant resolved without an operator decision."),
}

#: Capabilities explicitly NOT advanced, with the reason, so silence is not
#: mistaken for an oversight.
NOT_ADVANCED = {
    "C38": ("Integration and developer platform gained the autofill discovery "
            "endpoint, preview invalidation, the published field policy and "
            "the browser session endpoints, all exercised in a real browser. "
            "Score held at 0.50 all the same: the documented developer surface "
            "this capability also covers is untouched, and raising a "
            "capability because one part of it was finished would describe a "
            "product that does not exist."),
    "C41": ("Not implemented, as instructed since REC-03. Phase assignment "
            "reconciled to REC-06 (see PHASE_RECONCILIATION); approved scope "
            "and P0 weight unchanged."),
    "C39": ("Packaging gained a working, verifying native-host installer and "
            "an uninstaller (F-PKG-004, F-PKG-014, F-PKG-015), which is why "
            "C25 can be runtime verified at all. Score held at 0.50: the "
            "capability also covers distribution, uninstall with data "
            "preservation (F-PKG-005), build checksums and provenance "
            "(F-PKG-006) and supervised shutdown (F-PKG-013), none of which "
            "this batch touched."),
    "C05": "Desktop scanner hardware completion is out of REC-05 scope.",
    "C12": "Advanced retrieval remains unassigned to a batch.",
    "C22": "Relationships and groups remain unassigned to a batch.",
    "C28": "Internal form builder remains unassigned to a batch.",
    "C33": "Review signatures and approvals remain unassigned to a batch.",
}

#: Where this batch finished the work the row still asks for, the ask is
#: replaced. A 'Remaining work' column that still describes finished work is
#: a second way of misreporting completion.
REMAINING = {
    "C25": ("Shipped-package runtime verification of the permission grant "
            "itself (F-BRW-017) and the intermittent Chrome self-resolved "
            "grant (F-BRW-018), both REC-08. Alias-table consolidation "
            "(F-DOC-001) is REC-06."),
}

#: Capabilities whose score did not move but whose evidence did. Silence in
#: this column would read as "nothing happened here", which is not true of
#: either of these.
EVIDENCE = {
    "C39": ("extension/native-host/install-host.ps1 and uninstall-host.ps1: "
            "HKCU-only registration with the owner's explicit authorization, "
            "read back and self-tested through the generated launcher, "
            "-WhatIf listing every change, and the generated files written "
            "under %LOCALAPPDATA%\\SCANER\\native-host so an install "
            "leaves the repository untouched. Exercised by every journey run "
            "in audit/SCANER-REC-05/evidence/. The rest of the capability is "
            "unchanged and unverified."),
    "C38": ("The autofill discovery endpoint, preview invalidation, the "
            "published field policy and the browser session endpoints were "
            "added and exercised through a real browser "
            "(audit/SCANER-REC-05/evidence/*/journey.json) and "
            "tests/test_rec05_browser_contract.py, 44 passed. The documented "
            "developer surface is unchanged."),
}

DEFAULT_EVIDENCE = "No REC-05 change; see the REC-04 evidence column."
DEFAULT_CHANGE = ("Out of REC-05 scope (browser autofill and browser "
                  "integration). Carried forward unchanged.")

with io.open(SRC, encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))

fields = list(rows[0].keys()) + [
    "REC-05 verification tier", "REC-05 Windows verification state",
    "REC-05 evidence", "REC-05 implementation change",
]

for row in rows:
    cid = row["Capability ID"]
    state, score, verif, tier, winstate, evidence, change = UPDATES.get(
        cid, (None, None, None,
              row["REC-04 verification tier"],
              "Carried forward (" + row["REC-04 Windows verification state"]
              + ")", DEFAULT_EVIDENCE,
              NOT_ADVANCED.get(cid, DEFAULT_CHANGE)))
    if state:
        row["Implementation state"] = state
    if score:
        row["Score"] = score
    if verif:
        row["Verification state"] = verif
    if cid in REMAINING:
        row["Remaining work"] = REMAINING[cid]
    row["REC-05 verification tier"] = tier
    row["REC-05 Windows verification state"] = winstate
    row["REC-05 evidence"] = EVIDENCE.get(cid, evidence)
    row["REC-05 implementation change"] = change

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
print()
print("IMPLEMENTATION -- REC-05")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(subset)
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")

TIERS = ("R", "T", "S", "N", "B", "F")


def coverage(subset, column):
    weight = sum(int(r["Weight"]) for r in subset)
    runtime = sum(int(r["Weight"]) for r in subset if r[column] == "R")
    either = sum(int(r["Weight"]) for r in subset if r[column] in ("R", "T"))
    return runtime, either, weight


def report(label, subset, column):
    runtime, either, weight = coverage(subset, column)
    print(f"  {label:<10} runtime-only {runtime}/{weight} = "
          f"{100 * runtime / weight:.1f}%; runtime or test "
          f"{either}/{weight} = {100 * either / weight:.1f}%")


print()
print("VERIFICATION COVERAGE -- REC-05")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, "REC-05 verification tier")

print()
print("VERIFICATION COVERAGE -- REC-04, recomputed from the same rows")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, "REC-04 verification tier")

print()
print("Tier distribution by weight:")
for column, name in (("REC-04 verification tier", "REC-04"),
                     ("REC-05 verification tier", "REC-05")):
    distribution = {}
    for row in rows:
        distribution[row[column]] = (distribution.get(row[column], 0)
                                     + int(row["Weight"]))
    ordered = {tier: distribution.get(tier, 0) for tier in TIERS
               if distribution.get(tier)}
    print(f"  {name}: {ordered}")

PRIOR_SCORES = dict(_prior_scores())
touched = [r["Capability ID"] for r in rows
           if r["Capability ID"] in UPDATES and UPDATES[r["Capability ID"]][1]]
raised = [c for c in touched if float(PRIOR_SCORES[c]) < float(UPDATES[c][1])]
reverified = [c for c in touched if c not in raised]
print()
print(f"capabilities changed this batch: {touched}")
print(f"  scores raised: {raised}")
print(f"  already at 1.00, work done without the score moving: {reverified}")
below = [(r["Capability ID"], r["Score"]) for r in rows
         if float(r["Score"]) < 1.0]
print(f"still below 1.00 ({len(below)}): {below}")

print()
print("PHASE RECONCILIATION")
for cid, note in PHASE_RECONCILIATION.items():
    row = next(r for r in rows if r["Capability ID"] == cid)
    assert note["score_changed"] is False
    assert row["Score"] == PRIOR_SCORES[cid], (
        f"{cid} score moved while being reconciled, which the brief forbids")
    print(f"  {cid}: assigned to {note['assigned_batch']}; "
          f"score held at {row['Score']}; scope unchanged")
    print(f"       previously stated as: {note['previously_stated_as']}")
