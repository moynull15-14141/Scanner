# -*- coding: utf-8 -*-
"""Build the REC-06 capability matrix from the accepted REC-05 matrix.

Methodology unchanged since REC-02, deliberately -- the brief requires
consistent implementation and verification denominators across batches:

    weights          P0=5, P1=3, P2=2, P3=1
    scores           Complete 1.00, Partial 0.50, Missing/Defective 0.00
    coverage         runtime-only    = weight at tier R
                     runtime or test = weight at tier R or T
                     denominator     = total capability weight, all 41 rows

A score moves only where this batch delivered the work the previous
matrix's 'Remaining work' column named. It is never raised because a suite
went green: a score is a statement about the capability, not about the
tests.

Two corrections the Main Architect's §2 requires, applied before anything
of REC-06's is counted.

**C25 is held at 0.50 and tier T.** The v5 matrix recorded it Complete at
1.00 and tier R on the strength of the browser runtime journeys. The
Architect's provisional acceptance assigns 0.50 and T until the shipped
extension workflow and the permission issue are resolved -- F-BRW-017 and
F-BRW-018, both open, both REC-08. REC-06's browser re-run does not close
either: it used the verification build and the same permission path. So
C25 does not move in this batch either, and the corrected REC-05 baseline,
not the agent-reported one, is what REC-06's figures are compared against.

**The agent-reported v5 figures are preserved rather than overwritten.**
They are printed below beside the corrected ones, because a correction that
erases what was previously claimed makes the correction itself unauditable.

**C41 moves from 0.00 to 1.00, at tier R.** §9 forbids awarding full
implementation or runtime credit for a prototype, source inspection or
incomplete execution, so the claim is made against the list in C41's own
'Remaining work' column, item by item, in C41_SCOPE below -- each with the
observation in evidence/desktop-journey.json that covers it. One limitation
is recorded with it rather than left out.
"""
import csv
import io
import json

SRC = "audit/SCANER-REC-05/06-SCANER-Master-Capability-Matrix-v5.csv"
DST = "audit/SCANER-REC-06/06-SCANER-Master-Capability-Matrix-v6.csv"
JOURNEY = "audit/SCANER-REC-06/evidence/desktop-journey.json"

#: The Architect's §2 correction to the accepted REC-05 matrix. Applied to
#: the REC-05 columns themselves, so every REC-06 comparison is against the
#: corrected baseline; the agent-reported values are kept here so the
#: correction can be audited.
ARCHITECT_CORRECTION = {
    "C25": {"agent_reported_score": "1.00", "agent_reported_tier": "R",
            "corrected_score": "0.50", "corrected_tier": "T",
            "reason": "Provisional acceptance pending the shipped extension "
                      "workflow (F-BRW-017) and the permission issue "
                      "(F-BRW-018), both REC-08."},
}

#: Each item C41's 'Remaining work' column named, and the observation that
#: covers it. Asserted against the journey file at the end of this script:
#: if an observation is missing or failed, the matrix will not build.
C41_SCOPE = {
    "Windows UI Automation focused-field detection":
        "4. ordinary field focused",
    "verified-profile suggestions":
        "7. matching and provenance inspected",
    "Fill This Field":
        "   Fill This Field: one field, chosen by the operator",
    "Fill Selected Fields":
        "   Fill Selected Fields: only the two selected",
    "Fill All Matched Fields":
        "9. confirmed, and 10. read back from the controls",
    "global shortcut":
        "5. Quick Insert invoked by its registered shortcut",
    "per-application mappings":
        "   the correction is remembered for this application",
    "controlled clipboard fallback":
        "N. clipboard fallback offered for an unsupported but ordinary "
        "destination",
}

#: Recorded with the score rather than omitted from it.
C41_LIMITATION = (
    "The panel's three fill buttons were not clicked by a person. The "
    "runtime journey drives companion/workflow.py, which is the code those "
    "buttons call, and the panel itself was rendered during the run with a "
    "person selected and twenty rows listed through its own widgets "
    "(evidence/shots/03-quick-insert-panel.png). What has not been observed "
    "is a human pressing the buttons. The distinction is recorded because "
    "section 9 asks for actual Windows interaction and this is the one "
    "part of the "
    "journey that is driven rather than clicked.")

