# -*- coding: utf-8 -*-
"""Build the REC-04 capability matrix from the accepted REC-03 matrix.

Methodology is unchanged from REC-02 and REC-03, deliberately: the brief
requires consistent implementation and verification denominators across
batches, so the weights, the score vocabulary and the tier-to-coverage
mapping are exactly as before.

Scores change only where REC-04 delivered the work the previous batch's
'Remaining work' column named. A score is never raised because a test went
green, because a capability's score is a statement about the capability, not
about the suite.

Verification coverage is reported twice and never pooled:
  * runtime-only    -- weight of capabilities at tier R
  * runtime or test -- weight of capabilities at tier R or T

over the full 180 capability weight. That definition reproduces the accepted
REC-03 baseline exactly (70/180 = 38.9% and 138/180 = 76.7%), which is how it
was chosen: a metric that cannot reproduce the figure it is meant to continue
is the wrong metric.
"""
import csv
import io

SRC = "audit/SCANER-REC-03/05-SCANER-Master-Capability-Matrix-v3.csv"
DST = "audit/SCANER-REC-04/06-SCANER-Master-Capability-Matrix-v4.csv"

# capability -> (new state, new score, new verification state,
#                rec04 tier, rec04 windows state, evidence, change)
#: Each capability's score as the accepted REC-03 matrix recorded it, read
#: from that file rather than restated here, so it cannot drift from it.
def _prior_scores():
    import csv as _csv
    import io as _io
    with _io.open(SRC, encoding="utf-8") as handle:
        return [(r["Capability ID"], r["Score"])
                for r in _csv.DictReader(handle)]


