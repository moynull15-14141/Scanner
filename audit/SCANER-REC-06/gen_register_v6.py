# -*- coding: utf-8 -*-
"""Build the REC-06 gap register from the accepted REC-05 register.

Two changes to how this generator works, both required by the Main
Architect's §2 corrections.

First, counting. Every earlier generator treated "PARTIALLY RESOLVED" as
resolved, which made one partially resolved finding look like a closed one
and every cumulative total slightly generous. Fully resolved, partially
resolved and open are now counted separately, and "unresolved" means
partially resolved plus open. The REC-05 register is unchanged on disk;
only the arithmetic over it is corrected, and the figures the earlier
batches reported are preserved beside the corrected ones rather than
overwritten.

Second, nothing else changes. There is still no fall-through that can
change a status, a resolution is still undone only by a demonstrated
regression, and the carry-forward is still asserted at the end.
"""
import collections
import csv
import io

SRC = "audit/SCANER-REC-05/07-SCANER-Master-Gap-Register-v5.csv"
DST = "audit/SCANER-REC-06/07-SCANER-Master-Gap-Register-v6.csv"

R = "RESOLVED in REC-06"
JOURNEY = "audit/SCANER-REC-06/evidence/desktop-journey.json"

RESOLVED = {
    "F-DESK-001": (R,
        "The crash had a single cause: focused_control() returned a "
        "dictionary and every caller treated it as a control. companion/"
        "uia.py now returns a Control object backed by a real UIA element, "
        "with identity, supported patterns, state and read-back, and "
        "companion/windows_uia.py is a shim forwarding to it so nothing "
        "that imported the old name breaks. Runtime evidence: the §9 "
        "journey focuses a native Win32 EDIT, reads it as "
        "control_type=Edit with patterns ['value','legacy'], and completes "
        "ten insertions -- step 4 and step 9/10, PASS, four consecutive "
        "runs. A dictionary cannot do that."),

    "F-DESK-002": (R,
        "The guard read is_password off a dict with getattr, which is "
        "always False. uia.Control.is_password reads CurrentIsPassword off "
        "the element and returns True when the property cannot be read at "
        "all: an unknown security classification is not an invitation to "
        "type into it. insertion.classify_control checks it before the "
        "label policy, so a control that reports itself a password is "
        "refused whatever it is called. Runtime evidence: the journey's "
        "ES_PASSWORD field reports is_password true and is refused with "
        "reason password_control, and the field is read back empty. Test "
        "evidence: test_insertion.py asserts a control named 'Given name' "
        "that reports itself a password is refused, and that one which "
        "becomes a password after the preview is refused at insertion."),

    "F-DESK-003": (R,
        "set_value was never called; the panel wrote to a Python attribute "
        "and called it a fill. Insertion now goes through "
        "Control.set_value, which writes through ValuePattern or the "
        "legacy pattern and refuses when the control is read-only on "
        "either -- and insertion.insert reports filled only after reading "
        "the control back and finding the value there. A control that "
        "accepts the call and keeps nothing is reported not_accepted, "
        "which test_insertion.py asserts with a control written to do "
        "exactly that. Runtime evidence: ten values read back through UI "
        "Automation and again through the Win32 window text, which is the "
        "control's own storage; the two agree for all ten."),

    "F-DESK-004": (R,
        "The adapter had its own BLOCKED regex and its own ALIASES table "
        "and never asked the server anything. Both are gone. "
        "companion/adapter.py reads src/shared/field-registry.json, the "
        "same file the browser's generated module is built from and the "
        "backend loads directly, and the blocked categories come from the "
        "policy the server publishes at /api/v1/integration/policy, "
        "compiled locally for marking only. Eligibility is never decided "
        "locally: the companion asks the shared readiness service and "
        "shows what it says. test_parity_with_browser.py runs the real "
        "browser matcher under Node and the desktop matcher over the same "
        "39 labels and compares source key, confidence and ambiguity; the "
        "companion's tests compile the server's real published policy "
        "rather than a look-alike."),

    "F-DESK-005": (R,
        "The panel listed raw profile objects. quick_insert.py section 3 "
        "searches through the integration endpoint, lists display names, "
        "and on selection loads the profile's field eligibility and -- "
        "where the person holds more than one -- offers a document "
        "instance chooser, auto-selecting a single current instance. "
        "Runtime evidence: the panel screenshot "
        "evidence/shots/03-quick-insert-panel.png, taken during the "
        "journey with the person selected, shows the chooser reading "
        "'Synthetic passport (passport_like) -- current' and twenty rows "
        "of fields."),

    "F-DESK-006": (R,
        "There was no preview and no confirmation. There is now no path "
        "without one: every fill action in the panel ends at "
        "workflow.preview, which asks the server what may be released and "
        "writes nothing, and only confirm_and_insert -- a separate, "
        "explicit button, disabled until a preview exists -- reaches a "
        "control. Runtime evidence: journey step 8 records every control "
        "in the window still empty after the preview, and step 9 records "
        "the insertion that follows the confirmation. "
        "test_workflow.py::test_there_is_no_path_from_nothing_to_an_"
        "insertion and ::test_a_preview_is_single_use pin it."),

    "F-DESK-007": (R,
        "ClipboardGuard existed and nothing referenced it. clipboard.offer "
        "is now the panel's only route to the clipboard and it refuses "
        "before it copies: a destination blocked by policy, a password "
        "control, the secure desktop, a protected process or an "
        "unidentified target gets no fallback. What it does copy is the "
        "one approved value, with the disclosure and the manual paste "
        "guidance, and it asks Windows to keep the value out of clipboard "
        "history and cloud sync. Runtime evidence: offered for a "
        "read-only field, refused for the password field, the value "
        "observed on the real clipboard and observed gone afterwards."),

    "F-DESK-008": (R,
        "The panel passed a string where a dict was expected. The panel no "
        "longer constructs those payloads at all: workflow.py builds every "
        "request and the panel arranges widgets. The shapes are exercised "
        "by 22 workflow tests and by the runtime journey, which completes "
        "the whole sequence through the same code the panel calls."),

    "F-DOC-001": (R,
        "Three alias tables became one. src/shared/field-registry.json is "
        "authoritative: nineteen fields, each with its level (person or "
        "document), type, English and Bangla aliases, autocomplete tokens, "
        "disqualifiers and -- for document-level keys -- the document "
        "types they belong to, plus the confidence tiers both matchers "
        "use. The backend and the companion read it directly; "
        "src/shared/generate_field_artifacts.py generates the extension's "
        "field-registry.generated.js and the two aliases.json files, and "
        "--check fails if any generated copy has drifted. The extension's "
        "shipped aliases.json is no longer dead: it is generated from the "
        "same source and the package includes the generated module, which "
        "fields.js refuses to run without. Evidence: 14 parity tests in "
        "test_rec06_field_registry_parity.py, 4 behavioural parity tests "
        "against the live browser matcher, and the 31 inherited browser "
        "matcher tests passing unchanged."),
}

