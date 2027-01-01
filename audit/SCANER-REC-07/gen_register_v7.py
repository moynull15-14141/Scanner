# -*- coding: utf-8 -*-
"""Build the REC-07 gap register from the accepted REC-06 register.

The counting rule REC-06 corrected is kept exactly: fully resolved,
partially resolved and open are three states, and "unresolved" means
partially resolved plus open. Section 12 restates it -- count partially
resolved findings as unresolved -- so nothing here folds a partial into a
closure.

The distinction that does most of the work in this batch is between a
defect being gone and a defect's *required verification* being met. Seven of
the eleven findings assigned to REC-07 have a required verification that
names something this environment does not contain: a physical scanner with
a make and model, a second scanner, a real phone on an isolated network, or
a person scanning a code with a camera. The code defect behind each of them
is corrected and the correction is verified by every means available here.
That is not the same as the verification the register asked for, so those
seven are recorded as PARTIALLY RESOLVED and counted as unresolved. The
exact remaining step for each is in deliverable 09, written for somebody
who does not program.
"""
import collections
import csv
import io
import json

SRC = "audit/SCANER-REC-06/07-SCANER-Master-Gap-Register-v6.csv"
DST = "audit/SCANER-REC-07/07-SCANER-Master-Gap-Register-v7.csv"
SCANNER_JOURNEY = "audit/SCANER-REC-07/evidence/scanner-journey.json"
MOBILE_JOURNEY = "audit/SCANER-REC-07/evidence/mobile-journey.json"
SECURITY = "audit/SCANER-REC-07/evidence/device-security.json"

R = "RESOLVED in REC-07"
P = "PARTIALLY RESOLVED in REC-07"
OWNER = " Remaining step: deliverable 09, the owner testing checklist."

#: finding -> (status, evidence). Nothing falls through to a status.
RESOLVED = {
    "F-SCAN-003": (R,
        "The transfer format is chosen from what the device publishes, in "
        "the order PNG, JPEG, TIFF, BMP, and the stored extension is "
        "derived from the bytes that arrived rather than from the format "
        "that was asked for -- adapters.identify_bytes reads the signature "
        "and raises scanner.unrecognised_format rather than guessing. Two "
        "things were wrong here and only one was in the finding: the old "
        "path transferred BMP, and BMP is not in documents.service.MAGIC, "
        "so validate_upload would have refused every page the real WIA "
        "path produced. The mismatch was therefore hiding a complete "
        "inability to store a scan. Evidence: "
        "test_scanner.py::test_stored_extension_matches_the_actual_bytes "
        "and ::test_identify_bytes_reads_the_bytes_not_the_name; and the "
        "runtime journey, which downloads the stored page, reads its "
        "signature as PNG and finds the filename scan-page-001.png."),

    "F-SCAN-005": (R,
        "Acquisition is a job on the existing worker, so the request "
        "returns 202 and does not hold an HTTP worker while paper moves. "
        "Progress is published per page through the existing SSE channel "
        "and the job's progress field; cancellation goes through the "
        "existing jobs API, and the handler re-reads its own status between "
        "pages to find out. Pages already transferred are kept and the "
        "result is labelled partial rather than discarded. Evidence: "
        "test_scanner.py::test_acquisition_does_not_block_the_request, "
        "::test_progress_events_are_emitted_per_page and "
        "::test_cancellation_keeps_the_pages_already_acquired; and the "
        "runtime journey, which cancels a twenty-page run once pages have "
        "actually begun arriving and finds the earlier pages kept with "
        "partial_reason cancelled_by_operator. None of this depends on "
        "hardware, so it is verified rather than pending."),

    "F-SCAN-006": (R,
        "Every adapter is asked inside its own guard and reports its own "
        "state, because 'WIA found nothing' and 'WIA could not be reached' "
        "are different answers. A non-ApiError exception becomes "
        "status environment_blocked with error_code "
        "scanner.discovery_failed, not a 500. The finding's required "
        "verification asks for a discovery test with the WIA service "
        "stopped: stisvc is stopped on this machine, which is the "
        "condition asked for, and live discovery returns an empty list "
        "with a reason and raises nothing. Evidence: "
        "test_scanner.py::test_discovery_never_raises_even_when_an_adapter_"
        "fails and ::test_real_wia_enumeration_is_reachable_and_never_"
        "raises (run against live COM, not a double); and the runtime "
        "journey's W1 and W2 observations."),

    "F-MOB-005": (R,
        "The body is bounded before it is stored and while it is read. A "
        "declared Content-Length over the page limit is refused before a "
        "byte is read; a non-numeric one is refused outright; and because "
        "neither guard helps with a chunked body, the stream is cut "
        "mid-read at the limit. Evidence: "
        "test_mobile.py::test_an_oversized_page_is_refused_before_it_is_"
        "buffered, ::test_an_oversized_chunked_page_is_cut_during_the_read "
        "and ::test_a_nonsense_content_length_is_refused; and the runtime "
        "journey, where a thirteen-megabyte body over real TLS is refused "
        "during the send -- the server stops reading and closes, which is "
        "what early enforcement looks like from the sender's end."),
}