UPDATES = {
    "C01": ("Complete", "1.00",
            "Runtime verified (Windows): live import, and the mobile intake "
            "route defect found and fixed",
            "R", "Runtime verified",
            "tests/test_rec04_intake.py 10 passed (header contract, "
            "unconfirmed and revoked pairings refused, each page its own "
            "document, nothing pre-verified, originals byte-identical); "
            "evidence/core-workflow-run.txt step 1; frontend typecheck and "
            "production build clean",
            "Fixed the mobile intake route: MobileCapture.tsx posted to "
            "/api/v1/mobile/upload/<token> with the token in the path and no "
            "header, while the route is /api/v1/mobile/upload with the token "
            "in x-scaner-pairing -- every mobile capture answered 404 and the "
            "page reported success because it never checked. Also fixed two "
            "silent page-drop defects: only files[0] was sent from a multiple "
            "file input, and only the first pasted image was imported. "
            "Clipboard intake verified present and now multi-image. And removed the\nauto-confirm: pair() called the confirm endpoint one line after telling the operator to confirm on the desktop, so the backend's human-approval gate was satisfied by code and never by a person on any transfer (F-MOB-002)."),

    "C31": ("Complete", "1.00",
            "Runtime verified (Windows): encrypted at rest confirmed through "
            "the default startup path, which is where it was failing open",
            "R", "Runtime verified",
            "evidence/startup-fail-closed.txt: with no key the launcher now "
            "refuses (exit 2) and writes nothing; with SCANER_DB_KEY the "
            "database does not begin with the SQLite magic string; with "
            "explicit synthetic permission it starts behind a warning. "
            "tests/test_rec04_startup.py 6 passed, driving the launcher as a "
            "subprocess. evidence/migration-drill-run.txt 10/10 covers the "
            "migration path, including that a pre-upgrade credential is "
            "refused rather than silently trusted",
            "Fixed F-SEC-010: packaging/launcher.py ran "
            "env.setdefault(\"SCANER_ALLOW_PLAINTEXT_SYNTHETIC\", \"1\") "
            "on every non-production start, granting the application "
            "permission to store data unencrypted on the operator's behalf. "
            "The guard the earlier batches verified was correct and was "
            "never reached from the path people use: starting with no key "
            "produced a running server, HTTP 200, and a plaintext database. "
            "Found by section 8's requirement to verify fail-closed through "
            "the DEFAULT STARTUP PATH rather than through the migration."),

    "C14": ("Complete", "1.00",
            "Runtime verified (Windows): searchable PDF round-trip through "
            "the real operations, Bengali conjuncts read back from rendered "
            "output",
            "R", "Runtime verified",
            "tests/test_rec04_searchable.py 12 passed; Bengali conjuncts "
            "(including ক্ষ) round-tripped through actual rendering, "
            "extraction, copy and search with no U+25A0; duplicate-layer "
            "detection reads the page's own content stream for a 3 Tr "
            "operator; scan -> OCR -> image_to_pdf -> searchable -> confirm "
            "-> download -> read back",
            "Completed C14. Three defects found by verifying it: "
            "duplicate-layer prevention keyed on a character count so an "
            "already-searchable page got a second invisible layer and every "
            "word extracted twice; with no complex-script font the layer was "
            "written in Helvetica, turning every Bangla glyph into U+25A0 "
            "while still being marked searchable (now refused); a non-PDF "
            "source raised a bare PdfStreamError. Per-page OCR mapping and "
            "skip reasons are now reported to the operator."),

    "C18": ("Complete", "1.00",
            "Runtime verified (Windows): redaction verified against output "
            "pixels, extracted text, raw bytes, metadata and embedded objects",
            "R", "Runtime verified",
            "tests/test_rec04_redaction.py 27 passed; "
            "evidence/redaction-probe-run.txt (13/13 against the running "
            "application, including the born-digital case that previously "
            "returned status=failed attempts=3); modules/pdf/redaction.py",
            "Completed multi-region irreversible redaction. Three defects "
            "found by verifying it: only page 1 was processed, so a ten-page "
            "document returned a one-page document -- data loss presented as "
            "success; a born-digital PDF could not be redacted at all; and a "
            "signed document would have been altered silently because the "
            "protected/signed gate sat after the redact branch returned. "
            "Output is rebuilt from surviving content, so there is no "
            "original underneath to recover. Fidelity limits are disclosed in "
            "the job result, not implied. Annotation and watermark remain P1 "
            "and out of scope, as recorded at baseline."),

    "C37": ("Complete", "1.00",
            "Runtime verified (Windows): processing metrics measured from "
            "real job events through the documented endpoint",
            "R", "Runtime verified",
            "modules/system/metrics.py; GET /api/v1/system/metrics; "
            "tests/test_rec04_observability.py metrics tests (failure rate, "
            "retry rate, median and p95 duration, per type, failures grouped "
            "by error code, workspace scoping, window handling, no document "
            "content in the response)",
            "Added the processing metrics and reporting the REC-02 'Remaining "
            "work' column named. Three choices are load-bearing: a window "
            "with no jobs reports no jobs rather than a 0% failure rate; a "
            "job missing its events is counted as unmeasurable rather than "
            "dropped; and a deterministic refusal is distinguished from a "
            "fault so an operator does not chase phantom faults. An "
            "unsupported window is refused, never silently substituted."),

    "C40": ("Complete", "1.00",
            "Runtime verified (Windows): dependency, licence and engine "
            "inventory measured at request time",
            "R", "Runtime verified",
            "modules/system/inventory.py; GET /api/v1/system/inventory "
            "(administrator only); tests/test_rec04_observability.py "
            "inventory tests; measured on this machine: 41 distributions, "
            "38 permissive / 1 reciprocal / 2 needing review, Tesseract "
            "5.4.0.20240606 resolved, Bengali font resolved, sqlcipher3 "
            "resolved, 4/4 extension points present",
            "Added the licence and dependency inventory the REC-02 "
            "'Remaining work' column named. Measured from the running "
            "environment rather than declared, including the engines a lock "
            "file cannot describe. Unresolved licences are listed rather "
            "than defaulted to permissive, reciprocal ones are surfaced "
            "separately, and no filesystem path is disclosed. Admin builders "
            "remain P1 and out of scope. DEC-14 IP review stays external; "
            "this is an input to it."),

    "C03": (None, None,
            "Runtime verified (Windows): auto-crop, corners, perspective and "
            "deskew exercised over the ten difficult fixtures",
            "R", "Runtime verified",
            "tests/test_rec04_scan_quality.py 30 passed over "
            "fixtures/synthetic (clean, rotated 18deg, perspective, low "
            "contrast, blurred, cluttered, multiple documents, partially "
            "clipped, no document, shadow); corner-preservation test proves "
            "all four corner markers survive correction",
            "No score change (already 1.00). Verification raised from "
            "source/test to runtime over the difficult fixture set section 4 "
            "names. A detected quad is asserted to stay inside the frame, so "
            "correction cannot crop in content that is not there."),

    "C04": (None, None,
            "Runtime verified (Windows): quality warnings and confidence "
            "asserted per fixture, and a clipping gap found and closed",
            "R", "Runtime verified",
            "tests/test_rec04_scan_quality.py: each fixture's warning set is "
            "pinned, including that a well-framed document is NOT called "
            "clipped and an image with no document is NOT called clipped",
            "Closed a gap in 'never silently crop away important document "
            "content': the clipping warning needed a detected quad, so a "
            "document clipped badly enough that detection FAILED -- the worse "
            "case -- was told only to draw its corners manually. That reads "
            "as 'the software could not find it', not 'part of your document "
            "is not in the picture'. scan/processing.content_at_frame_edge "
            "now looks at the page region directly. Two guards keep it from "
            "crying wolf, both measured on the fixtures."),

    # --- unchanged scores, raised verification or defects fixed within ---
    "C09": (None, None,
            "Runtime verified (Windows): MRZ parsing and identity resolution "
            "measured against 12 synthetic fixtures' ground truth",
            "R", "Runtime verified",
            "evidence/extraction-measurement.txt; "
            "tests/test_rec04_extraction.py 38 passed; 51/78 fields resolved "
            "correct, 0 resolved wrong, 7/7 required abstentions met",
            "Score already 1.00 and unchanged, but four defects were found "
            "inside it by measuring against ground truth and fixed: a numeric "
            "date was resolved day-first and called valid; Bengali digits "
            "were rewritten in free text so a stored address no longer "
            "matched its document; the MRZ name field was not terminated at "
            "its filler run so every clean passport looked like a visual/MRZ "
            "conflict; and visual/MRZ fields were compared as raw strings so "
            "the reconciliation the PRD asks for never happened. A field with "
            "no candidate is now reported missing instead of omitted."),

    "C07": (None, None,
            "Runtime verified (Windows): OCR measured against 12 fixtures, "
            "Bangla accuracy quantified",
            "R", "Runtime verified",
            "evidence/extraction-measurement.txt: English mean similarity "
            "1.000, mixed 0.986, Bangla 0.670 across clean and degraded "
            "variants",
            "No implementation change. Bangla accuracy is now measured and "
            "reported as the weakest link rather than left unstated. It is an "
            "engine limitation, not a pipeline defect: the fields it causes "
            "are left unresolved, never guessed."),

    "C30": (None, None,
            "Test verified (Windows): job lifecycle corrected so a "
            "deterministic refusal is not retried",
            "T", "Test verified",
            "modules/jobs/worker.py; tests/test_rec04_redaction.py signed and "
            "protected refusals assert attempts == 1 and the real error code",
            "Partial-failure handling corrected: the worker retried every "
            "exception up to max_attempts, so every rejected document burned "
            "three attempts and the operator was shown a bare 'ApiError'. A "
            "4xx refusal now fails immediately with its real code. Score "
            "stays 0.50: the recipe builder, per-item progress and retry or "
            "cancel interface the REC-02 'Remaining work' column named are "
            "not delivered and are deferred to REC-08."),
}