#: Findings this batch discovered. Every one was found by running the code
#: against something real, which is why they are here and not in REC-05.
NEW = [
    {"Finding ID": "F-PRV-001", "Capability ID": "C20", "Domain": "E Profiles",
     "Severity": "P0", "Group": "Data integrity",
     "Finding":
        "A document-level value was reusable with no document instance "
        "behind it",
     "Expected behaviour":
        "PRD C21 and U09: a value that describes a document is released "
        "only from a current, verified document instance, and the operator "
        "confirms which document it came from.",
     "Actual behaviour":
        "_readiness in modules/profiles/router.py reached its document "
        "checks only when field.scope == 'document', and scope is supplied "
        "by the caller in the request body. A document-level key -- "
        "document_number, issue_date, expiry_date -- written with "
        "scope='person' skipped the currency, expiry, lifecycle and "
        "evidence-accessibility checks entirely and became reusable on "
        "verification alone. Nothing validated scope either: any string "
        "was accepted.",
     "Source evidence":
        "Addendum 01's observation, reproduced: REC-05's own browser "
        "verification harness wrote every field at person scope, which is "
        "why a synthetic form received passport number, issue date and "
        "expiry date while the extension truthfully reported no documents "
        "linked to the selected person.",
     "Impact":
        "The strongest data-integrity rule in the product -- a document "
        "value comes from a document -- could be bypassed by the caller, "
        "on every surface at once, by saying the field was person-level.",
     "Root cause":
        "The level of a field was taken from the request rather than from "
        "the field registry, so the checks sat behind a door the caller "
        "held the key to.",
     "Recommended correction": "Applied; see the REC-06 evidence column.",
     "Dependencies": "None", "Effort": "M",
     "Required verification":
        "A document-level key refused at person scope; a legacy row "
        "failing closed; the same rule observed on all four surfaces",
     "Batch": "REC-06",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": "Not known in REC-05",
     "REC-05 evidence":
        "Present throughout REC-05 and not detected there; the REC-05 "
        "harness created the state rather than catching it.",
     "REC-06 status": R,
     "REC-06 evidence":
        "The level now comes from the shared registry, not from the "
        "caller. core/field_registry.py answers is_document_field for "
        "every key, unknown keys resolve to person level -- an approved "
        "custom field, never a document one -- and _readiness enters its "
        "document branch whenever the registry says the key is "
        "document-level, whatever the caller claimed. set_field refuses a "
        "document-level key with no link (422 "
        "profile.document_field_requires_instance), refuses a type "
        "mismatch (422 profile.field_not_valid_for_document_type) and "
        "validates scope (422 profile.invalid_scope). A row already in a "
        "database from before the fix fails closed with "
        "document_field_without_document_instance and is not proposed. "
        "The three duplicated proposal loops -- PDF, browser, desktop -- "
        "were converged onto contract.propose, so the rule cannot reach "
        "one surface and miss another, and propose now blocks "
        "multiple_document_instances and mixed_document_instances and "
        "returns per-target provenance that is folded into the binding "
        "hash and re-checked at confirm. Evidence: 20 tests in "
        "test_rec06_provenance.py including a parametrised parity case "
        "over browser_dom, windows_uia, quick_insert and pdf_acroform; "
        "and the live browser re-run, which failed on exactly those three "
        "fields until its fixture linked a passport."},

    {"Finding ID": "F-PRV-002", "Capability ID": "C20", "Domain": "E Profiles",
     "Severity": "P2", "Group": "Input validation",
     "Finding": "The scope of a profile field was never validated",
     "Expected behaviour":
        "A field is person-scoped or document-scoped. Nothing else.",
     "Actual behaviour":
        "FieldBody.scope accepted any string. A typo stored a field with a "
        "scope no code tested for, which meant it was treated as "
        "person-level by omission.",
     "Source evidence": "Read while investigating F-PRV-001.",
     "Impact":
        "Quiet divergence between what a record says about itself and what "
        "the code does with it.",
     "Root cause": "No validation on an enumerated field.",
     "Recommended correction": "Applied.",
     "Dependencies": "None", "Effort": "S",
     "Required verification": "An invalid scope refused with a named code",
     "Batch": "REC-06",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": "Not known in REC-05",
     "REC-05 evidence": "Not applicable.",
     "REC-06 status": R,
     "REC-06 evidence":
        "set_field returns 422 profile.invalid_scope for anything that is "
        "not person or document, and forces scope to document for a "
        "document-level key. Covered in test_rec06_provenance.py."},
]

