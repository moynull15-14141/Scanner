# -*- coding: utf-8 -*-
"""Build the REC-05 gap register from the accepted REC-04 register.

Same rules as the REC-04 generator, for the same reason: there is no
fall-through that can change a status, a resolution is undone only by a
demonstrated regression, and the carry-forward is asserted at the end.

REC-05 closes the nine browser findings assigned to it and adds the defects
this batch discovered while building and verifying the extension, plus two
disclosed limitations that are NOT closed.
"""
import collections
import csv
import io

SRC = "audit/SCANER-REC-04/07-SCANER-Master-Gap-Register-v4.csv"
DST = "audit/SCANER-REC-05/07-SCANER-Master-Gap-Register-v5.csv"

R = "RESOLVED in REC-05"

EDGE = "audit/SCANER-REC-05/evidence/msedge/journey.json"
CHROME = "audit/SCANER-REC-05/evidence/chrome/journey.json"

RESOLVED = {
    "F-BRW-001": (R,
        "The host no longer guesses. modules/integration/router.py gained "
        "POST /session/browser, which mints a browser_extension token with "
        "the three autofill scopes and writes it to "
        "<data_dir>/session.json with os.open(0o600) then os.replace, "
        "followed by chmod and an icacls owner-only grant whose outcome is "
        "reported back to the caller rather than swallowed; the route "
        "deliberately does NOT return the token to its own caller, which is "
        "asserted by the journey step 'the credential was not returned to "
        "the caller'. native-host/scaner_host.py resolves that file through "
        "SCANER_SESSION_FILE, SCANER_DATA_DIR or paths.resolve_data_dir(), "
        "reads the token, and refuses any base URL that is not loopback. "
        "Runtime evidence: journey steps 'browser extension connected from "
        "SCANER' and 'native host reaches every routed action', PASS in both "
        "browsers; the whole operator journey then completed through native "
        "messaging with no other credential path."),

    "F-BRW-002": (R,
        "The payload is built from what the backend schema actually "
        "requires. background.js assembles a preview context carrying "
        "origin, href, tab_id, frame_id, form fingerprint and "
        "profile_version, and the contract service accepts it; the nonce is "
        "held in the worker's memory only and is never returned to the "
        "panel or written to extension storage. Runtime evidence: journey "
        "step 'preview presented for confirmation' (8 rows) followed by "
        "'confirmation reported filled, skipped, blocked and failed' and "
        "'the controls actually hold the verified values' -- 7 of 7 values "
        "read back from the live DOM -- PASS in both browsers. A rejected "
        "schema cannot produce a filled control, so this is settled by the "
        "fill itself rather than by inspection."),

    "F-BRW-003": (R,
        "scaner_host.py now carries an explicit ACTIONS table mapping "
        "status, discover_profiles, profile_fields, policy, preview, "
        "confirm and invalidate to their real route, method and required "
        "scope, with allow-listed body and path keys. Two of those -- "
        "profile_fields and invalidate -- are the actions the worker sent "
        "into a void before. The backend halves were added this batch: GET "
        "/profiles/{id}/fields, which returns eligibility without values, "
        "and POST /autofill/invalidate. Runtime evidence: journey step "
        "'native host reaches every routed action' exercises each entry and "
        "fails the run if any returns not_connected, PASS in both "
        "browsers."),

    "F-BRW-004": (R,
        "popup.html section 2 is a real chooser. popup.js searches "
        "authorized people, renders each as a button, and on selection "
        "loads that person's field list, including which document instance "
        "each field came from (link id, title, type, role, currency and "
        "status) so two instances of the same document are distinguishable. "
        "Nothing can be previewed before a person is chosen. Runtime "
        "evidence: journey steps 'authorized people can be searched' and "
        "'verified person selected' PASS in both browsers, and the "
        "subsequent detect reports per-field provenance."),

    "F-BRW-005": (R,
        "Fill Selected Fields is implemented and exercised, not declared. "
        "Each fillable row carries a checkbox; bulkEligible gates a row on "
        "sourceKey present, not blocked, not ambiguous, supported, "
        "confidence >= 0.8 and the source key eligible for this person, so "
        "the bulk action can never sweep in a field the single-field action "
        "would refuse. Runtime evidence: journey step 'individual fields "
        "selected' followed by a confirm that filled exactly the selected "
        "7, PASS in both browsers."),

    "F-BRW-006": (R,
        "content.js observes mutations through a single MutationObserver "
        "debounced at 400 ms that compares form fingerprints and notifies "
        "the worker only when the fingerprint actually changed; no host "
        "process is opened for a mutation at all. Runtime evidence: "
        "test-site/dynamic.html fires 200 harmless mutations and the "
        "journey step 'a mutation storm does not spawn a host call per "
        "mutation' counts the host log lines across that storm, PASS in "
        "both browsers."),

    "F-BRW-007": (R,
        "content.js sets window.__scanerContentInstalled and returns early "
        "if it is already set, and popup.js pings the page first and "
        "injects ['fields.js','content.js'] only when there is no answer. "
        "Runtime evidence: the journey re-detects after every confirm and "
        "across SPA route changes without duplicate handlers; "
        "tests/test_rec05_browser_contract.py asserts the guard is present "
        "and that the popup's detect path is ping-then-inject."),

    "F-BRW-009": (R,
        "The fingerprint is computed in fields.js over each control's "
        "label, field type, filled state and supported state, not over "
        "names alone, so a relabelled control changes it. Runtime evidence: "
        "journey step 'relabelling a field changes the form fingerprint' "
        "PASS in both browsers, and 'a form changed after preview is "
        "refused' shows the fingerprint is what the confirm path actually "
        "checks. The hash is FNV-1a and is documented in the source as not "
        "a security primitive: it detects change, it does not resist an "
        "attacker, and the server re-decides eligibility at confirm."),

    "F-PKG-004": (R,
        "packaging/launcher.py register_native_host() was a stub returning "
        "{'registered': False, 'status': 'not_operational'}. It now "
        "validates the extension id against ^[a-p]{32}$, delegates to "
        "extension/native-host/install-host.ps1 rather than reimplementing "
        "registration, passes -DataDir, and reports 'registered' and "
        "'verified' as two separate claims. install-host.ps1 writes a real "
        "manifest and a generated scaner-host.bat under "
        "%LOCALAPPDATA%\\SCANER\\native-host, reads back the manifest, the "
        "launcher and both registry keys, and runs the host's own self-test "
        "through the .bat. uninstall-host.ps1 removes only "
        "the com.scaner.host value, never the parent key, which holds four "
        "other applications' hosts. Runtime evidence: --dry-run listed "
        "exactly the four intended changes; the real run reported "
        "registered: true for Chrome and Edge under HKCU, with the owner's "
        "explicit authorization for those keys; and the full journey then "
        "ran through native messaging in both browsers."),
}