# Capabilities deliberately NOT advanced, with the reason recorded in the
# matrix itself rather than only in prose.
NOT_ADVANCED = {
    "C08": "Table and multi-column structure is still not reconstructed. The "
           "text of a table is read (09_mixed_clean_table similarity 0.954) "
           "and the reading-order warning that says so is the honest state.",
    "C15": "Rich formatting, tables and pagination are interface work "
           "deferred to REC-08 by section 7.",
    "C17": "Template editor, field selection and manual overrides are "
           "interface work deferred to REC-08 by section 7.",
    "C32": "Recipient workflow interface deferred to REC-08 by section 7.",
    "C06": "Remaining authorized channels are explicitly post-pilot.",
    "C22": "Explicitly post-pilot.",
    "C05": "Out of REC-04 scope.",
    "C12": "Optional, out of scope.",
    "C25": "REC-05 browser extension; section 9 forbids it in this batch.",
    "C28": "REC-06 desktop companion; section 9 forbids it in this batch.",
    "C33": "REC-07 physical scanner validation.",
    "C38": "REC-07 real-device validation.",
    "C39": "REC-07 real-device validation.",
    "C41": "Section 12 of REC-03 forbade implementing C41 during REC-03; "
           "REC-04 does not assign it either. Governance capability only.",
}

DEFAULT_EVIDENCE = "No REC-04 change; see the REC-03 evidence column."
DEFAULT_CHANGE = ("Out of REC-04 scope (core workflow completion and "
                  "security carryover). Carried forward unchanged.")