NEW.extend([
{'Finding ID': 'F-DESK-009', 'Capability ID': 'C41', 'Domain': 'O Desktop', 'Severity': 'P0', 'Group': 'Defect', 'Finding': 'Pattern objects were returned untyped, so no real control was writable', 'Expected behaviour': 'A control that supports ValuePattern can be written through it.', 'Actual behaviour': 'IUIAutomationElement.GetCurrentPattern returns IUnknown. The code returned it straight to the caller, so supports() said yes -- the object is not None -- while every typed property on it raised AttributeError. read_only caught that and failed closed to True, and set_value therefore refused every real control in existence.', 'Source evidence': 'Found by focusing a native Win32 EDIT and asking for its value pattern; every unit test passed because SyntheticControl has real attributes.', 'Impact': 'The companion could not insert into anything at all. The failure was silent and well-behaved: it reported the control as read-only.', 'Root cause': 'A COM interface boundary crossed without QueryInterface, and a test double that could not exhibit the difference.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'An insertion into a real Windows control, read back', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': "uia._pattern QueryInterfaces to the pattern's own interface and treats a failure to obtain it as unsupported, which is the honest answer and makes the caller refuse. Verified against a real EDIT: IsReadOnly False, SetValue accepted, value read back through UIA and through Win32. The §9 journey would fail without it."},
{'Finding ID': 'F-DESK-010', 'Capability ID': 'C41', 'Domain': 'O Desktop', 'Severity': 'P0', 'Group': 'Defect', 'Finding': 'Control types were read from a localized string, so nothing matched', 'Expected behaviour': 'The set of control types SCANER will fill is compared against what the control reports.', 'Actual behaviour': "control_type read CurrentLocalizedControlType, which is a string for a person to read: lower-cased, and translated. 'edit' is not 'Edit', so INSERTABLE_CONTROL_TYPES matched nothing -- and on a Windows installed in another language it would have matched nothing in a different way.", 'Source evidence': "Observed on this machine: a native EDIT reported 'edit' and was classified unsupported_control_type.", 'Impact': 'Every control on the machine was refused as an unsupported type, and the bug was invisible in English-only reasoning.', 'Root cause': 'A display string used as an identifier.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'A real Edit control classified as insertable, in any locale', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': "control_type now reads the numeric CurrentControlType and maps it through CONTROL_TYPES, which is identical in every locale; localized_control_type remains available for showing to the operator. Verified: control_type 'Edit', localized 'edit'."},
{'Finding ID': 'F-DESK-011', 'Capability ID': 'C41', 'Domain': 'O Desktop', 'Severity': 'P1', 'Group': 'Defect', 'Finding': 'Fill-this-window found one control, because it never left the control', 'Expected behaviour': "Filling a chosen window inspects that window's controls.", 'Actual behaviour': "top_level_window used the control's own native window handle. A child EDIT carries its own, so the 'window' returned was the edit box, and its descendants numbered zero.", 'Source evidence': 'Observed: 0 descendants where the form has 47.', 'Impact': 'Fill All Matched Fields could never match more than the focused control.', 'Root cause': 'A window handle and a control handle are both HWNDs, and the difference was not asked about.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': "A window scan returning the window's controls", 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': 'top_level_window walks to GA_ROOT. Verified: 47 descendants, of which exactly the 20 EDIT controls are of an insertable type; the journey fills ten of them in one action.'},
{'Finding ID': 'F-DESK-012', 'Capability ID': 'C41', 'Domain': 'O Desktop', 'Severity': 'P0', 'Group': 'Data loss', 'Finding': 'A legacy write erased a label it should have refused', 'Expected behaviour': 'SCANER writes only into controls that accept a value, and never damages anything.', 'Actual behaviour': "'Text' was in INSERTABLE_CONTROL_TYPES. A Windows STATIC label is a UIA Text element exposing the legacy pattern, and the legacy write path -- unlike the value path -- did not check read-only. A legacy SetValue on a label returns without error and erases the label.", 'Source evidence': "Observed on the synthetic form: the caption 'Full name' was blanked.", 'Impact': 'Read-back would have reported the field as not inserted, correctly, but the label was already gone. That is the difference between reporting a failure and not causing one.', 'Root cause': 'An input-shaped set that included a label type, and one of two write paths missing the check the other had.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'A label offered no fill, and refused if one is attempted', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': 'Text is out of the insertable set -- a UIA Text element is a label, not an input -- and the legacy path now honours read-only as the value path always did. Verified: set_value on the label raises control_read_only and the caption is intact; the window scan returns 20 controls, not 40.'},
{'Finding ID': 'F-DESK-013', 'Capability ID': 'C41', 'Domain': 'O Desktop', 'Severity': 'P1', 'Group': 'Defect', 'Finding': 'The clipboard fallback wrote to address zero on first real use', 'Expected behaviour': 'The fallback puts one approved value on the Windows clipboard.', 'Actual behaviour': "ctypes assumes a C int return, so GlobalAlloc's 64-bit HGLOBAL came back truncated. GlobalLock was handed a broken handle, returned NULL, and memmove wrote to address zero.", 'Source evidence': 'Observed: OSError, access violation writing 0x0, the first time the fallback ran against a real clipboard.', 'Impact': 'The one feature §8 asks for crashed the panel the first time an operator used it.', 'Root cause': 'Missing argtypes and restypes on Win32 calls, and a test double with no handles to truncate.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'A copy and a read-back through the real clipboard', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': 'Explicit argtypes and restypes on every handle-returning call, a named refusal when an allocation or lock fails, and GlobalFree when SetClipboardData does not take ownership -- the difference between a failed copy and a leak on every failed copy. Verified by a real round trip, and in the §9 journey.'},
{'Finding ID': 'F-DESK-014', 'Capability ID': 'C41', 'Domain': 'O Desktop', 'Severity': 'P1', 'Group': 'Privacy', 'Finding': 'Clearing the clipboard restored the previous approved value', 'Expected behaviour': 'Temporary sensitive clipboard content is cleared; content the operator placed there is left alone.', 'Actual behaviour': "The clean-up restored whatever was on the clipboard before. After a second fallback, what was there before was the first approved value, so 'cleared' left a verified value sitting on the clipboard.", 'Source evidence': 'Observed in the runtime run: the step reporting the clipboard cleared found the previous approved value on it.', 'Impact': 'A value the operator was told would be removed stayed available to anything that reads the clipboard.', 'Root cause': "Restoring the previous content is right for the operator's own content and wrong for SCANER's.", 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'Two fallbacks in a row leaving nothing of either on the clipboard', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': "The guard keeps digests of what it placed -- digests, not values, since the point of a clean-up is not to hold a copy of what it is cleaning up -- and blanks rather than restores when the previous content was its own. The operator's own content is still restored. Covered by three tests in test_clipboard.py and observed in the journey."},
{'Finding ID': 'F-DESK-015', 'Capability ID': 'C41', 'Domain': 'O Desktop', 'Severity': 'P3', 'Group': 'Usability', 'Finding': 'A Submit button was refused for being read-only', 'Expected behaviour': 'A refusal tells the operator something they can act on.', 'Actual behaviour': "State was checked before type, so a Submit button came back 'read-only' -- true, and useless.", 'Source evidence': "Observed in the journey's negative evidence.", 'Impact': 'An operator cannot tell a misconfigured field from a button.', 'Root cause': 'Check order.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'A button refused as a button', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': "What a control is now comes before what state it is in. Verified: reason unsupported_control_type, 'SCANER does not fill a Button control.'"},
{'Finding ID': 'F-GOV-001', 'Capability ID': 'C00', 'Domain': 'A Governance', 'Severity': 'P2', 'Group': 'Reporting', 'Finding': 'Cumulative metrics counted partially resolved findings as resolved', 'Expected behaviour': 'Fully resolved, partially resolved and open are distinct states and are counted separately.', 'Actual behaviour': "Every generator since REC-03 used a single resolved() predicate that returned true for both RESOLVED and PARTIALLY RESOLVED, so each batch's cumulative total was generous by the number of partial findings.", 'Source evidence': 'Main Architect §2, confirmed by recounting the accepted v5 register.', 'Impact': 'Reported completion was slightly higher than the evidence supports, in the direction that flatters the work.', 'Root cause': 'A predicate written once for convenience and never revisited.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'A recount of the accepted register agreeing with the Architect', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': "This generator counts the three states separately and reports unresolved as partial plus open. Recounting the accepted v5 register gives 111 total, 78 fully resolved, 1 partially resolved (F-UX-003) and 32 open -- 33 unresolved, 4 of them P0 -- which is the Architect's corrected baseline exactly. The agent-reported historical figures are preserved in deliverable 01 beside the corrected ones."},
{'Finding ID': 'F-EVD-001', 'Capability ID': 'C00', 'Domain': 'A Governance', 'Severity': 'P2', 'Group': 'Process', 'Finding': "A verification re-run overwrote an accepted batch's evidence", 'Expected behaviour': 'Historical evidence is preserved.', 'Actual behaviour': 'verify_browser_journey.py writes into audit/SCANER-REC-05/evidence unconditionally. Re-running it from REC-06 replaced both journey files and fourteen screenshots of an accepted batch.', 'Source evidence': "Observed in this batch; caught by reading the commit's file list.", 'Impact': "An accepted batch's record can be destroyed by a later batch doing something reasonable.", 'Root cause': 'A default output path that belongs to one batch, in a script later batches are meant to re-run.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': "A re-run that leaves the previous batch's evidence untouched", 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': "The sixteen files were restored from the accepted commit f772e77 and verified byte-identical. The script takes --evidence-dir; REC-06's re-run evidence is in audit/SCANER-REC-06/evidence/browser-rerun. The default is unchanged for REC-05."},
{'Finding ID': 'F-EVD-002', 'Capability ID': 'C00', 'Domain': 'A Governance', 'Severity': 'P1', 'Group': 'Process', 'Finding': 'The REC-05 verification fixture created the defect it should have caught', 'Expected behaviour': 'A verification fixture builds the state the architecture permits.', 'Actual behaviour': 'build_subject wrote every field at person scope, document_number, issue_date and expiry_date included. That is the state Addendum 01 describes, manufactured by the harness, which is why REC-05 reported a clean fill of passport fields for a person with no linked documents.', 'Source evidence': 'The REC-06 browser re-run failed 59/60 in both browsers on exactly those three fields, once the shared service began refusing them.', 'Impact': 'A verification run can report success for a journey that should not have been possible, and the report inherits that confidence.', 'Root cause': 'The fixture took the shortest path to a populated profile rather than the path the product requires.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'The browser journey filling document fields from a linked current document', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': 'build_subject links a current passport and writes the document-level keys against it; its docstring records why. Both browsers returned to 60/60. attach_passport and the upload helper moved to the REC-05 Scaner and the REC-06 harness inherits them, removing fifty lines of duplication.'},
{'Finding ID': 'F-PKG-016', 'Capability ID': 'C39', 'Domain': 'M Packaging', 'Severity': 'P3', 'Group': 'Housekeeping', 'Finding': 'The host uninstall left the directory it had created', 'Expected behaviour': 'An uninstall leaves nothing behind.', 'Actual behaviour': 'uninstall-host.ps1 -RemoveFiles deleted the two generated files and left the generated directory standing empty.', 'Source evidence': 'Observed while returning the machine to its prior state.', 'Impact': 'Small, but an uninstall that leaves a folder behind invites the next person to wonder what else it left.', 'Root cause': 'The script removed what it had listed, not what it had created.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'S', 'Required verification': 'An uninstall leaving no generated directory', 'Batch': 'REC-06', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'RESOLVED in REC-06', 'REC-06 evidence': "The directory is removed too, but only when empty -- one that holds somebody else's file is left alone. Verified on this machine: both HKCU keys absent and the directory gone."},
{'Finding ID': 'F-BRW-019', 'Capability ID': 'C25', 'Domain': 'N Browser', 'Severity': 'P2', 'Group': 'Interface', 'Finding': 'The extension panel does not show which document a value came from', 'Expected behaviour': 'The operator sees the provenance of every proposed value, including which document instance it came from.', 'Actual behaviour': 'The panel shows matched fields and confidence but not the document instance behind a document-level value, and offers no chooser when a person holds more than one. The server now returns per-target provenance; the panel does not display it.', 'Source evidence': "Addendum 01 task 9, and the panel's own behaviour during the REC-06 browser re-run.", 'Impact': 'The operator cannot see, in the browser, what the Windows companion now shows them: which passport a number came from. The safety property holds -- the server refuses to mix instances and refuses to choose between two current ones -- but the operator is not shown the choice.', 'Root cause': 'The browser panel predates the provenance the contract now returns.', 'Recommended correction': 'Applied.', 'Dependencies': 'None', 'Effort': 'M', 'Required verification': 'The panel showing the document instance per document-level value, with a chooser', 'Batch': 'REC-08', 'REC-02 status': 'Not known in REC-02', 'REC-02 evidence': 'Not applicable.', 'REC-03 status': 'Not known in REC-03', 'REC-03 evidence': 'Not applicable.', 'REC-04 status': 'Not known in REC-04', 'REC-04 evidence': 'Not applicable.', 'REC-05 status': 'Not known in REC-05', 'REC-05 evidence': 'Not applicable.', 'REC-06 status': 'OPEN (registered for REC-08)', 'REC-06 evidence': 'Registered for REC-08, not addressed here. REC-06 §11 keeps comprehensive interface refinement in REC-08 and the addendum says explicitly not to expand REC-06 into a browser UI redesign.'}
])


#: Findings this batch touched without closing, and why.
REMARKS = {
    "F-BRW-017": (
        "OPEN (disclosed limitation; batch REC-08)",
        "Not closed by REC-06's browser re-run. That run used the "
        "verification build, as REC-05's did, and measured the difference "
        "from the shipped package the same way; it did not put the shipped "
        "package in front of an operator. §3 requires an operator-witnessed "
        "end-to-end test of the exact shipped extension after a genuine "
        "permission grant, and that has not happened."),
    "F-BRW-018": (
        "OPEN (disclosed limitation; batch REC-08)",
        "Not investigated to a root cause, and not closed. The REC-06 "
        "re-run added four more observations of the permission step -- two "
        "Edge, two Chrome -- all pending, bringing the record to 9 of 10 "
        "pending and 1 of 10 self-resolved. §3 says repeated successful "
        "runs alone must not be treated as proof of root-cause correction, "
        "so they are not: the required verification still asks for twenty "
        "consecutive Chrome observations, and the operative control remains "
        "the server's re-decision at preview and at confirm rather than the "
        "grant."),
    "F-UX-003": (
        "PARTIALLY RESOLVED (carried forward; batch REC-08)",
        "Unchanged by REC-06 and still partially resolved, which this "
        "generator now counts as unresolved rather than as closed. Recorded "
        "here explicitly because the Architect's §2 correction names it."),
}

rows = list(csv.DictReader(io.open(SRC, encoding="utf-8")))
assert len(rows) == 111, len(rows)
fields = list(rows[0].keys()) + ["REC-06 status", "REC-06 evidence"]

carried = 0
for row in rows:
    fid = row["Finding ID"]
    previous = row["REC-05 status"]
    if fid in RESOLVED:
        row["REC-06 status"], row["REC-06 evidence"] = RESOLVED[fid]
    elif fid in REMARKS:
        row["REC-06 status"], row["REC-06 evidence"] = REMARKS[fid]
    elif previous.startswith(("RESOLVED", "PARTIALLY RESOLVED")):
        # A resolution is undone only by a demonstrated regression. None was
        # demonstrated: the backend suite grew 334 -> 368 with nothing
        # deleted or weakened, the browser matcher's 31 tests pass unchanged,
        # both browser journeys returned 60/60 after their fixture was
        # corrected, and the frontend typechecks and builds.
        row["REC-06 status"] = previous if "carried forward" in previous \
            else previous + " (carried forward)"
        row["REC-06 evidence"] = (
            "Carried forward: no regression demonstrated. Backend 334 -> "
            "368 passing, browser matcher 31 passing, Edge and Chrome 60/60 "
            "on re-run, frontend typecheck and build clean. See the earlier "
            "evidence column for what was done.")
        carried += 1
    else:
        row["REC-06 status"] = (
            f"OPEN (not in REC-06 scope; batch {row['Batch']})")
        row["REC-06 evidence"] = (
            "Not addressed in REC-06; carried forward unchanged.")

rows.extend({k: n.get(k, "") for k in fields} for n in NEW)

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)


# -- counting, corrected ----------------------------------------------------
# Three states, counted separately. "Unresolved" is partial plus open, which
# is what the Architect's §2 correction asks for and what every earlier
# generator got wrong by folding partial into resolved.

def state(row, column="REC-06 status") -> str:
    status = row[column]
    if status.startswith("PARTIALLY RESOLVED"):
        return "partial"
    if status.startswith("RESOLVED"):
        return "full"
    return "open"


def tally(rows, column="REC-06 status") -> dict:
    counts = collections.Counter(state(r, column) for r in rows)
    return {"total": len(rows), "fully resolved": counts["full"],
            "partially resolved": counts["partial"], "open": counts["open"],
            "unresolved": counts["partial"] + counts["open"]}


print("REC-06 register:", DST)
print()
print("v5 recounted with the corrected rule (the Architect's baseline):")
for key, value in tally(rows[:111], "REC-05 status").items():
    print(f"   {key:20} {value}")
print("   partially resolved:",
      [r["Finding ID"] for r in rows[:111]
       if state(r, "REC-05 status") == "partial"])
print("   P0 unresolved:",
      [r["Finding ID"] for r in rows[:111]
       if r["Severity"] == "P0" and state(r, "REC-05 status") != "full"])
print()
print("v6:")
for key, value in tally(rows).items():
    print(f"   {key:20} {value}")
print("   by severity:", dict(sorted(
    collections.Counter(r["Severity"] for r in rows).items())))
print("   new this batch:", len(NEW),
      "| closed in the same batch:",
      sum(1 for n in NEW if n["REC-06 status"] == R),
      "| left open:",
      sum(1 for n in NEW if n["REC-06 status"] != R))
print("   resolved in REC-06 itself:",
      sum(1 for r in rows if r["REC-06 status"] == R))
print("   carried forward as resolved:", carried)
print("   P0 unresolved:", [r["Finding ID"] for r in rows
                            if r["Severity"] == "P0" and state(r) != "full"])
print("   partially resolved:", [r["Finding ID"] for r in rows
                                 if state(r) == "partial"])
print("   unresolved by batch:", dict(sorted(collections.Counter(
    r["Batch"] for r in rows if state(r) != "full").items())))

reverted = [r["Finding ID"] for r in rows
            if r["REC-05 status"].startswith("RESOLVED")
            and state(r) != "full"]
assert not reverted, f"resolutions silently reverted: {reverted}"
print()
print(f"carry-forward assertion passed: no earlier resolution was reverted "
      f"({carried} carried)")

assigned = [r for r in rows[:111] if r["Batch"] == "REC-06"]
unaccounted = [r["Finding ID"] for r in assigned if state(r) != "full"]
assert not unaccounted, f"assigned to REC-06 but not closed: {unaccounted}"
print(f"all {len(assigned)} findings assigned to REC-06 are closed on "
      f"recorded evidence")

# The Architect's §2 figures, asserted rather than retyped.
baseline = tally(rows[:111], "REC-05 status")
assert baseline == {"total": 111, "fully resolved": 78,
                    "partially resolved": 1, "open": 32,
                    "unresolved": 33}, baseline
print("the Architect's corrected REC-05 baseline is reproduced exactly")
