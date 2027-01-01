# -*- coding: utf-8 -*-
"""Build the REC-08 capability matrix from the accepted REC-07 matrix.

Methodology unchanged since REC-02, as section 21 requires:

    weights          P0=5, P1=3, P2=2, P3=1
    scores           Complete 1.00, Partial 0.50, Missing/Defective 0.00
    coverage         runtime-only    = weight at tier R
                     runtime or test = weight at tier R or T
                     denominator     = total capability weight, all 41 rows

Release-scope classifications are untouched. No weight, score definition or
verification definition is changed, and nothing is proposed here.

Two things about this batch's numbers should be said before they appear.

**No implementation score moves, and that is not under-reporting.** REC-08
resolved or advanced eleven findings inside capabilities that already score
1.00 -- settings that enforce nothing, a PDF viewer that never rendered in a
production build, an OCR highlight that drew an invisible box, a second
factor with no interface, a cancelled job whose result did not exist yet, a
connection pool of five. The scale has one step between Partial and
Complete and none inside Complete, so a capability that was scored complete
on its endpoints and was unusable at the screen cannot be shown as movement
here. The gap register is where that work is counted; section 21 asks for
the two to be reported separately, and they are.

**Five rows change verification tier, and nothing changes score.** Each
upgrade is from test-verified to runtime-verified, each is claimed only
where the UI journey exercised the capability against the running
application, and each claim is asserted below against the journey file
rather than asserted in prose. C25 is deliberately not among them: section
14 says not to raise it because a verification build passes, and F-BRW-017
and F-BRW-018 are open.
"""
import csv
import io
import json

SRC = "audit/SCANER-REC-07/06-SCANER-Master-Capability-Matrix-v7.csv"
DST = "audit/SCANER-REC-08/06-SCANER-Master-Capability-Matrix-v8.csv"
JOURNEY = "audit/SCANER-REC-08/evidence/ui-journey.json"

#: Every tier upgrade, and the journey step that earns it. A claim with no
#: passing observation behind it stops this script.
UPGRADES = {
    "C10": [
        "extraction proposed candidates in the review pane",
        "every candidate is labelled a candidate, never verified",
        "a corrected extraction value is accepted and saved",
    ],
    "C17": [
        "a template created through the editor is listed back",
        "a template preview is rendered from verified profile values",
        "the generated document is written only on the confirmed call",
        "an unverified placeholder blocks generation and is named",
    ],
    "C24": [
        "two instances of one document type are told apart",
        "a document-scoped value names the instance it came from",
    ],
    "C30": [
        "the jobs workspace has real filters",
        "job actions are offered only where they apply",
        "a running job is cancelled from the Jobs workspace and settles "
        "as cancelled",
    ],
    "C35": [
        "enrolment starts and the setup key is shown once",
        "a generated code activates the factor and recovery codes are "
        "issued once",
        "the correct password alone reaches the second step and no workspace",
        "a wrong code is refused and nothing opens",
        "the authenticator code completes the sign-in",
        "settings controls exist and reflect the caller's rights",
    ],
}

#: capability -> (state, score, verification state, tier, windows state)
#: A value of None leaves the v7 cell alone.
UPDATES = {
    "C10": (
        None, None,
        "Runtime verified (Windows): the extraction registry exercised "
        "through the OCR and identity review workspaces against the running "
        "application -- candidates proposed, labelled as candidates, located "
        "on the document and corrected. The admin schema builder remains P1.",
        "R", "Runtime verified (Windows)"),
    "C17": (
        None, None,
        "Runtime verified (Windows): a template created, versioned and read "
        "back through the editor; a preview rendered from verified profile "
        "values; the document written only on the confirmed call; an "
        "unverified placeholder refused by name. Score held at 0.50: there "
        "is no per-value manual override at generation time and no "
        "mail-merge over a recipient list.",
        "R", "Runtime verified (Windows)"),
    "C24": (
        None, None,
        "Runtime verified (Windows): two passports of one type told apart in "
        "the vault and the profile workspace, with current, superseded and "
        "expiry states shown, and each document-scoped value naming the "
        "instance it came from. Configurable alerts remain P1.",
        "R", "Runtime verified (Windows)"),
    "C30": (
        None, None,
        "Runtime verified (Windows): the jobs workspace filters, pages and "
        "acts -- a running job cancelled through its own button and watched "
        "until the server reported it cancelled, which is the F-SCAN-010 "
        "settling contract. Score held at 0.50: notifications are absent.",
        "R", "Runtime verified (Windows)"),
    "C35": (
        None, None,
        "Runtime verified (Windows): MFA enrolled, confirmed, challenged and "
        "reset through the interface against the running application, with "
        "the codes computed in the harness from RFC 6238 rather than asked "
        "of SCANER; role-aware settings controls; 517 backend tests. The "
        "release gate is NOT closed: no workspace or role policy can require "
        "a second factor, and enrolment stays opt-in per user.",
        "R", "Runtime verified (Windows)"),
}