with io.open(SRC, encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))

fields = list(rows[0].keys()) + [
    "REC-04 verification tier", "REC-04 Windows verification state",
    "REC-04 evidence", "REC-04 implementation change",
]

for row in rows:
    cid = row["Capability ID"]
    state, score, verif, tier, winstate, evidence, change = UPDATES.get(
        cid, (None, None, None,
              row["REC-03 verification tier"],
              "Carried forward (" + row["REC-03 Windows verification state"]
              + ")", DEFAULT_EVIDENCE,
              NOT_ADVANCED.get(cid, DEFAULT_CHANGE)))
    if state:
        row["Implementation state"] = state
    if score:
        row["Score"] = score
    if verif:
        row["Verification state"] = verif
    row["REC-04 verification tier"] = tier
    row["REC-04 Windows verification state"] = winstate
    row["REC-04 evidence"] = evidence
    row["REC-04 implementation change"] = change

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
s, w, p = totals(rows)
print(f"OVERALL   {s:.1f}/{w} = {p:.1f}%")
s, w, p = totals(core)
print(f"CORE MVP  {s:.1f}/{w} = {p:.1f}%")

# Verification coverage, on the definition that reproduces the architect's
# stated REC-03 baseline exactly (70/180 = 38.9% runtime-only,
# 138/180 = 76.7% runtime or test):
#
#   denominator      = total capability weight, all 41 rows
#   runtime-only     = weight of rows at tier R
#   runtime or test  = weight of rows at tier R or T
#
# An earlier draft of this script weighted tier T at 0.5, which is a third,
# different metric: it gives 104/169 for REC-03 and would have silently
# contradicted the accepted baseline. The brief requires consistent
# denominators across batches, so the definition above is the one used, and
# the REC-03 column is recomputed here from the same rows so any drift is
# visible rather than asserted.
#
# Tier N (not applicable) rows stay in the denominator. They are capabilities
# that cannot be verified on this machine at all, and excluding them would
# flatter the coverage figure by shrinking what it is measured against.
TIERS = ("R", "T", "S", "N", "B", "F")


def coverage(subset, column):
    weight = sum(int(r["Weight"]) for r in subset)
    runtime = sum(int(r["Weight"]) for r in subset if r[column] == "R")
    either = sum(int(r["Weight"]) for r in subset
                 if r[column] in ("R", "T"))
    return runtime, either, weight


def report(label, subset, column):
    runtime, either, weight = coverage(subset, column)
    print(f"  {label:<10} runtime-only {runtime}/{weight} = "
          f"{100 * runtime / weight:.1f}%; runtime or test "
          f"{either}/{weight} = {100 * either / weight:.1f}%")


print()
print("VERIFICATION COVERAGE -- REC-04")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, "REC-04 verification tier")

print()
print("VERIFICATION COVERAGE -- REC-03, recomputed from the same rows")
for label, subset in (("overall", rows), ("core MVP", core)):
    report(label, subset, "REC-03 verification tier")

print()
print("Tier distribution by weight:")
for column, name in (("REC-03 verification tier", "REC-03"),
                     ("REC-04 verification tier", "REC-04")):
    distribution = {}
    for row in rows:
        distribution[row[column]] = (distribution.get(row[column], 0)
                                     + int(row["Weight"]))
    ordered = {tier: distribution.get(tier, 0) for tier in TIERS
               if distribution.get(tier)}
    print(f"  {name}: {ordered}")

# "Touched by this batch" and "scored higher than before" are different
# claims, and reporting the first as the second overstates the batch. C31 was
# already 1.00: REC-04 found and fixed a P0 in it (F-SEC-010) without the
# score moving, which is exactly the case this distinction exists for.
PRIOR_SCORES = dict(_prior_scores())
touched = [r["Capability ID"] for r in rows
           if r["Capability ID"] in UPDATES and UPDATES[r["Capability ID"]][1]]
raised = [c for c in touched
          if float(PRIOR_SCORES[c]) < float(UPDATES[c][1])]
reverified = [c for c in touched if c not in raised]
print()
print(f"capabilities changed this batch: {touched}")
print(f"  scores raised: {raised}")
print(f"  already at 1.00, work done without the score moving: {reverified}")
below = [(r["Capability ID"], r["Score"]) for r in rows
         if float(r["Score"]) < 1.0]
print(f"still below 1.00 ({len(below)}): {below}")