PARTIAL: dict = {}
CONFIRMED: dict = {}

NEW = [
    {"Finding ID": "F-BRW-010", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P0", "Group": "Defect",
     "Finding":
        "Host registration reported success while the host refused every "
        "request (manifest byte-order mark)",
     "Expected behaviour":
        "Section 3: a secure connection to the local SCANER application, "
        "with actionable errors. An installer that reports success has "
        "produced a working host.",
     "Actual behaviour":
        "PowerShell 5.1's Set-Content -Encoding utf8 writes a UTF-8 "
        "byte-order mark. json.loads rejects it, so the host could not read "
        "its own manifest, could not learn its allowed extension origins, "
        "and refused every message with host_manifest_unreadable -- while "
        "registration had already printed success and the registry keys "
        "were correct.",
     "Source evidence":
        "Observed during the first real registration of this batch; the "
        "extension panel reported a connection failure with correct "
        "registry keys in place.",
     "Impact":
        "The entire browser workflow was dead, and every diagnostic pointed "
        "at the wrong place: the keys, the paths and the interpreter were "
        "all right. This is the defect class the batch's own self-test was "
        "supposed to catch and did not (F-PKG-014).",
     "Root cause":
        "A default encoding on the writing side and a strict parser on the "
        "reading side, with nothing in between that read the file back as "
        "the host would.",
     "Recommended correction":
        "Write without a BOM and read tolerantly on both sides.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Register through the installer and have the host answer a real "
        "routed request",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence":
        "REC-04 recorded the registration stub (F-PKG-004) but never ran a "
        "registration, so nothing downstream of it was reachable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "install-host.ps1 writes the manifest with "
        "[System.IO.File]::WriteAllText and a UTF8Encoding constructed with "
        "$false, and scaner_host.py reads it as utf-8-sig, so neither side "
        "alone can reintroduce it. Verified by the journey running end to "
        "end through native messaging in both browsers after a fresh "
        "registration."},

    {"Finding ID": "F-BRW-011", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P1", "Group": "Gap",
     "Finding":
        "The native host had no way to find the workspace or the port",
     "Expected behaviour":
        "Section 5: bind authorization to the correct workspace. The host "
        "talks to this operator's running SCANER, not to whatever is "
        "listening.",
     "Actual behaviour":
        "The host had a hardcoded base URL and no notion of which workspace "
        "it belonged to, so it could not be installed for a non-default "
        "data directory and could not tell a different local service from "
        "SCANER.",
     "Source evidence": "extension/native-host/scaner_host.py before this batch",
     "Impact":
        "Either the host works only for one workspace, or it sends a "
        "credential to a port it has not identified.",
     "Root cause": "No session discovery existed to read.",
     "Recommended correction":
        "Resolve the session file from the environment or the resolved data "
        "directory, take the port from it, and refuse a non-loopback base.",
     "Dependencies": "F-BRW-001", "Effort": "S",
     "Required verification":
        "The host reaches a workspace pinned by -DataDir, and refuses a "
        "non-loopback base URL",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "session_file() resolves SCANER_SESSION_FILE, then "
        "SCANER_DATA_DIR/session.json, then paths.resolve_data_dir(), then "
        "~/.scaner/session.json; resolve_base() takes the port from that "
        "file and refuses anything that is not loopback. install-host.ps1 "
        "-DataDir bakes the workspace into the generated launcher. Every "
        "journey run in this batch used a disposable workspace reached this "
        "way, in both browsers."},

    {"Finding ID": "F-BRW-012", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P2", "Group": "Defect",
     "Finding":
        "Five host refusal codes carried no operator guidance",
     "Expected behaviour":
        "Section 3: connection status and actionable errors.",
     "Actual behaviour":
        "The HINTS table covered some refusals and not others. "
        "host_manifest_unreadable -- the code the BOM defect produced -- was "
        "one of the five with no hint, so the operator saw a bare code for "
        "the one failure most likely to occur on a first install.",
     "Source evidence": "scaner_host.py HINTS before this batch",
     "Impact": "An error code without a remedy is not an actionable error.",
     "Root cause": "The table was written alongside some codes and not kept "
        "in step as refusals were added.",
     "Recommended correction":
        "Give every refusal code a hint, and pin that with a test so a new "
        "code cannot ship without one.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "A test enumerates the refusal codes and asserts each has a hint",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "Hints added for caller_origin_missing, host_manifest_unreadable, "
        "bad_request and host_error, and caller_not_allowed expanded. "
        "tests/test_rec05_browser_contract.py asserts every refusal code in "
        "the module carries a hint, so the next code added without one "
        "fails the suite rather than the operator."},

    {"Finding ID": "F-BRW-013", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "The panel could target itself instead of the page",
     "Expected behaviour":
        "Section 3: active-page form-field detection. Detection runs "
        "against the page the operator is looking at.",
     "Actual behaviour":
        "activeTab() took the active tab of the current window. When the "
        "panel is itself a tab, or when the only ordinary window is behind "
        "it, the active tab was an extension page, and detection either "
        "targeted the panel or picked up a stale page from an earlier "
        "window -- one observation reported 16 selectable fields on an "
        "11-field page.",
     "Source evidence":
        "Observed during the first end-to-end journey runs of this batch.",
     "Impact":
        "Fields attributed to the wrong page, which in the worst case means "
        "a preview built against a page the operator is not on.",
     "Root cause":
        "'Active tab' was taken to mean the focused tab rather than the "
        "focused content page.",
     "Recommended correction":
        "Return the active tab of an ordinary window only, excluding "
        "extension and browser pages, and return null rather than a guess.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Detection targets the synthetic page with the panel open in its "
        "own window, and refuses when there is no ordinary page",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "activeTab() prefers chrome.windows.getLastFocused, skips "
        "extension, chrome: and edge: pages, falls back to any normal "
        "window and returns null when there is none, which detect() guards. "
        "Runtime evidence: journey step 'fields detected on the active "
        "page' reports 28 controls on the synthetic page with the panel in "
        "its own window, PASS in both browsers, and every scenario now "
        "closes stray pages first so a stale page cannot answer."},

    {"Finding ID": "F-BRW-014", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P1", "Group": "Gap",
     "Finding":
        "A low-confidence match could be accepted or ignored but not "
        "corrected",
     "Expected behaviour":
        "Section 4: allow explicit user correction; low-confidence and "
        "conflicting matches must require manual selection.",
     "Actual behaviour":
        "The SCANER-field column was plain text, with a chooser only where "
        "the matcher had declared a tie. A control labelled 'Name' that "
        "matched one key weakly therefore offered the operator no way to "
        "say which field it really was.",
     "Source evidence": "popup.js renderFields before this batch",
     "Impact":
        "The operator's only correction was to leave the field alone, which "
        "is a refusal rather than a correction -- and it pushes the work "
        "back to manual typing the product exists to remove.",
     "Root cause":
        "Correction was treated as a tie-breaker rather than as a standing "
        "right over every fillable row.",
     "Recommended correction":
        "Make the column a chooser on every fillable row, listing the keys "
        "this person holds, with ineligible keys disabled.",
     "Dependencies": "None", "Effort": "M",
     "Required verification":
        "An ambiguous control is resolved by hand and the chosen value "
        "reaches the control",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "Every fillable row carries a select.source-choice; changing it "
        "sets basis 'chosen by you' and confidence 0.97, and an ineligible "
        "key is present but disabled so the operator can see why it cannot "
        "be used. Runtime evidence: journey steps 'ambiguous labels are "
        "offered as a choice, not a guess' and 'an ambiguous field was "
        "resolved by hand', PASS in both browsers against "
        "test-site/ambiguous.html."},

    {"Finding ID": "F-BRW-015", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P1", "Group": "Gap",
     "Finding":
        "Versioned per-site mapping was not implemented",
     "Expected behaviour":
        "Section 4: versioned per-site mapping where approved, so a "
        "correction the operator makes once is not asked for again.",
     "Actual behaviour":
        "No mapping store existed; each visit to the same form began from "
        "nothing.",
     "Source evidence": "background.js before this batch",
     "Impact":
        "Repeated manual correction on every visit to a form the operator "
        "has already taught, which is the cost the capability exists to "
        "remove.",
     "Root cause": "Not built.",
     "Recommended correction":
        "Store mappings only -- control key to source key -- per origin, "
        "versioned against the policy version, with no values, no person "
        "and no credential.",
     "Dependencies": "F-BRW-014", "Effort": "M",
     "Required verification":
        "A correction is saved, applied on a later visit, cannot unblock a "
        "blocked field, and can be forgotten",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "background.js keeps a sitemap: store in chrome.storage.local, "
        "capped at 200 origins, each record holding a version, the policy "
        "version, a timestamp and control-key-to-source-key entries and "
        "nothing else. A remembered mapping is applied only to a control "
        "that is not blocked, is supported, and is not already matched at "
        ">= 0.9. Runtime evidence: the 'remembered' scenario, 18 of 18 "
        "observations PASS, including 'a remembered mapping cannot unblock "
        "a field' and 'the corrections can be forgotten again'; forgetting "
        "also invalidates any preview for that origin."},

    {"Finding ID": "F-BRW-016", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "The field table rendered before the person's field list arrived",
     "Expected behaviour":
        "Section 3: verified source provenance shown per field.",
     "Actual behaviour":
        "detect() did not wait for the in-flight profile_fields request, so "
        "on a slower machine every row read 'not held for this person' and "
        "nothing was offered for filling -- for a person who held the "
        "fields.",
     "Source evidence":
        "Observed in Chrome during this batch; Edge was fast enough to hide "
        "it.",
     "Impact":
        "The panel tells the operator the verified data is not there. A "
        "race that presents as an absence of data is worse than an error.",
     "Root cause": "An unawaited promise.",
     "Recommended correction": "Await the detail request before rendering.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "Detect immediately after selecting a person still shows the "
        "person's fields",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "popup.js holds state.detailReady and detect() awaits it. Runtime "
        "evidence: journey step 'semantic matches are correct' reports 7 of "
        "7 correct with provenance in both browsers, including the Chrome "
        "run where the race was first seen."},

    {"Finding ID": "F-PKG-014", "Capability ID": "C39", "Domain": "O Packaging",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "The installer's self-test reported success without sending a "
        "single request",
     "Expected behaviour":
        "Section 7: validate the extension package and manifest; do not "
        "claim runtime success that was not observed.",
     "Actual behaviour":
        "With no session token present, every action returned not_connected "
        "before a request was made, and the self-test counted each as ok. "
        "It printed success for a host that had never reached the backend.",
     "Source evidence":
        "Observed while registering the host for the first time.",
     "Impact":
        "A verification step that cannot fail is worse than none: it is the "
        "reason the BOM defect (F-BRW-010) survived registration.",
     "Root cause":
        "not_connected was treated as a clean result rather than as 'no "
        "request was sent'.",
     "Recommended correction":
        "Exit non-zero with NOT VERIFIED when any action never left the "
        "host, and make the installer distinguish registered from verified.",
     "Dependencies": "F-PKG-004", "Effort": "S",
     "Required verification":
        "The self-test fails against a stopped service and passes against a "
        "running one",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": R,
     "REC-05 evidence":
        "selftest() exits 2 with NOT VERIFIED when any action returned "
        "not_connected. install-host.ps1 runs it through the generated "
        ".bat rather than the interpreter, separates NOT VERIFIED from "
        "self-test: FAIL, and prints 'Host registered and verified.' only "
        "when routes were actually exercised, otherwise 'Host registered. "
        "Verification pending'. The journey's 'native host reaches every "
        "routed action' step applies the same rule and is PASS in both "
        "browsers."},

    {"Finding ID": "F-TEST-006", "Capability ID": "C25", "Domain": "L Testing",
     "Severity": "P2", "Group": "Defect",
     "Finding":
        "Three inherited tests pinned the mock implementation's shape "
        "rather than its property",
     "Expected behaviour":
        "Section 7: preserve existing approved functionality; never delete, "
        "skip or weaken a test to reach a green suite.",
     "Actual behaviour":
        "test_native_host_protocol, "
        "test_inline_panel_creates_real_buttons_with_confirm_step and "
        "test_background_never_auto_confirms asserted the literal text and "
        "structure of the previous inline panel, so a correct "
        "reimplementation failed them.",
     "Source evidence": "The first full suite run of this batch: 3 failed, "
        "328 passed.",
     "Impact":
        "A test that breaks when the implementation is replaced, rather "
        "than when the behaviour is lost, gives a batch a reason to delete "
        "it.",
     "Root cause": "Assertions written against strings instead of against "
        "the guarantee.",
     "Recommended correction":
        "Rewrite each to assert the same property against the new "
        "implementation. Do not remove them.",
     "Dependencies": "None", "Effort": "S",
     "Required verification":
        "All three pass against the new extension and still fail if the "
        "property is removed",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence":
        "The tests passed in REC-04 because the mock they described was "
        "still in place.",
     "REC-05 status": R,
     "REC-05 evidence":
        "All three rewritten, none removed: the protocol test now drives "
        "the ACTIONS table, the panel test asserts a confirm step exists "
        "between preview and fill, and the auto-confirm test asserts the "
        "worker spends a nonce only after re-checking tab, origin and live "
        "fingerprint. Full suite: 334 passed."},

    {"Finding ID": "F-PKG-015", "Capability ID": "C39", "Domain": "O Packaging",
     "Severity": "P1", "Group": "Defect",
     "Finding":
        "Installing the native host rewrote tracked files in the repository "
        "with this machine's paths",
     "Expected behaviour":
        "Section 8: exclude personal data and unsafe artifacts from what is "
        "published. Installing a local component does not modify the source "
        "tree.",
     "Actual behaviour":
        "install-host.ps1 generated the manifest and scaner-host.bat over the "
        "tracked templates beside scaner_host.py. An ordinary install "
        "therefore dirtied the working tree with absolute paths from this "
        "machine, the operator's extension id and, with -DataDir, a workspace "
        "path -- and during this batch exactly that was staged and committed "
        "by accident, pinning the repository's launcher to a deleted "
        "temporary directory.",
     "Source evidence":
        "Commit 33d2337 as first made, before this finding was corrected.",
     "Impact":
        "On a public repository this publishes one machine's layout and an "
        "extension id; on any clone the committed launcher points at a "
        "workspace that does not exist, so the host fails with no obvious "
        "cause. It also makes every install look like an uncommitted change "
        "nobody made.",
     "Root cause":
        "The generated files were put beside the host script because that is "
        "where the host looked for its manifest. The registry key can point "
        "anywhere, so the location was never a requirement.",
     "Recommended correction":
        "Generate under the user's profile, tell the host which manifest it "
        "was registered through, and leave the repository's templates as "
        "templates.",
     "Dependencies": "F-PKG-004", "Effort": "S",
     "Required verification":
        "A full registration and journey leaves the working tree unchanged",
     "Batch": "REC-05",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence":
        "REC-04 never ran a registration, so nothing was generated.",
     "REC-05 status": R,
     "REC-05 evidence":
        "install-host.ps1 writes both files under "
        "%LOCALAPPDATA%\\SCANER\\native-host and bakes "
        "SCANER_HOST_MANIFEST into the launcher, so scaner_host.py still "
        "re-reads the same manifest the browser matched -- the second origin "
        "check is preserved, not traded away. uninstall-host.ps1 -RemoveFiles "
        "deletes from there and touches nothing in the repository. The "
        "templates are restored to their placeholder form and the README says "
        "not to register them. Verified by re-running the full journey in "
        "both browsers after the change -- 60 of 60 in each -- and confirming "
        "git status shows no generated file."},

    {"Finding ID": "F-BRW-017", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P2", "Group": "Limitation",
     "Finding":
        "The shipped package's permission prompt cannot be driven by the "
        "verification harness",
     "Expected behaviour":
        "Section 6: demonstrate the actual operator journey in a real "
        "browser.",
     "Actual behaviour":
        "The shipped extension holds no site access and asks for one origin "
        "at a time through chrome.permissions.request, which opens a native "
        "bubble outside the page. The DevTools Protocol cannot click it, "
        "chrome.action.openPopup() does not count as a user invocation and "
        "confers no activeTab, and the grant record lives in an "
        "HMAC-protected Secure Preferences file that cannot be seeded.",
     "Source evidence":
        "audit/SCANER-REC-05/evidence/*/journey.json, permission scenario",
     "Impact":
        "The 60-step journey was run with a verification build whose only "
        "difference from the shipped package is that the single synthetic "
        "loopback origin sits in host_permissions instead of "
        "optional_host_permissions. The least-privilege behaviour of the "
        "shipped package is therefore verified separately, and the fill "
        "behaviour is verified on a build that differs by one manifest key. "
        "This is stated rather than glossed.",
     "Root cause":
        "A deliberate security property of the product meeting the limits "
        "of automated verification.",
     "Recommended correction":
        "Either an authorized UI automation tool that can click browser "
        "chrome, or an operator-witnessed manual run of the shipped "
        "package.",
     "Dependencies": "Owner authorization for UI automation", "Effort": "M",
     "Required verification":
        "The shipped package, unmodified, completing a fill after an "
        "operator grants access",
     "Batch": "REC-08",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": "OPEN (disclosed limitation; batch REC-08)",
     "REC-05 evidence":
        "The difference is measured, not asserted: "
        "scripts/package_extension.py differences() compares every code "
        "file byte for byte and the manifest key by key against an "
        "allow-list of host_permissions, name and description, and the "
        "journey's first two steps record the result. The shipped package's "
        "own behaviour is verified in its own browser: it starts with no "
        "access, injection into the page is refused by the browser, and the "
        "grant request stays pending for the operator."},

    {"Finding ID": "F-BRW-018", "Capability ID": "C25", "Domain": "N Browser",
     "Severity": "P1", "Group": "Limitation",
     "Finding":
        "One Chrome observation of the permission request resolved without "
        "an operator decision",
     "Expected behaviour":
        "Section 5: user-initiated access. A site-access grant comes from "
        "the operator.",
     "Actual behaviour":
        "In 1 of 6 recorded observations of the step 'the grant waits for "
        "the operator rather than self-approving', Chrome returned true "
        "from chrome.permissions.request with no operator decision and no "
        "bubble dismissed. The other five -- two full Edge runs, two full "
        "Chrome runs and a Chrome re-run of the scenario alone -- reported "
        "pending.",
     "Source evidence":
        "The combined run of both browsers, Chrome half, permission "
        "scenario; re-run twice afterwards, pending both times.",
     "Impact":
        "If the browser can resolve a grant without the operator, the "
        "least-privilege boundary is weaker than the design intends on that "
        "browser. It is bounded by what follows it: a grant confers the "
        "ability to read the page, not to fill it. Nothing is read or "
        "filled without detect, preview and explicit confirm, and the "
        "server re-decides eligibility at preview and again at confirm, so "
        "a self-resolved grant does not by itself put a value into a "
        "control.",
     "Root cause":
        "Not determined. Most likely a browser-side interaction with the "
        "automated launch -- a disposable profile, a freshly loaded "
        "unpacked extension and a CDP-attached window -- rather than "
        "extension code, since the extension only awaits the promise. Not "
        "claimed as determined.",
     "Recommended correction":
        "Reproduce deliberately against a stock profile and report "
        "upstream if it holds; meanwhile keep the server-side re-decision "
        "as the operative control rather than relying on the grant.",
     "Dependencies": "None", "Effort": "M",
     "Required verification":
        "Twenty consecutive Chrome observations with no self-resolved grant",
     "Batch": "REC-08",
     "REC-02 status": "Not known in REC-02",
     "REC-02 evidence": "Not applicable.",
     "REC-03 status": "Not known in REC-03",
     "REC-03 evidence": "Not applicable.",
     "REC-04 status": "Not known in REC-04",
     "REC-04 evidence": "Not applicable.",
     "REC-05 status": "OPEN (disclosed limitation; batch REC-08)",
     "REC-05 evidence":
        "Recorded as intermittent rather than either dismissed or presented "
        "as systematic: 5 of 6 observations pending, 1 of 6 resolved true. "
        "Six observations is too few to call it settled, which is why the "
        "required verification asks for twenty."},
]