PARTIAL = {
    "F-SCAN-001": (P,
        "The defect is gone. Discovery published 'wia:<DeviceID>' while "
        "acquisition looked the whole string up in a dictionary keyed by "
        "adapter name, so selecting a discovered scanner was a 404 every "
        "time. Routing is now by the prefix before the colon, and the "
        "identifier discovery hands out is the one acquisition takes. "
        "Verified: test_scanner.py::test_a_discovered_device_can_actually_"
        "be_selected takes an identifier out of the device list and hands "
        "it back -- which the old test file never did, and is why this "
        "survived five batches -- and the runtime journey selects a device "
        "by the identifier discovery gave it and acquires from it. What is "
        "not met is the required verification itself: acquisition from a "
        "named device with its make and model recorded. No scanner is "
        "attached to this machine." + OWNER),

    "F-SCAN-002": (P,
        "The substitution is gone: WiaAdapter._resolve matches the "
        "requested identifier against each DeviceInfo and raises 404 "
        "scanner.device_not_found when none matches. There is no path left "
        "that reads scanners[0]. Verified against live WIA: two absent "
        "identifiers, one a well-formed GUID and one nonsense, both "
        "return 404 rather than connecting to something else, and "
        "test_scanner.py::test_an_unknown_device_is_refused_not_"
        "substituted asserts it. The required verification asks for a "
        "two-device selection test. This machine has none attached, let "
        "alone two, so the proof that selection picks the *right* one of "
        "several cannot be produced here." + OWNER),

    "F-SCAN-004": (P,
        "Paper size, duplex and source now reach the driver. The WIA "
        "adapter writes the document-handling bits and the bed or feeder "
        "extents, then reads them back, and the job records requested "
        "settings and applied settings as two separate things -- which is "
        "the operator's answer to 'did the scanner do what I asked?'. A "
        "setting the device does not publish is refused with 422 "
        "scanner.unsupported_setting naming it, rather than recorded as "
        "applied. Verified: nine parametrised rejections, "
        "::test_requested_and_applied_settings_are_both_recorded, "
        "::test_duplex_requires_the_feeder, and the journey, which shows "
        "the two settings blocks side by side. Held partial for an honest "
        "reason: the synthetic adapter's 'applied' block is its own "
        "declaration, so the comparison this finding asks for is only "
        "meaningfully exercised against a driver that can disagree." +
        OWNER),

    "F-MOB-004": (P,
        "Transport is implemented and its verification is real. A "
        "workspace CA and a short-lived leaf are issued before the "
        "listener starts, so there is no plaintext fallback to fall back "
        "to: if the private key cannot be proved owner-only, capture does "
        "not start at all (mobile.tls_key_not_protected). The runtime "
        "journey proves the trust check is doing something by showing a "
        "client that does not trust the CA being refused, then the same "
        "client trusting it and connecting, then plain HTTP refused on the "
        "same port. The private key is never served; only the CA "
        "certificate is. Held partial because the required verification "
        "names a real-phone transfer on an isolated network, and this "
        "machine has no phone to pair, sits on a network Windows "
        "classifies Public, and is not elevated -- so an inbound firewall "
        "rule for the capture port cannot be added without an elevation "
        "this batch is not authorized to take. The journey therefore runs "
        "on loopback, with a Python HTTPS client, and says so." + OWNER),

    "F-MOB-006": (P,
        "Preview, retake, rotate, reorder and delete before transfer all "
        "exist, and the transfer side of each is runtime-verified: three "
        "pages captured, page two retaken and the superseded page marked "
        "superseded, the order changed and the desktop seeing the new "
        "order, a page dropped before transfer, ordering preserved across "
        "retries. The capture page uploads every selected file rather than "
        "the first, which was the other half of the finding. Held partial "
        "because the interface's own behaviour -- what an operator sees "
        "when they look at a preview and press retake -- has been asserted "
        "against the page's source and its request paths, not by running "
        "that page in a phone browser. No browser has executed this "
        "JavaScript." + OWNER),

    "F-MOB-007": (P,
        "There is a real QR code. It is encoded in-project, because qrcode "
        "is not a declared dependency and this batch is not authorized to "
        "add one: byte mode, versions 1 to 10, EC levels L and M, correct "
        "format and version information, all eight masks with the "
        "standard's penalty rules. It is read back by OpenCV's "
        "QRCodeDetector -- a decoder with no knowledge of how it was "
        "built -- and the runtime journey compares what that decoder reads "
        "against the capture URL it was made from. Twenty-three tests "
        "cover it, including the Reed-Solomon codeword being divisible by "
        "its generator with zero remainder. Held partial because the "
        "required verification says visual scan test, and no camera has "
        "been pointed at this code." + OWNER),

    "F-UX-003": (P,
        "Carried as partially resolved since REC-04 and moved forward, not "
        "closed. The four hardcoded status sentences are gone; the Devices "
        "tab now reads /scanner/devices and /mobile/lan when the operator "
        "looks at it and renders section 8's vocabulary from what those "
        "answer. It is an integration surface rather than a status panel: "
        "refresh, select, configure against the device's published "
        "capabilities, start, watch progress, cancel, review pages; and on "
        "the mobile side enable, pair, approve, revoke and review "
        "incoming. Two cards still say nothing is measured here -- the "
        "browser extension and the desktop companion -- and say why, "
        "because this tab cannot see either and a tick it cannot justify "
        "is worse than a blank. Held partial because the required "
        "verification is to acquire a document from the workspace, and "
        "nobody has clicked these controls: the frontend typechecks and "
        "builds, and every endpoint behind it is verified, but the two "
        "have not been put together by a person." + OWNER),
}

