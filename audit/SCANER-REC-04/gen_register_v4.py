# -*- coding: utf-8 -*-
"""Build the REC-04 gap register from the accepted REC-03 register.

Every existing finding ID and column is preserved. Two REC-04 columns are
appended, and the findings REC-04 discovered are added with new IDs
continuing each prefix's existing sequence.

Carry-forward rule, which is the thing REC-03's generator got wrong: a
finding resolved in an earlier batch keeps its resolution unless a regression
is demonstrated. It is never reverted by a blanket default. REC-03's `else`
branch silently reverted all 20 findings REC-02 had resolved, five of them
P0, so the register contradicted the totals reported beside it. That branch
was corrected during the REC-04 entry gate; this script is written so the
same mistake cannot recur -- there is no fall-through that can change a
status, and the carry-forward is asserted at the end.
"""
import collections
import csv
import io

SRC = "audit/SCANER-REC-03/06-SCANER-Master-Gap-Register-v3.csv"
DST = "audit/SCANER-REC-04/07-SCANER-Master-Gap-Register-v4.csv"

R = "RESOLVED in REC-04"

RESOLVED = {
    "F-TEST-005": (R,
        "tests/conftest.py rewritten: a unique run directory per session "
        "(tempfile.mkdtemp with an ownership marker), an autouse "
        "module-scoped fixture that drops and recreates the schema and "
        "clears vault/quick-tools/ocr/scan-pending/outputs, and a "
        "sessionfinish that removes the run directory only when the marker "
        "proves it owns it. Verified by what was actually run, recorded in "
        "evidence/backend-test-suite.txt: 289 passed as one suite; 289 passed "
        "again on a repeat run; and every module passing when selected on its "
        "own in a separate process, in both forward and reverse order. "
        "Randomised ordering was NOT tested -- pytest-randomly is not "
        "installed and installing it is an environment change that was not "
        "authorised -- so order-independence is demonstrated for whole-suite, "
        "per-module and reversed selection, and is not claimed beyond that."),

    "F-API-001": (R,
        "modules/jobs/router.py gained RESULT_PUBLIC_KEYS and "
        "job_result_view(), so a job publishes the identifiers of what it "
        "produced (ocr_result_id, identity_result_id, extraction_result_id, "
        "classification_id, document_id, version_id, profile_id) through the "
        "documented API instead of leaving result_json unreachable. A second "
        "allow-list, BLOCK_KEYS, governs nested blocks so a later change to "
        "a report cannot quietly start publishing something else. "
        "tests/test_rec04_core_workflow.py asserts the identifier is "
        "published and that pending-output secrets are not."),

    "F-API-002": (R,
        "modules/documents/router.py gained _resolve_version(); download() "
        "honours version_id and returns the requested authorized version or a "
        "clear error, never the latest as a silent substitute. Response "
        "headers carry x-scaner-version-id, x-scaner-version-no and "
        "x-scaner-sha256. An unknown version is 404; a version belonging to "
        "another document is refused in both directions. "
        "tests/test_rec04_core_workflow.py covers all five cases; "
        "evidence/core-workflow-run.txt step 1 fetches by exact version id "
        "and verifies the bytes are byte-identical."),

    "F-API-003": (R,
        "modules/forms/router.py gained GET /forms/templates/{template_id}, "
        "raising forms.template_not_found for an unknown id, and "
        "create_template now returns the full template view including its "
        "mappings. Implemented because the core mapping workflow needs it, "
        "as section 3 directs."),

    "F-MOB-001": (R,
        "The frontend posted to /api/v1/mobile/upload/<token> with the token "
        "in the path and no header, while the route is "
        "/api/v1/mobile/upload with the token in x-scaner-pairing. Every "
        "capture answered 404, and the page reported 'Uploaded to review "
        "queue: undefined' because it never checked response.ok. The call is "
        "corrected, the response is checked, and the contract is pinned by "
        "tests/test_rec04_intake.py (10 passed): the header contract, the "
        "old path proven absent, each page arriving as its own document, "
        "nothing arriving pre-verified, and originals byte-identical on the "
        "way back out. Frontend typecheck clean and production build "
        "successful. Discovered independently during section 4 before the "
        "register entry was matched to it; the duplicate was folded into "
        "this finding rather than carried as a second row."),

    "F-MOB-002": (R,
        "pair() called the confirm endpoint one line after telling the "
        "operator to confirm on the desktop, so the backend's approval gate "
        "was satisfied by code and never by a person -- the human approval "
        "DEC-09 requires did not happen on any transfer. The confirm call "
        "now sits in an approve() handler behind its own control. The "
        "backend refusal is covered by "
        "test_an_unconfirmed_pairing_cannot_transfer (403 "
        "mobile.not_confirmed) and the frontend by "
        "test_the_capture_page_does_not_approve_its_own_pairing, which "
        "inspects the pairing-creation function in isolation rather than the "
        "whole file -- a whole-file check would pass as soon as any handler "
        "held the call, which is the defect. Verified non-vacuous: it fails "
        "against the previous version of the page. Limitation: in this "
        "single-page build the approving operator and the capturing phone "
        "are the same browser, so the separation is procedural and is "
        "enforced per pairing by the backend, not by the device."),

    "F-MOB-003": (R,
        "The token no longer appears in any URL: it travels in the "
        "x-scaner-pairing header, so it does not reach server access logs, "
        "browser history or a Referer. test_the_path_the_frontend_used_does_"
        "not_exist proves the token-in-path route is absent rather than "
        "merely unused, and test_an_upload_without_a_token_is_refused and "
        "test_an_unknown_token_is_refused cover the header path's rejections."),
}