REMAINING = {
    "C17": ("Per-value manual override at generation time; mail-merge over "
            "a recipient list; formatting beyond what the renderer can "
            "produce is explicitly not claimed."),
    "C24": "Configurable expiry alerts are P1.",
    "C30": ("Notifications. Recipe building, per-item progress, retry and "
            "cancel are delivered and runtime-verified."),
    "C35": ("Close the MFA release gate: SCANER has no policy that can "
            "REQUIRE a second factor for a role or a workspace, so an "
            "account that never enrols signs in on a password alone. "
            "Enrolment, challenge, recovery codes and the audited "
            "administrator reset are implemented and runtime-verified "
            "(F-MFA-001 resolved). Needs a written owner policy decision "
            "and, if mandatory, an enforcement point."),
    "C10": "Admin schema builder is P1.",
}

DEFAULT_EVIDENCE = (
    "No REC-08 change to this capability's verification; see the REC-07 "
    "evidence column.")
DEFAULT_CHANGE = (
    "Out of REC-08 scope (professional interface, workspace completion and "
    "end-to-end usability). Carried forward unchanged.")

EVIDENCE = {
    "C01": ("Clipboard image acquisition added with recorded provenance and "
            "a preview before saving, through the shared intake pipeline "
            "(F-INT-001); 9 intake provenance tests. Journey: 'a chosen "
            "image waits for confirmation before it is saved'."),
    "C02": ("Smart Scan rebuilt as a three-pane studio; journey: 'Smart Scan "
            "opens with a source to import from'. The original bytes are "
            "preserved and the acquisition source is recorded."),
    "C07": ("Journey: 'OCR ran and returned words to the evidence pane' and "
            "'a word clicked in the evidence pane is boxed on the image'. "
            "F-OCR-001: the highlight had been styled as text by this "
            "batch's own Phase B work and drew an invisible box; the journey "
            "now measures the painted rectangle."),
    "C13": ("Journey: 'every page is rendered and navigable, not just the "
            "first'. F-PDF-001: the viewer had never rendered in a "
            "production build -- .mjs resolved to text/plain from this "
            "machine's registry and Chromium refuses such a module. Fixed in "
            "main.py with a negative control; 2 static-asset tests."),
    "C16": "Journey: 'an operation produces a temporary output, labelled as one'.",
    "C18": ("Redaction is drawn on the page and converted to PDF points; the "
            "temporary output, the original and the saved derivative are "
            "labelled as three different things."),
    "C19": ("Journey: 'the profile workspace opens with a way to create "
            "one' and 'two instances of one document type are told apart'."),
    "C20": ("Journey: 'a field a person verified says so, and only then'. "
            "The browser panel now shows the provenance of every proposed "
            "value (F-BRW-019); 8 autofill provenance tests, negative "
            "control confirmed."),
    "C21": "Journey: 'identity review separates resolved from verified'.",
    "C25": ("Unchanged in score and tier by deliberate instruction. The "
            "shipped package was driven end to end in Chrome 159 and Edge "
            "159 (60/60 each), the inline surface 15/15 in both and the "
            "provenance chooser 19/19 in both -- but section 14 forbids "
            "raising this row because a verification build passes, "
            "F-BRW-017 still needs an operator-witnessed journey, and "
            "F-BRW-018's intermittent permission self-resolution now "
            "reproduces in BOTH browsers under remote debugging with its "
            "root cause unestablished."),
    "C29": ("Journey: 'a case created through the form appears in the list' "
            "-- the title is the one typed in, which the previous screen "
            "could not do. Tier held at T: the package manifest and "
            "wrong-subject prevention are still not runtime-verified."),
    "C31": ("Journey: 'a vault filter actually narrows the list', 'the "
            "filter discriminates, rather than merely emptying' and \"a "
            "document's earlier versions can be seen\"."),
    "C34": ("Settings now validate, persist and declare where each value is "
            "enforced; 13 settings tests. Retention remains an "
            "administrative operation run outside the settings screen, and "
            "the screen says so."),
    "C36": ("Journey: 'the audit workspace shows the events this run "
            "generated' -- those rows are the journey's own actions. Filters "
            "and paging added."),
    "C37": ("Journey: 'every dashboard count was read from the server'. "
            "F-PERF-001 root-caused: the encrypted engine used a "
            "SingletonThreadPool of five, so 16 concurrent requests produced "
            "96 failures; 0 after the pool change, with 4 concurrency tests "
            "and a negative control."),
    "C39": ("Unchanged. Packaging, the data-directory inconsistency and "
            "backup/restore are not REC-08 scope."),
    "C41": ("The Quick Insert panel was redesigned without touching the "
            "verified UI Automation engine, and driving its own widgets "
            "rather than its methods exposed four defects in the first run "
            "(F-QI-001 focus, F-QI-002 detection, F-QI-003 read-back "
            "timing, F-QI-004 window resolution). 15/15 on native Win32, "
            "10/10 on Chromium, 94 companion tests, REC-06's journeys "
            "re-run 48/48 and 11/11."),
}