#: Defects found during REC-07, registered separately as section 4 requires.
NEW_FINDINGS = [
    ("F-SCAN-007", "C05", "P1", "Defect",
     "The WIA transfer format made a real scan unstorable",
     "A page acquired from a scanner can be stored in the vault.",
     "The adapter asked WIA for BMP. documents.service.MAGIC accepts JPEG, "
     "PNG, PDF and ZIP signatures only, so validate_upload would have "
     "refused every page the real WIA path produced -- after the scan, "
     "after the transfer, with the paper already through the feeder.",
     "Found by reading the real WIA code path rather than its tests: the "
     "tests only ever exercised the synthetic adapter, which produced PNG.",
     "Physical scanning could not work at all. The defect was invisible to "
     "the suite because the suite never touched the format.",
     "Two modules with different ideas about which formats exist, and a "
     "test double that used the acceptable one.",
     "Applied.", "S",
     "A page acquired in each published format and stored",
     R,
     "The format is chosen from what the device publishes, preferring PNG, "
     "and the stored extension comes from the signature of the bytes that "
     "arrived. Covered by test_scanner.py::test_stored_extension_matches_"
     "the_actual_bytes and observed in the runtime journey."),

    ("F-SCAN-008", "C05", "P1", "Defect",
     "Colour scans were acquired as dithered black and white",
     "Selecting colour acquires a colour image.",
     "The adapter wrote 1 to the data-type property for colour. In WIA, 1 "
     "is WIA_DATA_DITHER -- one-bit dithered -- and colour is 3. "
     "Grayscale was also wrong by the same reasoning.",
     "Found by checking the numeric constants against the WIA property "
     "definitions while writing wia_constants.py.",
     "An operator asking for a colour scan of a passport photo page would "
     "have received a one-bit dither of it, and nothing would have "
     "reported an error.",
     "Magic numbers written from memory with no named constants to check "
     "them against.",
     "Applied.", "S",
     "A colour acquisition whose data type is the colour constant",
     R,
     "wia_constants.py names every property and data type, "
     "COLOR_MODE_TO_DATATYPE maps the three modes to 3, 2 and 0, and "
     "test_scanner.py::test_colour_is_colour asserts the mapping rather "
     "than trusting it."),

    ("F-SCAN-009", "C05", "P0", "Defect",
     "WIA acquisition had no COM apartment on the thread that runs it",
     "A background worker that calls COM initialises COM on its own "
     "thread.",
     "COM apartments are per-thread. Nothing called CoInitialize on the "
     "job worker thread, so the first WIA call from it fails with "
     "CO_E_NOTINITIALIZED (0x800401F0). Section 5.4 requires acquisition "
     "to run off the HTTP worker, which is exactly how the work reaches "
     "that thread.",
     "Found when a test that should have exercised live WIA turned out to "
     "be skipping on that HRESULT. The same failure applies to the "
     "production worker thread, so this was a product defect that a test "
     "artefact exposed.",
     "Every real scanner acquisition would have failed, in a background "
     "job, with an unnamed HRESULT.",
     "An API with thread-affine initialisation used from a thread pool "
     "without it.",
     "Applied.", "S",
     "A WIA call succeeding from the worker thread",
     R,
     "WiaAdapter keeps a threading.local and calls pythoncom.CoInitialize "
     "once per thread, and HRESULT_MAP names CO_E_NOTINITIALIZED so the "
     "failure can never be anonymous again. test_scanner.py's live "
     "enumeration test now runs instead of skipping: 28 passed, 0 skipped."),

    ("F-SCAN-010", "C05", "P3", "Defect",
     "A cancelled job reports its terminal status before its result exists",
     "When a job reports a terminal status, its result is readable.",
     "The cancel endpoint commits status = cancelled from its own session "
     "while the handler is still winding the scan down and has not yet "
     "written the partial result. A client that cancels and reads "
     "immediately sees a cancelled job with no result; the same read a "
     "moment later shows every page that was kept.",
     "Found by the runtime journey, which read the job the instant it went "
     "terminal and saw an empty result where the next read showed five "
     "pages.",
     "A client that trusts the status would report a cancellation as "
     "having saved nothing, when it saved pages. Minor, because the pages "
     "are in the vault either way.",
     "Two sessions writing different parts of the same row, with the "
     "status written first.",
     "Publish the partial result before the status becomes terminal, or "
     "expose a settling flag. Not applied in REC-07: it is a reporting "
     "window in the jobs layer, not in acquisition, and changing the order "
     "touches every job type.",
     "S",
     "A cancelled job whose result is readable as soon as its status is",
     "OPEN (registered for REC-08)",
     "Registered, not fixed. The journey waits for the handler to settle "
     "so that what it measures is the partial-result contract rather than "
     "this window, and says so in its own docstring."),

    ("F-MOB-008", "C01", "P0", "Security",
     "Revoking a pairing could be undone by approving it again",
     "A revoked device stays revoked.",
     "confirm_pairing set status = 'confirmed' without reading the current "
     "status, so revoke-then-confirm restored a revoked pairing along with "
     "its ability to transfer.",
     "Found while rewriting the pairing lifecycle: there was no guard "
     "anywhere on the transition.",
     "An operator who revoked a device's access could have it silently "
     "restored by a later approval, which is the opposite of what "
     "revocation means.",
     "A state field assigned rather than transitioned.",
     "Applied.", "S",
     "A revoked pairing refusing approval with a named code",
     R,
     "rejected, revoked and expired are terminal; approve_pairing refuses "
     "them with 409 mobile.pairing_not_approvable, and revocation clears "
     "the capture credential and its expiry as well as the status. "
     "test_mobile.py::test_revoking_cannot_be_undone_by_approving_again "
     "and the runtime journey both assert it."),

    ("F-MOB-009", "C01", "P2", "Privacy",
     "The pairing code travelled in a query string",
     "A pairing credential does not appear in a URL.",
     "The first REC-07 implementation of the QR endpoint took the code as "
     "a query parameter (GET .../qr.png?code=...), which puts it in the "
     "desktop browser's history and network log -- the same class of "
     "mistake as F-MOB-003, which REC-04 fixed on the phone's side.",
     "Found by re-reading section 6.3 against the endpoint that had just "
     "been written, in this batch, before it was committed.",
     "A credential recoverable from the desktop browser's own records.",
     "Convenience: an image endpoint is easiest to write as a GET.",
     "Applied.", "S",
     "No route carrying a credential in a path or query",
     R,
     "The endpoint is a POST with the code in the body and CSRF checked, "
     "the frontend fetches the PNG as a blob, and a GET with the code in "
     "the query string is not a route at all. test_ph1205b.py's path test "
     "was re-pointed to assert the property across both mobile files "
     "rather than a literal header name."),

    ("F-QR-001", "C01", "P3", "Defect",
     "About one QR code in fifty could not be detected by OpenCV",
     "A rendered pairing code is readable by an ordinary decoder.",
     "Roughly two per cent of symbols rendered at the mask the standard's "
     "penalty rules select could not be detected by cv2.QRCodeDetector, "
     "at every scale and quiet-zone size tried. For a failing payload, "
     "seven of the eight mask variants decoded and detect() returned "
     "False on the eighth, and the same symbol decoded at a larger module "
     "size -- so the data and the error correction were right and the "
     "limit was in detection.",
     "Found as an intermittent test failure and traced rather than "
     "retried: 1 to 9 failures per 120-200 codes, spread across masks 2, 4 "
     "and 6.",
     "An operator would occasionally be shown a code their phone could not "
     "read, with nothing to tell them why.",
     "A detector limit at small module sizes for particular module "
     "patterns, not an encoding fault.",
     "Applied.", "S",
     "Several hundred consecutive codes readable by an independent decoder",
     R,
     "to_png reads its own output back with OpenCV and falls through to "
     "the next-best mask when the standard's choice cannot be read, trying "
     "the standard's choice first. Three hundred consecutive codes decoded "
     "after the change, at 77 ms each. Documented in the function's "
     "docstring as a measured fallback."),

    ("F-INT-001", "C06", "P2", "Gap",
     "Desktop clipboard image import is not implemented",
     "Section 3 names desktop clipboard image import as one of the "
     "acquisition channels converging on the document pipeline.",
     "There is no clipboard image import. REC-06 built a controlled "
     "clipboard fallback for *insertion* -- putting an approved value on "
     "the clipboard -- which is the opposite direction and does not "
     "satisfy this.",
     "Read from section 3 against the implemented channels at the end of "
     "the batch.",
     "An operator who has a screenshot on the clipboard has to save it to "
     "a file before SCANER will take it.",
     "The objective lists it; section 4's mandatory scope does not, so it "
     "was not assigned to this batch.",
     "Implement clipboard image acquisition through the same intake path "
     "as a file, with the same validation.",
     "M",
     "An image pasted from the clipboard entering the document pipeline",
     "OPEN (registered for REC-08)",
     "Registered rather than silently delivered or silently dropped. Not "
     "in section 4's mandatory scope for REC-07, and section 11 forbids "
     "expanding this batch."),
]