# F-DOC-001 is not closed by this batch, and this batch made it slightly
# worse: the extension's matcher carries its own alias table while the
# shipped aliases.json remains unused. Recorded, not hidden.
REMARKS = {
    "F-DOC-001": (
        "OPEN (unchanged scope; widened by REC-05; batch REC-06)",
        "Not in REC-05 scope and not closed. REC-05 added a third alias "
        "table: extension/fields.js carries its own English and Bangla "
        "ALIASES, richer than the shipped extension/aliases.json, which "
        "remains unused by any code. The matcher needs the table "
        "synchronously inside the page and the consolidation is REC-06's "
        "work, so the duplication was left in place rather than half-"
        "resolved -- but it is now three copies, not two, and that is "
        "recorded here rather than left for REC-06 to discover."),
}

rows = list(csv.DictReader(io.open(SRC, encoding="utf-8")))
assert len(rows) == 99, len(rows)
fields = list(rows[0].keys()) + ["REC-05 status", "REC-05 evidence"]

carried = 0
for row in rows:
    fid = row["Finding ID"]
    previous = row["REC-04 status"]
    if fid in RESOLVED:
        row["REC-05 status"], row["REC-05 evidence"] = RESOLVED[fid]
    elif fid in PARTIAL:
        row["REC-05 status"], row["REC-05 evidence"] = PARTIAL[fid]
    elif fid in CONFIRMED:
        assert previous.startswith("RESOLVED"), fid
        row["REC-05 status"], row["REC-05 evidence"] = CONFIRMED[fid]
    elif fid in REMARKS:
        assert not previous.startswith(("RESOLVED", "PARTIALLY")), fid
        row["REC-05 status"], row["REC-05 evidence"] = REMARKS[fid]
    elif previous.startswith(("RESOLVED", "PARTIALLY RESOLVED")):
        # Unchanged from the REC-04 generator, and for the same reason: a
        # resolution is undone only by a demonstrated regression. None was
        # demonstrated here. The full backend suite passes (334), the
        # frontend typechecks and builds, and the REC-04 runtime checks were
        # not disturbed by this batch, which touched the integration router,
        # the launcher's registration function and the extension.
        row["REC-05 status"] = previous if "carried forward" in previous \
            else previous + " (carried forward)"
        row["REC-05 evidence"] = (
            "Carried forward: no regression demonstrated. The full backend "
            "suite grew from 289 to 334 passing with no test deleted, "
            "skipped or weakened, and the frontend typecheck and production "
            "build are clean. See the earlier evidence column for what was "
            "done.")
        carried += 1
    else:
        row["REC-05 status"] = (
            f"OPEN (not in REC-05 scope; batch {row['Batch']})")
        row["REC-05 evidence"] = (
            "Not addressed in REC-05; carried forward unchanged.")