CHANGES = {
    "C10": ("The extraction review moved beside the evidence it came from: "
            "a split screen with the page on one side and the candidates on "
            "the other, each locatable on the image or honestly reported as "
            "not found."),
    "C13": ("The PDF workspace became a workspace: every page rendered, "
            "thumbnails that double as a page selector, keyboard reordering "
            "beside drag, zoom, and redaction drawn on the page. The viewer "
            "had never worked in a production build."),
    "C17": ("The template screen stopped posting a fixed body typed into "
            "the source (F-UX-004). Templates are created, searched, "
            "versioned, previewed and generated, and an unverified "
            "placeholder is refused by name."),
    "C24": ("Multiple instances of one document type are distinguishable "
            "everywhere they appear: current, superseded and expired states "
            "in the vault, the profile and the browser panel."),
    "C30": ("Per-item progress, retry and cancellation reached the "
            "interface, and the jobs workspace gained authorized actions. "
            "No second job engine was built; these are the existing "
            "shared jobs."),
    "C34": "Settings became settings (F-UX-001).",
    "C35": ("MFA had been complete on the server since REC-03 and absent "
            "from the interface entirely. An operator can now enrol, is "
            "challenged after the password, and an administrator can reset. "
            "Asking for the status mid-enrolment used to return HTTP 500 "
            "(F-MFA-002)."),
    "C41": ("The panel was redesigned. The engine was not touched, which is "
            "what section 15 requires."),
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

BASELINE = {r["Capability ID"]: (r["Score"], r["REC-07 verification tier"])
            for r in rows}

fields = list(rows[0].keys()) + [
    "REC-08 verification tier", "REC-08 Windows verification state",
    "REC-08 evidence", "REC-08 implementation change",
]

for row in rows:
    cid = row["Capability ID"]
    state, score, verif, tier, winstate = UPDATES.get(
        cid, (None, None, None, row["REC-07 verification tier"],
              "Carried forward ("
              + row["REC-07 Windows verification state"] + ")"))
    if state:
        row["Implementation state"] = state
    if score:
        row["Score"] = score
    if verif:
        row["Verification state"] = verif
    if cid in REMAINING:
        row["Remaining work"] = REMAINING[cid]
    row["REC-08 verification tier"] = tier
    row["REC-08 Windows verification state"] = winstate
    row["REC-08 evidence"] = EVIDENCE.get(cid, DEFAULT_EVIDENCE)
    row["REC-08 implementation change"] = CHANGES.get(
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
print("ACCEPTED REC-07 BASELINE (the figures REC-08 builds on)")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(
        subset, lambda r: float(BASELINE[r["Capability ID"]][0]))
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, lambda r: BASELINE[r["Capability ID"]][1])

print()
print("IMPLEMENTATION -- REC-08")
for label, subset in (("overall", rows), ("core MVP", core)):
    score, weight, pct = totals(subset)
    print(f"  {label:<10} {score:.1f}/{weight} = {pct:.1f}%")

print()
print("VERIFICATION COVERAGE -- REC-08")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, lambda r: r["REC-08 verification tier"])

print()
print("Tier distribution by weight:")
for column, name in (("REC-07 verification tier", "REC-07"),
                     ("REC-08 verification tier", "REC-08")):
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
print(f"capabilities whose tier moved this batch: {sorted(UPDATES)}")
print(f"still below 1.00 ({len(below)}): {below}")

# -- every tier upgrade, checked against the journey ----------------------
observed = {}
for step in json.load(io.open(JOURNEY, encoding="utf-8"))["steps"]:
    observed[step["step"]] = step["passed"]
missing = {cid: [s for s in steps if not observed.get(s)]
           for cid, steps in UPGRADES.items()}
missing = {cid: gaps for cid, gaps in missing.items() if gaps}
assert not missing, ("a tier upgrade claims a journey step that did not "
                     f"pass: {missing}")
print()
print("TIER UPGRADES, EACH EARNED BY A PASSING JOURNEY STEP")
for cid, steps in UPGRADES.items():
    print(f"  {cid}  T -> R")
    for step in steps:
        print(f"        <- {step}")

print()
print("NOT UPGRADED, AND WHY")
print("  C25  section 14 forbids raising it because a verification build "
      "passes; F-BRW-017 needs an operator-witnessed journey and "
      "F-BRW-018's root cause is unestablished.")
print("  C29  the case workspace is runtime-exercised, but the package "
      "manifest and wrong-subject prevention are not.")
print("  C05  no page has come off a physical scanner.")
print("  C06  no physical phone has paired; the capture page's own "
      "JavaScript was executed in a desktop browser, which is frontend "
      "evidence and not phone verification.")

# The accepted baseline, asserted rather than retyped.
overall, weight, _ = totals(
    rows, lambda r: float(BASELINE[r["Capability ID"]][0]))
core_score, core_weight, _ = totals(
    core, lambda r: float(BASELINE[r["Capability ID"]][0]))
assert abs(overall - 152.0) < 1e-9, overall
assert abs(core_score - 140.0) < 1e-9, core_score
runtime, either, _ = coverage(rows,
                              lambda r: BASELINE[r["Capability ID"]][1])
assert (runtime, either) == (110, 163), (runtime, either)
print()
print("the accepted REC-07 baseline is reproduced exactly: 152.0/180 "
      "overall, 140/145 core, runtime 110/180, runtime-or-test 163/180")