COLUMNS = ("Finding ID", "Capability ID", "Severity", "Group", "Finding",
           "Expected behaviour", "Actual behaviour", "Source evidence",
           "Impact", "Root cause", "Recommended correction", "Effort",
           "Required verification", "REC-07 status", "REC-07 evidence")

DOMAIN = {"C05": "P Scanner", "C01": "P Scanner", "C06": "P Scanner"}


def build_new(record: tuple) -> dict:
    row = dict(zip(COLUMNS, record))
    row["Domain"] = DOMAIN.get(row["Capability ID"], "P Scanner")
    row["Dependencies"] = "None"
    row["Batch"] = ("REC-07" if row["REC-07 status"].startswith(
        ("RESOLVED", "PARTIALLY")) else "REC-08")
    for batch in ("REC-02", "REC-03", "REC-04", "REC-05", "REC-06"):
        row[f"{batch} status"] = f"Not known in {batch}"
        row[f"{batch} evidence"] = "Not applicable."
    return row


rows = list(csv.DictReader(io.open(SRC, encoding="utf-8")))
assert len(rows) == 125, len(rows)
fields = list(rows[0].keys()) + ["REC-07 status", "REC-07 evidence"]

CARRIED = (
    "Carried forward: no regression demonstrated. Backend 368 -> 463 "
    "passing with nothing deleted or weakened, companion 94 passing, "
    "browser matcher 31 passing, frontend typecheck and production build "
    "clean. See the earlier evidence column for what was done.")