rows.extend({k: n.get(k, "") for k in fields} for n in NEW)

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)


def resolved(row) -> bool:
    return row["REC-05 status"].startswith(("RESOLVED", "PARTIALLY RESOLVED"))


print("findings:", len(rows))
print("by severity:", dict(sorted(
    collections.Counter(r["Severity"] for r in rows).items())))
print("new this batch:", len(NEW))
print("  of which closed in the same batch:",
      sum(1 for n in NEW if n["REC-05 status"] == R))
print("  of which disclosed limitations left open:",
      sum(1 for n in NEW if n["REC-05 status"] != R))
print("resolved in REC-05 itself:",
      sum(1 for r in rows if r["REC-05 status"] == R))
print("carried forward as resolved:", carried)
print("cumulatively resolved:", sum(1 for r in rows if resolved(r)))
print("open:", sum(1 for r in rows if not resolved(r)))
print("P0 open:", sum(1 for r in rows
                      if r["Severity"] == "P0" and not resolved(r)))
print("P0 total:", sum(1 for r in rows if r["Severity"] == "P0"))
print("P0 open IDs:", [r["Finding ID"] for r in rows
                       if r["Severity"] == "P0" and not resolved(r)])
print("open by batch:", dict(sorted(collections.Counter(
    r["Batch"] for r in rows if not resolved(r)).items())))

reverted = [r["Finding ID"] for r in rows
            if r["REC-04 status"].startswith("RESOLVED") and not resolved(r)]
assert not reverted, f"resolutions silently reverted: {reverted}"
print()
print(f"carry-forward assertion passed: no earlier resolution was reverted "
      f"({carried} carried)")

# Every finding the brief assigned to REC-05 is accounted for explicitly.
assigned = [r for r in rows[:99] if r["Batch"] == "REC-05"]
unaccounted = [r["Finding ID"] for r in assigned if not resolved(r)]
assert not unaccounted, f"assigned to REC-05 but not closed: {unaccounted}"
print(f"all {len(assigned)} findings assigned to REC-05 are closed on "
      f"recorded evidence")