# capability -> (state, score, verification state, tier, windows state,
#                evidence, change)
UPDATES = {
    "C41": (
        "Complete", "1.00",
        "Runtime verified on Windows against native Win32 controls: the "
        "ten-step Quick Insert journey, all three fill actions, and "
        "twenty-six negative scenarios, with every inserted value read back "
        "out of the control through UI Automation and again through the "
        "Win32 window text",
        "R", "Runtime verified",
        "audit/SCANER-REC-06/evidence/desktop-journey.json -- 48 of 48 "
        "observations PASS, repeated; evidence/shots/ -- five screenshots "
        "including the filled form and the Quick Insert panel; "
        "evidence/companion-security.json -- 11 of 11 on credential "
        "protection, revocation and restart. The companion's own suite is "
        "91 tests.",
        "The companion was replaced, not repaired. Real UI Automation "
        "through comtypes (companion/uia.py), an insertion path that "
        "refuses in a fixed order and proves success only by read-back "
        "(companion/insertion.py), an opt-in conflict-checked reversible "
        "global shortcut (companion/hotkey.py), a non-UI controller that "
        "captures the target before the panel can take focus and binds "
        "every insertion to the identity recorded at preview time "
        "(companion/workflow.py), the Quick Insert panel "
        "(companion/quick_insert.py), and a clipboard fallback that "
        "refuses for anything the policy blocked (companion/clipboard.py). "
        "Eligibility, provenance and release stay with the server; there is "
        "no second verification engine."),
}

#: Where this batch finished the work a row still asks for, the ask is
#: replaced. A 'Remaining work' column that still describes finished work is
#: a second way of misreporting completion.
REMAINING = {
    "C41": ("None for the capability as specified. Recorded limitation: "
            + C41_LIMITATION),
    "C25": ("Shipped-package runtime verification of the permission grant "
            "itself (F-BRW-017) and the intermittent Chrome self-resolved "
            "grant (F-BRW-018), both REC-08, which is why the Architect "
            "holds this row at 0.50 and tier T. Provenance display in the "
            "browser panel -- which document a value came from, and a "
            "chooser when a person holds more than one -- is F-BRW-019, "
            "REC-08. Alias consolidation (F-DOC-001) is closed in REC-06."),
    "C20": ("None arising from REC-06. The document-level rule is enforced "
            "at the shared service boundary and applies to every surface."),
}

#: Capabilities whose score did not move but whose evidence did.
EVIDENCE = {
    "C20": ("A document-level value is now released only from a current "
            "verified document instance, enforced once at the shared "
            "service boundary rather than per surface: "
            "core/field_registry.py decides a field's level from "
            "src/shared/field-registry.json, not from the caller's request, "
            "and profiles/router.py refuses a document-level key written at "
            "person scope. The three duplicated proposal loops (PDF, "
            "browser, desktop) were converged onto contract.propose, which "
            "blocks multiple_document_instances and "
            "mixed_document_instances and returns per-target provenance "
            "folded into the binding hash and re-checked at confirm. "
            "Evidence: tests/test_rec06_provenance.py, 20 passed, "
            "including a parametrised parity case over browser_dom, "
            "windows_uia, quick_insert and pdf_acroform; and the live "
            "browser re-run, which failed on precisely the three "
            "document-level fields until its fixture linked a passport. "
            "Recorded as F-PRV-001."),
    "C25": ("Held at 0.50 and tier T by the Architect's §2 correction; see "
            "ARCHITECT_CORRECTION. REC-06 did change the browser surface: "
            "fields.js now reads the generated shared field registry and "
            "refuses to match without it, both matchers normalise in NFC "
            "so the browser and the desktop agree label for label, and the "
            "extension's shipped aliases.json is generated from the same "
            "source rather than lying unused. Re-verified: Edge 60/60 and "
            "Chrome 60/60 "
            "(audit/SCANER-REC-06/evidence/browser-rerun/), 31 browser "
            "matcher tests, package valid with host_permissions []. None of "
            "that closes F-BRW-017 or F-BRW-018."),
    "C38": ("The companion session endpoints were added -- POST "
            "/session/companion and /session/companion/disconnect -- on the "
            "same fail-closed provisioning path as the browser session: a "
            "credential whose file cannot be proved owner-only is deleted "
            "and its token revoked rather than reported with a warning. "
            "Verified at runtime: "
            "audit/SCANER-REC-06/evidence/companion-security.json, 11 of "
            "11. The documented developer surface is still unchanged, which "
            "is why this row does not move."),
    "C39": ("uninstall-host.ps1 -RemoveFiles now removes the directory it "
            "created, once it is empty (F-PKG-016). The native messaging "
            "host was registered and removed twice during this batch with "
            "the owner's authorization, and the machine was confirmed "
            "returned to its prior state each time. The rest of the "
            "capability is unchanged and unverified."),
}

DEFAULT_EVIDENCE = "No REC-06 change; see the REC-05 evidence column."
DEFAULT_CHANGE = ("Out of REC-06 scope (Windows desktop companion and "
                  "system-wide Quick Insert). Carried forward unchanged.")