carried = 0
for row in rows:
    fid = row["Finding ID"]
    previous = row["REC-06 status"]
    if fid in RESOLVED:
        row["REC-07 status"], row["REC-07 evidence"] = RESOLVED[fid]
    elif fid in PARTIAL:
        row["REC-07 status"], row["REC-07 evidence"] = PARTIAL[fid]
    elif previous.startswith(("RESOLVED", "PARTIALLY RESOLVED")):
        row["REC-07 status"] = previous if "carried forward" in previous \
            else previous + " (carried forward)"
        row["REC-07 evidence"] = CARRIED
        carried += 1
    else:
        row["REC-07 status"] = (
            f"OPEN (not in REC-07 scope; batch {row['Batch']})")
        row["REC-07 evidence"] = (
            "Not addressed in REC-07; carried forward unchanged.")

new_rows = [build_new(record) for record in NEW_FINDINGS]
rows.extend({k: n.get(k, "") for k in fields} for n in new_rows)

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)


def state(row, column="REC-07 status") -> str:
    status = row[column]
    if status.startswith("PARTIALLY RESOLVED"):
        return "partial"
    if status.startswith("RESOLVED"):
        return "full"
    return "open"


def tally(subset, column="REC-07 status") -> dict:
    counts = collections.Counter(state(r, column) for r in subset)
    return {"total": len(subset), "fully resolved": counts["full"],
            "partially resolved": counts["partial"], "open": counts["open"],
            "unresolved": counts["partial"] + counts["open"]}