# Findings resolved in an earlier batch whose fix REC-04 confirmed at runtime.
# The attribution stays with the batch that did the work: confirming a fix is
# not resolving it, and recording it as REC-04's would overstate this batch.
CONFIRMED = {
    "F-PDF-001": ("RESOLVED in REC-02 (confirmed at runtime in REC-04)",
        "REC-02 replaced the Linux-only /usr/share/fonts glob. REC-04 "
        "confirmed the fix against actual output rather than against the "
        "discovery code: 38 font candidates considered, Nirmala.ttf "
        "resolved, and Bengali conjuncts including the ক্ষ cluster "
        "round-trip through rendering, extraction, copy and search with no "
        "U+25A0 anywhere in the text layer "
        "(tests/test_rec04_searchable.py, 12 passed, no skips). REC-04 also "
        "closed the adjacent hole the REC-02 fix left: where no "
        "complex-script font can be loaded at all, the operation is now "
        "refused rather than writing a layer of placeholder boxes and "
        "marking the document searchable -- recorded separately as "
        "F-PDF-006."),
}

PARTIAL = {
    "F-UX-003": ("PARTIALLY RESOLVED in REC-04",
        "The functional interface is delivered and the display-only gap is "
        "closed for the capabilities REC-04 owns: processing metrics "
        "(GET /system/metrics) and the dependency inventory "
        "(GET /system/inventory) are real, measured endpoints rather than "
        "static text. The comprehensive visual redesign is deferred to "
        "REC-08 by section 7, so this is not claimed as fully resolved."),
}