NOT_ADVANCED = {
    "C12": "Advanced retrieval remains unassigned to a batch.",
    "C22": "Relationships and groups remain unassigned to a batch.",
    "C28": "Internal form builder remains unassigned to a batch.",
    "C33": "Review signatures and approvals remain unassigned to a batch.",
}

with io.open(SRC, encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))

AGENT_REPORTED = {r["Capability ID"]: (r["Score"],
                                       r["REC-05 verification tier"])
                  for r in rows}

fields = list(rows[0].keys()) + [
    "REC-06 verification tier", "REC-06 Windows verification state",
    "REC-06 evidence", "REC-06 implementation change",
]

# The Architect's correction, applied to the REC-05 columns.
for row in rows:
    correction = ARCHITECT_CORRECTION.get(row["Capability ID"])
    if not correction:
        continue
    assert row["Score"] == correction["agent_reported_score"]
    assert row["REC-05 verification tier"] == correction[
        "agent_reported_tier"]
    row["Score"] = correction["corrected_score"]
    row["Implementation state"] = "Partial"
    row["REC-05 verification tier"] = correction["corrected_tier"]
    row["REC-05 evidence"] = (
        "[Main Architect correction] " + correction["reason"] + " "
        + row["REC-05 evidence"])

for row in rows:
    cid = row["Capability ID"]
    state, score, verif, tier, winstate, evidence, change = UPDATES.get(
        cid, (None, None, None,
              row["REC-05 verification tier"],
              "Carried forward (" + row["REC-05 Windows verification state"]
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
    row["REC-06 verification tier"] = tier
    row["REC-06 Windows verification state"] = winstate
    row["REC-06 evidence"] = EVIDENCE.get(cid, evidence)
    row["REC-06 implementation change"] = change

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
print("REC-05 AS THE AGENT REPORTED IT (preserved, not used)")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(
        subset, lambda r: float(AGENT_REPORTED[r["Capability ID"]][0]))
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset,
           lambda r: AGENT_REPORTED[r["Capability ID"]][1])

print()
print("REC-05 CORRECTED BY THE MAIN ARCHITECT (the baseline REC-06 builds on)")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(
        subset,
        lambda r: float(ARCHITECT_CORRECTION[r["Capability ID"]]
                        ["corrected_score"])
        if r["Capability ID"] in ARCHITECT_CORRECTION
        else float(AGENT_REPORTED[r["Capability ID"]][0]))
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, lambda r: r["REC-05 verification tier"])

print()
print("IMPLEMENTATION -- REC-06")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(subset)
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")

print()
print("VERIFICATION COVERAGE -- REC-06")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, lambda r: r["REC-06 verification tier"])

print()
print("Tier distribution by weight:")
for column, name in (("REC-05 verification tier", "REC-05 (corrected)"),
                     ("REC-06 verification tier", "REC-06")):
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

# -- C41's claim, checked against the journey rather than asserted ----------
observed = {s["step"]: s["passed"]
            for s in json.load(io.open(JOURNEY, encoding="utf-8"))["steps"]}
missing = {item: step for item, step in C41_SCOPE.items()
           if not observed.get(step)}
assert not missing, ("C41 claims scope with no passing observation behind "
                     f"it: {missing}")
print()
print("C41 SCOPE, ITEM BY ITEM")
for item, step in C41_SCOPE.items():
    print(f"  PASS  {item}")
    print(f"        <- {step}")
print()
print("C41 recorded limitation:")
print("  " + C41_LIMITATION)

architect_total, weight, _ = totals(
    rows,
    lambda r: float(ARCHITECT_CORRECTION[r["Capability ID"]]
                    ["corrected_score"])
    if r["Capability ID"] in ARCHITECT_CORRECTION
    else float(AGENT_REPORTED[r["Capability ID"]][0]))
assert abs(architect_total - 145.5) < 1e-9, architect_total
core_total, core_weight, _ = totals(
    core,
    lambda r: float(ARCHITECT_CORRECTION[r["Capability ID"]]
                    ["corrected_score"])
    if r["Capability ID"] in ARCHITECT_CORRECTION
    else float(AGENT_REPORTED[r["Capability ID"]][0]))
assert abs(core_total - 135.0) < 1e-9, core_total
runtime, either, _ = coverage(rows, lambda r: r["REC-05 verification tier"])
assert (runtime, either) == (105, 158), (runtime, either)
print()
print("the Architect's reconciled REC-05 baseline is reproduced exactly: "
      "145.5/180 overall, 135/145 core, runtime 105/180, "
      "runtime-or-test 158/180")