print("REC-07 register:", DST)
print()
print("v6 as accepted (the baseline this batch builds on):")
for key, value in tally(rows[:125], "REC-06 status").items():
    print(f"   {key:20} {value}")
print()
print("v7:")
for key, value in tally(rows).items():
    print(f"   {key:20} {value}")
print("   by severity:", dict(sorted(
    collections.Counter(r["Severity"] for r in rows).items())))
print("   new this batch:", len(new_rows),
      "| closed in the same batch:",
      sum(1 for n in new_rows if n["REC-07 status"] == R),
      "| left open:",
      sum(1 for n in new_rows if not n["REC-07 status"].startswith(
          "RESOLVED")))
print("   resolved in REC-07 itself:",
      sum(1 for r in rows if r["REC-07 status"] == R))
print("   partially resolved in REC-07 itself:",
      sum(1 for r in rows if r["REC-07 status"] == P))
print("   carried forward as resolved:", carried)
print("   P0 unresolved:", [r["Finding ID"] for r in rows
                            if r["Severity"] == "P0" and state(r) != "full"])
print("   partially resolved:", [r["Finding ID"] for r in rows
                                 if state(r) == "partial"])
print("   unresolved by batch:", dict(sorted(collections.Counter(
    r["Batch"] for r in rows if state(r) != "full").items())))

reverted = [r["Finding ID"] for r in rows
            if r["REC-06 status"].startswith("RESOLVED")
            and state(r) != "full"]
assert not reverted, f"resolutions silently reverted: {reverted}"
print()
print(f"carry-forward assertion passed: no earlier resolution was reverted "
      f"({carried} carried)")

# Every finding section 4 assigned, accounted for explicitly -- resolved or
# partially resolved, never silently left open.
ASSIGNED = ["F-SCAN-001", "F-SCAN-002", "F-SCAN-003", "F-SCAN-004",
            "F-SCAN-005", "F-SCAN-006", "F-MOB-004", "F-MOB-005",
            "F-MOB-006", "F-MOB-007", "F-UX-003"]
by_id = {r["Finding ID"]: r for r in rows}
unaccounted = [f for f in ASSIGNED
               if by_id[f]["REC-07 status"] not in (R, P)]
assert not unaccounted, f"assigned to REC-07 and not accounted: {unaccounted}"
print(f"all {len(ASSIGNED)} findings assigned by section 4 are accounted "
      f"for: {sum(1 for f in ASSIGNED if by_id[f]['REC-07 status'] == R)} "
      f"resolved, "
      f"{sum(1 for f in ASSIGNED if by_id[f]['REC-07 status'] == P)} "
      f"partially resolved and counted as unresolved")

# Claims checked against the evidence files rather than asserted in prose.
for path, wanted in ((SCANNER_JOURNEY, 0), (MOBILE_JOURNEY, 0)):
    steps = json.load(io.open(path, encoding="utf-8"))["steps"]
    failed = [s["step"] for s in steps if not s["passed"]]
    assert len(failed) == wanted, (path, failed)
    print(f"   {path}: {len(steps)} observations, {len(failed)} failed")
security = json.load(io.open(SECURITY, encoding="utf-8"))
assert security["covered"] == security["total"], security
print(f"   {SECURITY}: {security['covered']}/{security['total']} "
      f"requirements covered")

# The accepted REC-06 baseline, asserted rather than retyped.
baseline = tally(rows[:125], "REC-06 status")
assert baseline == {"total": 125, "fully resolved": 100,
                    "partially resolved": 1, "open": 24,
                    "unresolved": 25}, baseline
print("the accepted REC-06 baseline is reproduced exactly")