# Findings discovered during REC-04, with IDs continuing each prefix.
NEW = [
    {"Finding ID": "F-PDF-002", "Capability ID": "C18", "Domain": "F PDF",
     "Severity": "P0", "Group": "Defect",
     "Finding": "Redaction processed only the first page, discarding the rest",
     "Expected behaviour":
        "Every page of the document appears in the redacted output.",
     "Actual behaviour":
        "The implementation read reader.pages[0].images and images[0].data, "
        "so a ten-page document came back as a one-page document while the "
        "job reported success.",
     "Source evidence":
        "app/backend/src/scaner/modules/pdf/router.py before this batch",
     "Impact":
        "Data loss presented as completion. Nine pages of a ten-page document "
        "left the output with nothing saying so, which is worse than a "
        "visible failure because the operator has no reason to look.",
     "Root cause":
        "Index 0 hard-coded for both pages and images; no page loop.",
     "Recommended correction":
        "Rebuild every page; refuse rather than half-apply.",
     "Dependencies": "None", "Effort": "M",
     "Required verification": "Page count preserved on a multi-page document",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence":
        "C18 was left at 0.50 with 'verify irreversible redaction by "
        "extraction test' outstanding; the verification was not performed, "
        "so this was not visible.",
     "REC-04 status": R,
     "REC-04 evidence":
        "modules/pdf/redaction.py iterates every page. "
        "test_every_page_survives_a_redaction and "
        "test_redaction_applies_to_every_page_when_no_page_is_named."},

    {"Finding ID": "F-PDF-003", "Capability ID": "C18", "Domain": "F PDF",
     "Severity": "P0", "Group": "Gap",
     "Finding": "A born-digital PDF could not be redacted at all",
     "Expected behaviour":
        "A text PDF -- the commonest thing anyone needs to redact -- can be "
        "redacted.",
     "Actual behaviour":
        "The code required an embedded raster and raised "
        "pdf.redact_unsupported otherwise. The worker then retried the "
        "deterministic failure three times.",
     "Source evidence":
        "Live probe before the fix: {'status': 'failed', 'attempts': 3}",
     "Impact":
        "The capability did not exist for the majority case.",
     "Root cause": "Only a raster path was implemented.",
     "Recommended correction":
        "Add a text path that drops overlapping runs and re-draws survivors.",
     "Dependencies": "None", "Effort": "M",
     "Required verification":
        "Redact a born-digital PDF and confirm the text is unrecoverable",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not visible without the extraction test.",
     "REC-04 status": R,
     "REC-04 evidence":
        "evidence/redaction-probe-run.txt: the same document now succeeds in "
        "one attempt and the redacted word is absent from extraction, from "
        "the raw bytes and from every decompressed content stream."},

    {"Finding ID": "F-PDF-004", "Capability ID": "C18", "Domain": "F PDF",
     "Severity": "P0", "Group": "Defect",
     "Finding": "A signed document would have been redacted silently",
     "Expected behaviour":
        "A signed document is refused, never altered without a word.",
     "Actual behaviour":
        "The protected/signed gate sat after the redact branch had already "
        "returned, so redaction never reached it.",
     "Source evidence":
        "app/backend/src/scaner/modules/pdf/router.py control flow",
     "Impact":
        "Redaction exists to change the bytes, so it is the operation most "
        "certain to invalidate a signature. Section 6 requires that signed "
        "documents are never silently altered.",
     "Root cause": "Early return placed before the guard.",
     "Recommended correction": "Gate before the branch, with a clear reason.",
     "Dependencies": "None", "Effort": "S",
     "Required verification": "A signed document is refused with pdf.signed",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not visible without the extraction test.",
     "REC-04 status": R,
     "REC-04 evidence":
        "test_a_signed_document_is_refused_rather_than_silently_altered "
        "asserts status failed, attempts == 1 and error_code 'pdf.signed'."},

    {"Finding ID": "F-OCR-003", "Capability ID": "C09",
     "Domain": "E Extraction", "Severity": "P0", "Group": "Defect",
     "Finding":
        "An ambiguous numeric date was resolved day-first and called valid",
     "Expected behaviour":
        "A date readable two ways is left unresolved with both readings "
        "offered, per 'never promote uncertain values to verified status'.",
     "Actual behaviour":
        "DATE_FORMATS listed %d/%m/%Y and not %m/%d/%Y, and the only "
        "ambiguity check was for two-digit years, so '03/04/1990' returned "
        "'1990-04-03' with status 'valid'.",
     "Source evidence":
        "fixtures/ground-truth/identity_ground_truth.json fixture "
        "12_nid_ambiguous_date expects date_of_birth null; measured output "
        "was '1990-04-03'",
     "Impact":
        "A guess that is usually right for a Bangladeshi document, presented "
        "as a verified fact, on a date of birth feeding a visa application. "
        "Usually-right is the dangerous kind of wrong here.",
     "Root cause":
        "Single-order date parsing with no two-reading check.",
     "Recommended correction":
        "Parse both orders; if both are real dates and differ, abstain.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Ambiguous dates abstain; unambiguous ones still resolve",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence":
        "Extraction accuracy had never been measured against the fixtures' "
        "ground truth, so this was not visible.",
     "REC-04 status": R,
     "REC-04 evidence":
        "extraction/engine.py normalize_value; "
        "test_a_numeric_date_readable_two_ways_is_not_resolved (4 cases) and "
        "test_an_unambiguous_date_is_still_resolved (5 cases). Measured "
        "effect: resolved-wrong 3 -> 0, required abstentions 1/7 -> 7/7."},

    {"Finding ID": "F-OCR-004", "Capability ID": "C09",
     "Domain": "E Extraction", "Severity": "P1", "Group": "Defect",
     "Finding":
        "Bengali digits were rewritten to ASCII in free-text field values",
     "Expected behaviour":
        "A stored value still matches the document it came from.",
     "Actual behaviour":
        "normalize_value folded Bengali digits for every field type, so an "
        "address reading 'বাড়ি ১২' was stored as 'বাড়ি 12'.",
     "Source evidence":
        "Measured on fixtures 08_nid_bangla_clean and 09_nid_bangla_degraded",
     "Impact":
        "The system silently rewrote a document's content and reported the "
        "result verified. The value is later filled into a form, where it "
        "disagrees with the source document.",
     "Root cause": "Digit folding applied before the type branch.",
     "Recommended correction":
        "Fold for identifier, number and date only; declare per type.",
     "Dependencies": "None", "Effort": "S",
     "Required verification": "Free text keeps its digits; typed fields fold",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not visible without ground-truth measurement.",
     "REC-04 status": R,
     "REC-04 evidence":
        "test_free_text_keeps_the_digits_the_document_uses, "
        "test_typed_fields_still_canonicalise_their_digits, "
        "test_the_schema_declares_the_normalisation_it_actually_does."},

    {"Finding ID": "F-OCR-005", "Capability ID": "C09",
     "Domain": "E Extraction", "Severity": "P1", "Group": "Defect",
     "Finding":
        "The MRZ name field was not terminated at its filler run",
     "Expected behaviour":
        "Per ICAO 9303 a run of two or more '<' ends the name.",
     "Actual behaviour":
        "Every '<' was replaced with a space and stripped, so anything after "
        "the filler stayed in the name. OCR read this fixture's trailing "
        "'<<<<' as 'CEECEEEECCC', so given_names parsed as "
        "'ARIF            CEECEEEECCC'.",
     "Source evidence":
        "Measured on fixture 01_passport_clean",
     "Impact":
        "Every clean passport looked like a visual/MRZ conflict, so "
        "given_names, document_number, nationality and sex were all "
        "unresolvable on a correct document.",
     "Root cause": "Filler treated as a separator rather than a terminator.",
     "Recommended correction": "Truncate each name part at its filler run.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "given_names parses as ARIF on the real fixture",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not visible without ground-truth measurement.",
     "REC-04 status": R,
     "REC-04 evidence":
        "identity/engine.py _parse_name_part; "
        "test_the_name_field_ends_at_its_filler_run, "
        "test_several_given_names_are_kept, "
        "test_a_multi_word_surname_is_kept."},

    {"Finding ID": "F-OCR-006", "Capability ID": "C09",
     "Domain": "E Extraction", "Severity": "P1", "Group": "Gap",
     "Finding":
        "Visual/MRZ reconciliation compared notations as raw strings",
     "Expected behaviour":
        "'Male' reconciles with MRZ 'M', 'Bangladeshi' with 'BGD'.",
     "Actual behaviour":
        "Raw string comparison, so both were conflicts on every document.",
     "Source evidence": "Measured on all six passport fixtures",
     "Impact":
        "The visual-field reconciliation the PRD requires was not happening "
        "at all. The behaviour was safe -- it abstained -- but the capability "
        "did not exist.",
     "Root cause": "No notation equivalence step.",
     "Recommended correction":
        "An explicit, short equivalence table; anything unlisted stays a "
        "conflict.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Clean passport resolves sex and nationality; a real disagreement "
        "still conflicts; a failed checksum still abstains",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not visible without ground-truth measurement.",
     "REC-04 status": R,
     "REC-04 evidence":
        "identity/engine.py _visual_matches_mrz; 8 reconciliation cases and "
        "6 must-still-conflict cases, including the OCR O-for-zero "
        "confusion, plus test_a_failed_checksum_still_abstains_on_everything."},

    {"Finding ID": "F-OCR-007", "Capability ID": "C09",
     "Domain": "E Extraction", "Severity": "P2", "Group": "Gap",
     "Finding":
        "A schema field with no candidate was omitted from the result",
     "Expected behaviour":
        "Every field the schema defines gets an answer, even 'missing'.",
     "Actual behaviour":
        "Fields with no candidate never appeared, so a caller asking about "
        "father_name got no key -- indistinguishable from 'not in this "
        "schema'.",
     "Source evidence": "Measured on fixture 10_nid_english_missing_field",
     "Impact":
        "A consumer cannot distinguish 'not found' from 'not applicable'.",
     "Root cause": "Field set derived only from candidates and MRZ values.",
     "Recommended correction": "Pass the schema's field ids through.",
     "Dependencies": "None", "Effort": "S",
     "Required verification": "An unfound schema field is explicitly missing",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not visible without ground-truth measurement.",
     "REC-04 status": R,
     "REC-04 evidence":
        "test_a_schema_field_with_no_candidate_is_explicitly_missing."},

    {"Finding ID": "F-SCAN-007", "Capability ID": "C04", "Domain": "B Scan",
     "Severity": "P1", "Group": "Gap",
     "Finding":
        "A clipped document was not told it was clipped when detection failed",
     "Expected behaviour":
        "Section 4: never silently crop away important document content. The "
        "operator is told when part of the document is outside the frame.",
     "Actual behaviour":
        "touches_frame_edge_possibly_clipped required a detected quad, so a "
        "document clipped badly enough that detection failed -- the worse "
        "case -- received only "
        "'no_document_detected_manual_corners_required'.",
     "Source evidence":
        "fixtures/synthetic/08_partially_clipped.png analysed before the fix",
     "Impact":
        "'Draw the corners manually' reads as 'the software could not find "
        "it', not 'part of your document is not in the picture'. Manual "
        "corners cannot recover content that was never captured.",
     "Root cause": "The clipping check was inside the quad-dependent branch.",
     "Recommended correction":
        "Check the page region against the frame border independently of "
        "detection.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "The clipped fixture warns; well-framed fixtures and an image with "
        "no document do not",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence":
        "The difficult fixtures had not been exercised against asserted "
        "warning sets.",
     "REC-04 status": R,
     "REC-04 evidence":
        "scan/processing.py content_at_frame_edge; "
        "tests/test_rec04_scan_quality.py 30 passed, pinning each fixture's "
        "warning set including that a well-framed document is NOT called "
        "clipped and an image with no document is NOT called clipped."},

    {"Finding ID": "F-MOB-009", "Capability ID": "C01", "Domain": "A Intake",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "Multi-file and multi-image intake dropped every item but the first",
     "Expected behaviour":
        "Section 4: multi-document and multi-page processing. Every selected "
        "or pasted page is imported.",
     "Actual behaviour":
        "The mobile page sent only files[0] from a 'multiple' file input, and "
        "the clipboard handler used .find() so only the first pasted image "
        "was imported. Neither said anything about the rest.",
     "Source evidence":
        "app/frontend/src/MobileCapture.tsx, app/frontend/src/ScanStudio.tsx",
     "Impact":
        "Silent page loss on the intake path -- the same class of error as "
        "the single-page redaction defect, in a different module.",
     "Root cause": "Index 0 and .find() where a loop was needed.",
     "Recommended correction": "Import every item; report what was sent.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Several pages each arrive as their own document",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": R,
     "REC-04 evidence":
        "test_several_pages_each_arrive_as_their_own_document; both pages "
        "corrected and the frontend production build verified."},

    {"Finding ID": "F-PDF-005", "Capability ID": "C14", "Domain": "F PDF",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "Duplicate-layer prevention keyed on a character count",
     "Expected behaviour":
        "Section 6: duplicate-layer prevention. A page that is already "
        "searchable does not receive a second text layer.",
     "Actual behaviour":
        "The guard skipped a page only when content_kind == 'native_text'. A "
        "scanned page already made searchable classifies as 'mixed', so a "
        "second run stacked a second invisible layer.",
     "Source evidence": "modules/pdf/router.py searchable branch",
     "Impact":
        "Every word extracted and copied twice; a search matched the same "
        "position twice.",
     "Root cause":
        "State inferred from a character count instead of read from the page.",
     "Recommended correction":
        "Detect an existing invisible text layer on the page itself.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Running searchable twice does not stack a second layer",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": R,
     "REC-04 evidence":
        "_has_invisible_text_layer reads the page's content stream for a "
        "'3 Tr' operator; "
        "test_running_searchable_twice_does_not_stack_a_second_layer also "
        "asserts each word still appears exactly once after two passes."},

    {"Finding ID": "F-PDF-006", "Capability ID": "C14", "Domain": "F PDF",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "A Bangla text layer was written in Helvetica as placeholder boxes",
     "Expected behaviour":
        "A document marked searchable contains searchable text.",
     "Actual behaviour":
        "With no complex-script font loadable, the layer was written in "
        "Helvetica, turning every Bangla glyph into U+25A0 while the document "
        "was still reported searchable.",
     "Source evidence":
        "Demonstrated: Helvetica rendering of 'বাংলা' extracts as '■■■■■'",
     "Impact":
        "Search and copy both return rubbish and nothing says so.",
     "Root cause": "Silent fallback to a font that cannot render the script.",
     "Recommended correction":
        "Refuse with pdf.font_unavailable and name the remedy.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Bangla OCR text with no font available is refused, not written",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence":
        "REC-02 fixed the Linux-only font glob; the no-font-at-all path was "
        "not examined.",
     "REC-04 status": R,
     "REC-04 evidence":
        "test_bangla_ocr_text_is_refused_when_no_font_can_be_loaded; "
        "test_helvetica_turns_bangla_into_placeholder_boxes pins the "
        "behaviour the guard prevents so the guard cannot become dead weight."},

    {"Finding ID": "F-UX-006", "Capability ID": "C30", "Domain": "J Jobs",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "Every job failure was retried three times and reported as 'ApiError'",
     "Expected behaviour":
        "Section 7: batch job lifecycle and partial failure handling, with "
        "accurate error reporting.",
     "Actual behaviour":
        "The worker retried every exception up to max_attempts and recorded "
        "type(exc).__name__, so a deterministic 4xx refusal burned three "
        "attempts and the operator was told only 'ApiError'.",
     "Source evidence": "modules/jobs/worker.py before this batch",
     "Impact":
        "Wasted work on every rejected document, and an error message that "
        "told the operator nothing about what to do.",
     "Root cause": "No distinction between a refusal and a transient fault.",
     "Recommended correction":
        "Fail a 4xx ApiError immediately with its real code; keep retrying "
        "transient faults.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "A deterministic refusal has attempts == 1 and its real error code",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": R,
     "REC-04 evidence":
        "worker.py distinguishes deterministic refusals and records "
        "retryable on the job event; the signed and protected redaction "
        "tests assert attempts == 1 and error_code 'pdf.signed' / "
        "'pdf.protected'."},

    {"Finding ID": "F-EVID-002", "Capability ID": "C18", "Domain": "P Evidence",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "The job-result allow-list stripped the redaction fidelity disclosure",
     "Expected behaviour":
        "Section 6: unsupported PDF features are explicitly disclosed. An "
        "operator deciding whether an output is safe to hand over can see how "
        "it was produced.",
     "Actual behaviour":
        "job_result_view filtered to top-level keys and dropped the whole "
        "redaction report, including the statement that the output's "
        "typography had been rebuilt.",
     "Source evidence": "modules/jobs/router.py RESULT_PUBLIC_KEYS",
     "Impact": "A disclosure the API strips out is not a disclosure.",
     "Root cause":
        "The allow-list was added for identifiers and never revisited for "
        "nested reports.",
     "Recommended correction":
        "Publish the block, itself governed by a second allow-list.",
     "Dependencies": "F-API-001", "Effort": "S",
     "Required verification":
        "The fidelity text reaches the job result; nothing else is published",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": R,
     "REC-04 evidence":
        "BLOCK_KEYS in modules/jobs/router.py; "
        "test_the_fidelity_disclosure_reaches_the_job_result and "
        "test_the_published_block_is_itself_filtered."},

    {"Finding ID": "F-PDF-007", "Capability ID": "C14", "Domain": "F PDF",
     "Severity": "P2", "Group": "Defect",
     "Finding":
        "A non-PDF source raised a bare PdfStreamError, retried three times",
     "Expected behaviour":
        "A clear, actionable refusal naming the remedy.",
     "Actual behaviour":
        "An image handed to the searchable operation was read as a PDF; the "
        "operator saw error_code 'PdfStreamError'.",
     "Source evidence": "Observed while building the C14 tests",
     "Impact": "Unactionable error; wasted retries.",
     "Root cause": "No source type check before parsing.",
     "Recommended correction":
        "Refuse with pdf.not_a_pdf and name image_to_pdf as the remedy.",
     "Dependencies": "None", "Effort": "S",
     "Required verification": "A non-PDF source is refused with pdf.not_a_pdf",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": R,
     "REC-04 evidence":
        "test_a_non_pdf_source_is_refused_with_a_usable_reason asserts "
        "attempts == 1 and error_code 'pdf.not_a_pdf'."},

    {"Finding ID": "F-PDF-008", "Capability ID": "C18", "Domain": "F PDF",
     "Severity": "P2", "Group": "Limitation",
     "Finding":
        "A page with several embedded images cannot be redacted",
     "Expected behaviour":
        "Section 6: unsupported PDF features are explicitly disclosed.",
     "Actual behaviour":
        "The raster path rebuilds a single page image, so a page embedding "
        "more than one would lose the others.",
     "Source evidence": "modules/pdf/redaction.py raster path",
     "Impact":
        "Such a page cannot be redacted. It is refused rather than "
        "half-applied, so no content is lost silently -- but the limit is "
        "real and remains.",
     "Root cause": "Single-raster page rebuild.",
     "Recommended correction":
        "Composite every image object, or rasterize the page (needs a "
        "rasterizer dependency, none installed).",
     "Dependencies": "A PDF rasterizer", "Effort": "M",
     "Required verification":
        "Such a page is refused with redact.multiple_images_unsupported",
     "Batch": "REC-09",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "OPEN (disclosed limitation; batch REC-09)",
     "REC-04 evidence":
        "test_a_page_with_several_images_is_refused_rather_than_half_redacted "
        "asserts the refusal and that the message says it would lose content. "
        "Recorded as a limitation, not claimed as support."},

    {"Finding ID": "F-SEC-010", "Capability ID": "C31",
     "Domain": "M Security", "Severity": "P0", "Group": "Defect",
     "Finding":
        "The default startup path granted itself permission to store data "
        "unencrypted",
     "Expected behaviour":
        "Starting SCANER without a database key fails closed. Permission to "
        "store data unencrypted comes from the person starting the program.",
     "Actual behaviour":
        "packaging/launcher.py ran "
        "env.setdefault(\"SCANER_ALLOW_PLAINTEXT_SYNTHETIC\", \"1\") for "
        "every non-production start, so the application's own guard was "
        "satisfied before it was consulted. Starting with no key produced a "
        "running server, HTTP 200 on /health, and a database whose first "
        "sixteen bytes read 'SQLite format 3' -- plaintext.",
     "Source evidence":
        "evidence/startup-fail-closed.txt, recorded while the defect was live",
     "Impact":
        "The product's central promise is that identity documents are "
        "encrypted at rest. An operator who starts SCANER the ordinary way, "
        "without setting a key, gets an unencrypted workspace and is told "
        "nothing -- not at startup, not in the log, not in the interface. "
        "F-SEC-005 was recorded resolved because the guard is real and the "
        "refusal is correct; the guard was simply never reached from the "
        "path people actually use.",
     "Root cause":
        "A convenience default in the launcher answered a security question "
        "on the caller's behalf. The same shape as F-MOB-002, where the "
        "capture page confirmed its own pairing: a guard that the caller "
        "satisfies automatically is not a guard, and neither source review "
        "of the guard nor a green suite will show it.",
     "Recommended correction":
        "Refuse without a key unless the operator sets the permission "
        "explicitly; warn loudly when they do.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Start the launcher with no key through the default path and confirm "
        "it refuses and writes no database",
     "Batch": "REC-04",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence":
        "REC-03 verified the fail-closed behaviour of the MIGRATION path and "
        "recorded it as F-SEC-005 resolved. The startup path was not "
        "exercised without a key, so this was not visible.",
     "REC-04 status": R,
     "REC-04 evidence":
        "The setdefault is removed. Without a key the launcher refuses with "
        "exit 2, names both options, states that the database would be "
        "UNENCRYPTED, and writes nothing to the data directory. With "
        "SCANER_DB_KEY it starts and the database does not begin with the "
        "SQLite magic string. With SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1 "
        "explicitly set it still starts, now behind a warning. "
        "tests/test_rec04_startup.py, 6 passed, drives the launcher as a "
        "subprocess rather than importing it, because the defect was in what "
        "the launcher passes to the child process. The production gate is "
        "asserted unchanged. Evidence: evidence/startup-fail-closed.txt."},

    {"Finding ID": "F-OCR-008", "Capability ID": "C07", "Domain": "D OCR",
     "Severity": "P1", "Group": "Limitation",
     "Finding":
        "Bangla OCR accuracy is materially below English and mixed",
     "Expected behaviour":
        "Section 5: English, Bangla and mixed-language OCR, with accuracy "
        "measured against fixture ground truth and limitations reported.",
     "Actual behaviour":
        "Measured mean similarity: English 1.000, mixed 0.986, Bangla 0.670 "
        "across clean and degraded variants. Two NID fields on "
        "08_nid_bangla_clean were not read at all.",
     "Source evidence": "evidence/extraction-measurement.txt",
     "Impact":
        "Bangla identity fields are more often left unresolved and need "
        "manual entry. It is not disguised: the affected fields are left "
        "unresolved rather than guessed, which is why the measured "
        "resolved-wrong count is zero despite the weak OCR.",
     "Root cause":
        "Tesseract's Bengali model on synthetic renderings. An engine "
        "limitation, not a pipeline defect.",
     "Recommended correction":
        "Evaluate an alternative or retrained Bengali model through the "
        "existing C40 engine interface.",
     "Dependencies": "C40 engine interface (now complete)", "Effort": "L",
     "Required verification":
        "Re-measure against the same fixtures after an engine change",
     "Batch": "REC-10",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence":
        "Bangla accuracy had never been quantified.",
     "REC-04 status": "OPEN (quantified this batch; batch REC-10)",
     "REC-04 evidence":
        "Quantified rather than resolved. Reported as the weak point of "
        "deliverable 4 rather than left unstated."},
]

rows = list(csv.DictReader(io.open(SRC, encoding="utf-8")))
assert len(rows) == 81, len(rows)
fields = list(rows[0].keys()) + ["REC-04 status", "REC-04 evidence"]

carried = 0
for row in rows:
    fid = row["Finding ID"]
    previous = row["REC-03 status"]
    if fid in RESOLVED:
        row["REC-04 status"], row["REC-04 evidence"] = RESOLVED[fid]
    elif fid in PARTIAL:
        row["REC-04 status"], row["REC-04 evidence"] = PARTIAL[fid]
    elif fid in CONFIRMED:
        assert previous.startswith("RESOLVED"), fid
        row["REC-04 status"], row["REC-04 evidence"] = CONFIRMED[fid]
    elif previous.startswith("RESOLVED"):
        # A resolution is undone only by a demonstrated regression, and none
        # was demonstrated for any finding in this batch: the full suite
        # passes and every REC-03 runtime check was re-run (recovery drill
        # 10/10, core workflow 10/10).
        row["REC-04 status"] = previous + " (carried forward)" \
            if "carried forward" not in previous else previous
        row["REC-04 evidence"] = (
            "Carried forward: no regression demonstrated. The REC-03 "
            "verification was re-run in REC-04 -- recovery drill 10/10, core "
            "workflow 10/10, full suite green -- so the resolution stands. "
            "See the earlier evidence column for what was done.")
        carried += 1
    else:
        row["REC-04 status"] = (
            f"OPEN (not in REC-04 scope; batch {row['Batch']})")
        row["REC-04 evidence"] = (
            "Not addressed in REC-04; carried forward unchanged.")

rows.extend({k: n.get(k, "") for k in fields} for n in NEW)

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)


def resolved(row) -> bool:
    return row["REC-04 status"].startswith(("RESOLVED", "PARTIALLY RESOLVED"))


print("findings:", len(rows))
print("by severity:", dict(sorted(
    collections.Counter(r["Severity"] for r in rows).items())))
print("new this batch:", len(NEW))
print("resolved in REC-04 itself:",
      sum(1 for r in rows if r["REC-04 status"] == R))
print("partially resolved in REC-04:",
      sum(1 for r in rows if r["REC-04 status"].startswith("PARTIALLY")))
print("carried forward as resolved:", carried)
print("cumulatively resolved:", sum(1 for r in rows if resolved(r)))
print("open:", sum(1 for r in rows if not resolved(r)))
print("P0 open:", sum(1 for r in rows
                      if r["Severity"] == "P0" and not resolved(r)))
print("P0 total:", sum(1 for r in rows if r["Severity"] == "P0"))
print("by batch:", dict(sorted(
    collections.Counter(r["Batch"] for r in rows).items())))

# The regression REC-03's generator introduced must not recur. Every finding
# that was resolved before this batch must still read as resolved.
reverted = [r["Finding ID"] for r in rows
            if r["REC-03 status"].startswith("RESOLVED") and not resolved(r)]
assert not reverted, f"resolutions silently reverted: {reverted}"
print()
print(f"carry-forward assertion passed: no earlier resolution was reverted "
      f"({carried} carried)")
