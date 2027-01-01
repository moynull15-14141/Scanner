# -*- coding: utf-8 -*-
"""Build the REC-08 gap register from the accepted REC-07 register.

The counting rule is unchanged and is the one REC-06 corrected: fully
resolved, partially resolved and open are three states, and "unresolved"
means partially resolved plus open. Nothing here folds a partial into a
closure.

Two classes of entry need saying out loud before the counts appear.

**Two of the ten assigned findings are partially resolved, deliberately.**
F-BRW-017 asks for operator-witnessed runtime verification of the exact
shipped package. The shipped package was driven end to end in both
supported browsers, 60/60 each, and that is not a person watching it.
F-BRW-018 asks for root-cause analysis of an intermittent permission
self-resolution; the investigation refuted the hypothesis it started with
and found the event in BOTH browsers rather than only Chrome, which makes
the finding larger than it was and its cause still unknown. Section 14 says
that if the root cause remains unknown the finding and the fail-closed
safeguards are retained. They are.

**Two of the ten had a premise that was wrong, and the real defects behind
them are registered rather than hidden.** F-INT-001 said desktop clipboard
import was missing; it existed, and was attached to the window for the life
of the application, re-attached on every render, and uploaded before the
operator saw anything. F-UX-005 said the PDF worker bundle was not split;
it already was, and every workspace sat in the initial chunk instead.
Correcting a finding's premise is not the same as closing it unmet, so each
is resolved against what the defect actually was, and said so in its row.
"""
import collections
import csv
import io
import json

SRC = "audit/SCANER-REC-07/07-SCANER-Master-Gap-Register-v7.csv"
DST = "audit/SCANER-REC-08/07-SCANER-Master-Gap-Register-v8.csv"
JOURNEY = "audit/SCANER-REC-08/evidence/ui-journey.json"
INLINE = "audit/SCANER-REC-08/evidence/inline"
PANEL = "audit/SCANER-REC-08/evidence/quick-insert/quick-insert-panel.json"

R = "RESOLVED in REC-08"
P = "PARTIALLY RESOLVED in REC-08"

RESOLVED = {
    "F-BRW-008": (R,
        "The finding described a confirm button accumulating in an inline "
        "panel that REC-05 had already removed -- commit a787fce deleted "
        "the surface 6159296 added -- so the defect could not occur in the "
        "shipped extension, and saying so is part of the answer. Section 14 "
        "requires the inline surface, so it was built fresh with the defect "
        "designed out: the in-page element is a value-free trigger, exactly "
        "one node per frame is created and re-used, no confirmation control "
        "and no proposed value ever enters the page, and a suggestion is "
        "retired on navigation, DOM change and source-version change. "
        "verify_inline_autofill.py: Edge 15/15 (three consecutive clean "
        "runs), Chrome 15/15."),

    "F-UX-001": (R,
        "The settings page printed four stored values and carried no "
        "control of any kind; the endpoint took body: dict with no schema, "
        "so retention_days: 'soon' was accepted and then ignored; and two "
        "of the four settings were read by nothing at all. Settings now "
        "validate on both sides, persist, declare per value WHERE the "
        "server enforces them (read from the endpoint, not written into the "
        "page), and refuse out-of-range values with the range named. "
        "ocr_language and language are now actually read. 13 tests in "
        "test_rec08_settings.py; journey steps 'a setting changed in the "
        "interface is saved by the server', 'an out-of-range setting is "
        "refused with the range shown', 'the server refuses it too, not "
        "only the interface' and 'settings controls exist and reflect the "
        "caller's rights'."),

    "F-UX-002": (R,
        "Strings are centralised in i18n.ts and Bangla parity is enforced "
        "by the type system -- Strings is Record<keyof typeof en, string>, "
        "so a missing key is a build error rather than an English label at "
        "runtime. check_localization.py reports en 543 / bn 543, zero "
        "untranslated candidates from ninety at the start of the batch, and "
        "four reviewed exemptions that must not be translated (an audit "
        "action key, a pre-filled value the operator types over, the name "
        "of an algorithm, and a language's own name in the language "
        "chooser). The journey samples the rendered text in all four "
        "combinations, so 'Bangla' means Bangla characters were counted on "
        "screen rather than a switch having been flipped."),

    "F-UX-004": (R,
        "The templates screen posted one fixed body typed into the source "
        "and could not read it back; the batch screen was the same shape. "
        "Templates are now created, searched, versioned, previewed and "
        "generated through the interface, and the batch workspace runs the "
        "existing shared jobs with per-item progress, retry and "
        "cancellation -- no second job engine. Journey: 'a template created "
        "through the editor is listed back', 'a template preview is "
        "rendered from verified profile values', 'the generated document is "
        "written only on the confirmed call', 'an unverified placeholder "
        "blocks generation and is named'."),

    "F-UX-005": (R,
        "The premise was wrong and is recorded as wrong: PdfTools already "
        "imported pdfjs-dist dynamically at the accepted baseline. The real "
        "defect was that every workspace sat in one initial chunk whether "
        "or not anyone opened it. Measured before and after on the "
        "production build: initial 240.10 kB (73.53 gzip) at a83bbd8; after "
        "splitting, the heavy workspaces load on demand (ScanStudio 20.21, "
        "OcrStudio 15.77, PdfTools 8.54, SecurityWorkspace 3.42 kB) with "
        "the pdf chunk at 321.13 kB and the worker at 1,339.63 kB both "
        "fetched only when a PDF is opened. PDF operations were verified "
        "working after the split -- and that verification found F-PDF-001, "
        "which is why it was worth doing."),

    "F-BRW-019": (R,
        "The preview screen showed no provenance at all and described an "
        "ambiguity only by raw link_id. The integration contract gained "
        "describe_instances(), propose and confirm now carry "
        "provenance_detail and instances, and the panel shows a From column "
        "naming the document, its type and its state, with a chooser for "
        "eligible instances. The descriptors are deliberately outside the "
        "binding hash, proved by a retitle test with an instance-change "
        "control. 8 tests in test_rec08_autofill_provenance.py with a "
        "negative control in which all 8 fail against the old contract; "
        "verify_panel_provenance.py Edge 19/19 and Chrome 19/19, driving a "
        "person holding a current passport AND a current driving licence, "
        "where no rule can choose between them and the refusal must name "
        "both."),

    "F-SCAN-010": (R,
        "A cancelled job reported a terminal status before its result "
        "existed. A 'cancelling' state now stands between the request and "
        "the terminal state, the handler settles the job with whatever it "
        "actually committed, and recover_stale settles a cancelling job "
        "whose worker died rather than re-queueing work the operator asked "
        "to stop. Successfully acquired pages are never lost and no final "
        "result is reported before it exists. 5 tests in "
        "test_rec08_cancellation.py with a negative control: restoring the "
        "old endpoint makes the test fail, restoring the fix makes it pass, "
        "over eight clean runs. Journey: 'a running job is cancelled from "
        "the Jobs workspace and settles as cancelled'."),

    "F-INT-001": (R,
        "Registered as 'desktop clipboard image import missing'. It was not "
        "missing; three real defects were behind the mis-stated one. The "
        "listener was attached to window for the life of the application, "
        "so a paste meant for a text box in another workspace uploaded a "
        "document; the effect had no dependency array, so it was re-attached "
        "on every render; and it uploaded the instant it saw an image, "
        "before the operator could see what would be saved. The clipboard "
        "is now read only inside a deliberate user gesture -- an explicit "
        "button or Ctrl+V inside Smart Scan -- with no background "
        "monitoring, a plain-text paste left alone, the candidate staged "
        "locally with its name, size and source shown, and nothing sent "
        "until the operator imports it. Original bytes preserved, "
        "acquisition provenance recorded. 9 tests in "
        "test_rec08_intake_provenance.py; journey: 'a chosen image waits "
        "for confirmation before it is saved'."),
}

PARTIAL = {
    "F-BRW-017": (P,
        "What was asked for: operator-witnessed runtime verification of the "
        "exact shipped package. What was done: package_extension.py reports "
        "PACKAGE VALID with permissions activeTab, scripting, "
        "nativeMessaging, sidePanel, storage, tabs and host_permissions "
        "empty; run_browser_verification.py drove that exact package, "
        "unmodified, in msedge 159 60/60 and chrome 159 60/60 from "
        "disposable profiles, with the two authorised HKCU native-messaging "
        "keys created, used and removed, and their removal confirmed by an "
        "independent PowerShell read. What is still missing is a person: "
        "every one of those runs was driven by the debugging protocol, and "
        "section 14 asks for at least one genuine operator-witnessed "
        "journey per supported browser. That is deliverable 09's checklist "
        "and is the only outstanding step. Counted unresolved."),

    "F-BRW-018": (P,
        "Investigated and NOT closed; the finding is larger than it was. "
        "investigate_permission_grant.py ran 20 rounds in Chrome (12 "
        "granted without an operator, 7 pending, 1 error) and 20 in Edge (6 "
        "granted, 13 pending), so the event is not Chrome-specific as the "
        "finding assumed. The hypothesis that a visible prompt explains it "
        "is refuted: 4 of Edge's 6 self-resolved grants had no visible "
        "prompt, and all pending ones were hidden. Ten rounds without "
        "--allowlisted-extension-id still self-granted twice, so the "
        "allowlist flag is not the cause either. Root cause unestablished. "
        "Consequence recorded honestly: earlier batches' passing 'the grant "
        "waits for the operator' assertions are not trustworthy evidence "
        "under remote debugging. Fail-closed safeguards retained, C25 not "
        "raised. Counted unresolved."),

    "F-EVD-004": (P,
        "The accepted evidence of REC-06 and REC-07 was restored from "
        "a83bbd8 and this batch's re-runs were filed separately under "
        "audit/SCANER-REC-08/evidence/rec06-regression/ and "
        "rec07-regression/ with READMEs saying what they are. The script "
        "defect itself is NOT fixed: verify_desktop_journey.py, "
        "verify_companion_security.py, verify_scanner_journey.py and "
        "verify_mobile_journey.py still write to their own batch's evidence "
        "directory with no --evidence-dir, so the next person to re-run one "
        "will overwrite accepted evidence again. Counted unresolved."),
}

#: Findings REC-08 discovered. Fifteen were fixed in the same batch; each
#: says what the defect was, not merely that it was found.
NEW_FINDINGS = [
    ("F-MFA-001", "C35", "P1", "Identity and access",
     "Multi-factor authentication had no interface at all",
     "An operator can enrol a second factor and, once enrolled, complete it "
     "when signing in.",
     "grep -rn mfa over the whole frontend matched nothing. The server has "
     "had complete TOTP since REC-03; nothing in the product could reach "
     "it. Worse, an account that did have it enrolled could not sign in: "
     "the shell rendered, /system/info was refused 401 auth.mfa_required, "
     "the interface read that as a dead session and returned to the login "
     "form -- for ever.",
     "REC-08 Phase M audit of the MFA capability and release gate; "
     "reproduced by enrolling through the API and then signing in.",
     "The only multi-factor capability in the product was unusable, and "
     "turning it on locked the account out of the application.",
     "/auth/me did not report that the session still owed a second factor, "
     "so the interface had no way to know to ask for one; and the shell's "
     "first call after sign-in was one the gate refuses.",
     "Report the outstanding factor on /auth/me; add a challenge screen "
     "between the password and the workspace, with its own field; add a "
     "per-account Sign-in security workspace for enrolment, status, "
     "recovery-code count and the administrator reset.",
     "S", "Runtime: enrol, be challenged, be refused a wrong code and "
     "admitted on a correct one, through the interface.",
     R,
     "Resolved. /auth/me carries mfa_required; SecurityWorkspace.tsx "
     "enrols and confirms; App.tsx challenges. 5 tests in "
     "test_rec08_mfa_surface.py. Journey: 'enrolment starts and the setup "
     "key is shown once', 'a generated code activates the factor and "
     "recovery codes are issued once', 'the correct password alone reaches "
     "the second step and no workspace', 'a wrong code is refused and "
     "nothing opens', 'the authenticator code completes the sign-in' -- the "
     "codes computed in the harness from RFC 6238, never asked of SCANER."),

    ("F-MFA-002", "C35", "P2", "Identity and access",
     "The MFA status endpoint returned HTTP 500 during a pending enrolment",
     "GET /auth/mfa/status answers at every point in the enrolment.",
     "user_mfa.recovery_hashes_json defaults to the string '[]', so a "
     "record that exists but has never been confirmed holds a JSON list "
     "where status() called .get on a mapping. AttributeError, returned as "
     "500.",
     "Found the first time the new enrolment panel asked for the status "
     "immediately after starting an enrolment.",
     "The enrolment panel could not show its own state at the one moment it "
     "needs to.",
     "REC-03's tests never asked for the status while an enrolment was "
     "pending, which is the only window in which the default value is "
     "still there.",
     "Parse the stored recovery material through one helper that returns a "
     "mapping whatever is on disk.",
     "S", "A status call between enroll and confirm answers 200.",
     R,
     "Resolved in mfa._recovery_state(). The failure was observed first: "
     "test_status_endpoint_carries_what_the_panel_displays failed with "
     "AttributeError before the fix and passes after it."),

    ("F-PDF-001", "C13", "P1", "PDF workspace",
     "The PDF viewer had never rendered in a production build",
     "A PDF opened in the workspace renders its pages.",
     "Chromium refused to execute pdf.worker.min.mjs and pdf.js reported "
     "'Setting up fake worker failed'. The backend served .mjs as "
     "text/plain, because that is what mimetypes.guess_type returns from "
     "this machine's registry, and a module with a non-JavaScript MIME type "
     "is refused.",
     "Found by opening a PDF in the production build during Phase H; the "
     "development server had masked it because Vite serves the module "
     "itself.",
     "The central capability of the PDF workspace did not work in anything "
     "the owner would actually run.",
     "mimetypes on Windows reads the registry, where .mjs is commonly "
     "absent or mapped to text/plain; the static mount trusted it.",
     "Register the type explicitly before mounting the static assets.",
     "S", "A production build, served by the product, renders a PDF.",
     R,
     "Resolved in main.py with mimetypes.add_type('text/javascript', "
     "'.mjs'). 2 tests in test_rec08_static_assets.py, asked of a fresh "
     "subprocess because mimetypes.init() erases the registration. Negative "
     "control: removing the line makes the test fail. Journey: 'every page "
     "is rendered and navigable, not just the first'."),

    ("F-OCR-001", "C07", "P2", "OCR",
     "The OCR evidence highlight drew an invisible box",
     "Clicking a word in the evidence pane boxes it on the page image.",
     ".word-box had been rewritten as a text style during this batch's own "
     "Phase B design work, so the highlight element was an empty div with "
     "no position, border or background: present in the DOM, invisible on "
     "screen.",
     "Found by the Phase F journey step that measures the painted "
     "rectangle rather than the element's existence.",
     "The evidence pane's central affordance did nothing visible.",
     "A regression introduced by this batch in commit b685939, and "
     "registered as such rather than quietly fixed.",
     "Restore position: absolute with a visible border and background; "
     "assert the painted rectangle, not the node.",
     "S", "A journey step that measures the drawn box.",
     R,
     "Resolved in styles.css. Journey: 'a word clicked in the evidence pane "
     "is boxed on the image', which reads the element's measured "
     "rectangle."),

    ("F-PERF-001", "C37", "P1", "Platform",
     "Concurrent requests to the encrypted workspace failed at the socket",
     "A handful of simultaneous reads all complete.",
     "The dashboard's six concurrent reads lost three of six on most loads "
     "with 'Failed to fetch' -- a socket reset rather than an HTTP error, "
     "so the workspace could not say what had gone wrong. Measured outside "
     "the browser: 6 concurrent lost 1 of 36, 8 lost 31 of 48, 12 lost "
     "72 of 72, 16 lost 96 of 96. The server logged 200 for every one.",
     "Found by the Phase O dashboard journey; reproduced by "
     "measure_concurrency.py against the same server.",
     "Any workspace that reads several endpoints at once was unreliable, "
     "and the failure was invisible to error handling.",
     "The encrypted engine was built with a sqlite:// URL and a creator "
     "function, which makes SQLAlchemy choose SingletonThreadPool with five "
     "connections; requests beyond that died at the socket.",
     "Use QueuePool with a stated size and overflow, pre-ping, recycle, and "
     "PRAGMA busy_timeout on both connection paths.",
     "S", "A repeat of the concurrency measurement at 6, 8, 12 and 16.",
     R,
     "Root-caused and resolved in db/session.py. measure_concurrency.py "
     "after the change: 0 failures at 6, 8, 12 and 16. 4 tests in "
     "test_rec08_encrypted_concurrency.py; negative control: 3 of the 4 "
     "fail against the old engine. The Cases HTTP 500 the owner "
     "photographed is CONSISTENT WITH this and is not proven to be it -- it "
     "was never reproduced in 11 attempts, and the journey now loads that "
     "workspace ten times in a row as a standing check."),

    ("F-QI-001", "C41", "P1", "Windows companion",
     "Quick Insert's Confirm stole the destination focus and always refused",
     "Confirm types into the window the operator captured.",
     "Every Confirm reported focus_changed and inserted nothing: clicking a "
     "button in the panel makes the panel the foreground window, and the "
     "safety check correctly saw that the destination was no longer "
     "focused.",
     "Found the first time the panel was driven through its own widgets "
     "instead of its underlying methods.",
     "The panel's primary action could not work through the interface at "
     "all. REC-06's evidence had not shown this because the harness called "
     "the methods directly.",
     "The focus guard is right; nothing restored the captured destination "
     "before confirming.",
     "Restore the captured foreground window, announce it on screen, then "
     "confirm; raise the panel afterwards without re-taking focus.",
     "S", "The panel's own buttons, clicked, with the text read back out "
     "of the destination control.",
     R,
     "Resolved in companion/quick_insert.py. "
     "verify_quick_insert_panel.py 15/15 over three consecutive clean runs "
     "against native Win32 controls; the inserted text is read back with "
     "WM_GETTEXT."),

    ("F-QI-002", "C41", "P2", "Windows companion",
     "Choosing a person listed one field instead of the window's fields",
     "Choosing a person lists every matched field in the destination.",
     "The field table showed a single row: choose_person called "
     "detect_focused() rather than detect_form().",
     "Found by the same first widget-driven run.",
     "The operator could not see or select the fields the panel had "
     "matched.",
     "REC-06's harness had hidden it by calling detect_form() itself "
     "before photographing the panel.",
     "Call detect_form() from the person chooser.",
     "S", "The field table's row count, read from the widget.",
     R, "Resolved in companion/quick_insert.py; covered by "
        "verify_quick_insert_panel.py 15/15."),

    ("F-QI-003", "C41", "P2", "Windows companion",
     "A successful insertion was reported as failed on non-Win32 controls",
     "An insertion that lands is reported as landing.",
     "Insertion into a Chromium input reported not_accepted although the "
     "value was there: the read-back was immediate, and the provider "
     "returned '' at 0 ms and the correct value at 50 ms.",
     "Found by verify_quick_insert_nonwin32.py, which reads the value back "
     "through UIA and through the page's own DOM.",
     "Correct insertions into a whole class of applications were reported "
     "as failures.",
     "A single immediate read-back against providers that update "
     "asynchronously.",
     "Re-read with a bounded deadline before declaring not_accepted.",
     "S", "Insertion into a non-Win32 framework, read back both ways.",
     R, "Resolved in companion/insertion.py. "
        "verify_quick_insert_nonwin32.py 10/10, repeated."),

    ("F-QI-004", "C41", "P2", "Windows companion",
     "Form detection enumerated the panel instead of the destination",
     "Detection enumerates the captured destination window.",
     "For a control whose provider reports window handle 0, "
     "uia.top_level_window fell back to the live foreground window -- which "
     "is the panel.",
     "Found by the same widget-driven run.",
     "The panel could offer to fill its own controls.",
     "The captured binding already held the destination handle and was not "
     "consulted.",
     "Prefer the captured foreground window when the target reports "
     "handle 0.",
     "S", "Detection against a control with a zero window handle.",
     R, "Resolved in companion/workflow.py; covered by "
        "verify_quick_insert_panel.py 15/15 and the Chromium run 10/10."),

    ("F-UX-006", "C40", "P2", "Interface",
     "Text and controls fell below WCAG AA contrast",
     "Body text and controls meet 4.5:1.",
     ".tagline measured 3.52:1 in light and 4.02:1 in dark; the primary "
     "button 3.01:1 in dark. .tagline carries real information in this "
     "interface rather than decoration.",
     "Measured by the Phase O journey, which samples computed colours and "
     "computes the ratio.",
     "Section 6 requires adequate contrast; the interface did not meet it.",
     "The faint text colour and the dark accent were chosen by eye.",
     "Re-pick --text-faint in both themes from the measurement; give the "
     "bright accent dark text rather than darkening the accent, so the "
     "accent keeps one meaning across links, focus rings and buttons.",
     "S", "A measured worst-case sample in all four combinations.",
     R,
     "Resolved in styles.css. Worst sample now 5.02:1 light and 5.69:1 "
     "dark; button.primary 6.34:1 dark."),

    ("F-UX-007", "C40", "P3", "Interface",
     "A layout rule that could not apply made a stat card unreadable",
     "A statistic reads as a value and a label.",
     ".stat had flex-direction and align-items but no display: flex, so "
     "neither applied and a card rendered '---DocumentsCould not be read' "
     "as one line.",
     "Found in a Phase O screenshot and then asserted.",
     "Dashboard cards were unreadable.",
     "A rule that cannot apply is worse than no rule: it looks like the "
     "layout was decided.",
     "Add display: flex.",
     "S", "The rendered card.",
     R, "Resolved in styles.css; journey: 'every dashboard count was read "
        "from the server'."),

    ("F-BRW-020", "C25", "P2", "Browser integration",
     "The extension service worker dropped the provenance it was sent",
     "The panel shows the source the server described for each value.",
     "The preview projection in background.js did not forward "
     "provenance_detail, so the panel's From column read 'source not "
     "reported' on every row: the server described the source and the "
     "worker discarded the description.",
     "Found by verify_panel_provenance.py driving the real extension; no "
     "backend test and no screenshot would have caught it, because the "
     "column was there and honestly admitted it had nothing.",
     "The provenance display F-BRW-019 asks for was empty in the product "
     "while correct on the server.",
     "A projection written before the field existed.",
     "Forward provenance_detail and instances through the worker.",
     "S", "The rendered From column in both browsers.",
     R, "Resolved in extension/background.js. verify_panel_provenance.py "
        "Edge 19/19, Chrome 19/19."),

    ("F-INT-002", "C01", "P2", "Intake",
     "Intake provenance was whatever the client said it was",
     "A document's acquisition provenance records how it actually arrived.",
     "The upload endpoint took metadata_json and wrote it into the row "
     "unchanged, so the desktop importer sent no provenance at all and any "
     "caller could author any provenance it liked, including "
     "source: scanner on something never scanned.",
     "Found while implementing F-INT-001's provenance requirement.",
     "A provenance record a client can author is not a provenance record. "
     "The eligibility engine does not read these keys, so this was never an "
     "autofill bypass.",
     "The endpoint trusted a free-form query parameter.",
     "Normalise intake metadata: the source must be one of the paths that "
     "actually reach this endpoint, and a caller claiming scanner or "
     "mobile_capture is refused.",
     "S", "Tests that a forged source is refused and a real one is kept.",
     R, "Resolved in documents/provenance.py and the documents router. "
        "9 tests in test_rec08_intake_provenance.py."),

    ("F-SCAN-011", "C05", "P2", "Scanner",
     "A BMP-only scanner failed after the paper had already moved",
     "An incompatible transfer format is refused before acquisition, or "
     "converted safely.",
     "A device offering only BMP was accepted, the page was scanned, and "
     "storage then refused it because BMP is not in the vault's accepted "
     "signatures -- after the paper had moved.",
     "The documented BMP-only limitation, investigated under section 16.",
     "A scan could be lost at the last step for a reason known before the "
     "first.",
     "The format choice and the storage contract knew nothing about each "
     "other.",
     "Refuse before the transfer loop, with a message that says no page has "
     "been lost; prefer PNG when the device offers it. The vault's accepted "
     "formats are deliberately NOT broadened.",
     "S", "A synthetic device offering only BMP, refused before Transfer.",
     R, "Resolved in scanner/adapters.py via "
        "require_storable_transfer_format(). 4 tests in "
        "test_rec08_scanner_format.py."),

    ("F-EVD-003", "C40", "P2", "Verification harness",
     "The UI journey could adopt a SCANER it did not start",
     "A verification run measures the server it started.",
     "The journey picked a random port in 8000-8899 without checking it was "
     "free. uvicorn's bind failure raced the health check, so a run could "
     "attach to another SCANER on that port -- including the owner's -- and "
     "report its state as evidence.",
     "Found when a run's OCR steps failed against documents the journey had "
     "never uploaded.",
     "Evidence could describe the wrong application, and a test workspace "
     "could write into one that was not disposable.",
     "A port chosen rather than requested, and no in-use check.",
     "Ask the OS for a free port; refuse to start if the port is already "
     "answering.",
     "S", "A second run while the first is up must refuse, not attach.",
     R, "Resolved: free_port() in the journey and an explicit refusal in "
        "the shared harness's Scaner.start()."),

    ("F-EVD-004", "C40", "P2", "Verification harness",
     "Re-running an earlier batch's journey overwrites its accepted evidence",
     "A regression re-run does not modify accepted evidence.",
     "verify_desktop_journey.py, verify_companion_security.py, "
     "verify_scanner_journey.py and verify_mobile_journey.py write to their "
     "own batch's evidence directory unconditionally; running them under "
     "REC-08 overwrote REC-06's and REC-07's accepted files.",
     "Observed in this batch; the files were restored from a83bbd8.",
     "Accepted evidence can be silently replaced by a later run, which is "
     "exactly what F-EVD-001 was about.",
     "Those four scripts never received the --evidence-dir option that "
     "F-EVD-001's fix added elsewhere.",
     "Give them --evidence-dir, as the REC-05 scripts have.",
     "S", "A re-run that leaves the accepted directory byte-identical.",
     P, "See the partial-resolution note."),
]

COLUMNS = ("Finding ID", "Capability ID", "Severity", "Group", "Finding",
           "Expected behaviour", "Actual behaviour", "Source evidence",
           "Impact", "Root cause", "Recommended correction", "Effort",
           "Required verification", "REC-08 status", "REC-08 evidence")

DOMAIN = {
    "F-MFA-001": "E Identity", "F-MFA-002": "E Identity",
    "F-PDF-001": "C PDF", "F-OCR-001": "B OCR",
    "F-PERF-001": "H Platform", "F-QI-001": "K Companion",
    "F-QI-002": "K Companion", "F-QI-003": "K Companion",
    "F-QI-004": "K Companion", "F-UX-006": "G Interface",
    "F-UX-007": "G Interface", "F-BRW-020": "J Browser",
    "F-INT-002": "A Intake", "F-SCAN-011": "P Scanner",
    "F-EVD-003": "Q Harness", "F-EVD-004": "Q Harness",
}


def build_new(record: tuple) -> dict:
    row = dict(zip(COLUMNS, record))
    row["Domain"] = DOMAIN[row["Finding ID"]]
    row["Dependencies"] = "None"
    row["Batch"] = "REC-08"
    for batch in ("REC-02", "REC-03", "REC-04", "REC-05", "REC-06",
                  "REC-07"):
        row[f"{batch} status"] = f"Not known in {batch}"
        row[f"{batch} evidence"] = "Not applicable."
    return row


rows = list(csv.DictReader(io.open(SRC, encoding="utf-8")))
assert len(rows) == 133, len(rows)
fields = list(rows[0].keys()) + ["REC-08 status", "REC-08 evidence"]

CARRIED = (
    "Carried forward: no regression demonstrated. Backend 463 -> 517 "
    "passing with nothing deleted or weakened, companion 94 passing, "
    "browser matcher 31 passing, REC-06's desktop journeys re-run 48/48 and "
    "11/11, REC-07's re-run 26/26 and 49/49, frontend typecheck and "
    "production build clean. See the earlier evidence column for what was "
    "done.")

KEPT_UNRESOLVED = (
    "Unchanged by REC-08, deliberately. Section 16 says to keep all seven "
    "REC-07 partial findings unresolved unless their actual required "
    "evidence is supplied, and it was not: no page has come off a physical "
    "scanner, no phone has paired, and no second machine was available. "
    "REC-07's journeys were re-run here without regression (scanner 26/26, "
    "mobile 49/49) and that is not the evidence these findings ask for.")

carried = 0
for row in rows:
    fid = row["Finding ID"]
    previous = row["REC-07 status"]
    if fid in RESOLVED:
        row["REC-08 status"], row["REC-08 evidence"] = RESOLVED[fid]
    elif fid in PARTIAL:
        row["REC-08 status"], row["REC-08 evidence"] = PARTIAL[fid]
    elif previous.startswith("PARTIALLY RESOLVED"):
        row["REC-08 status"] = previous if "carried forward" in previous \
            else previous + " (carried forward, still unresolved)"
        row["REC-08 evidence"] = KEPT_UNRESOLVED
    elif previous.startswith("RESOLVED"):
        row["REC-08 status"] = previous if "carried forward" in previous \
            else previous + " (carried forward)"
        row["REC-08 evidence"] = CARRIED
        carried += 1
    else:
        row["REC-08 status"] = (
            f"OPEN (not in REC-08 scope; batch {row['Batch']})")
        row["REC-08 evidence"] = (
            "Not addressed in REC-08; carried forward unchanged.")

new_rows = [build_new(record) for record in NEW_FINDINGS]
rows.extend({k: n.get(k, "") for k in fields} for n in new_rows)

with io.open(DST, "w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)


def state(row, column="REC-08 status") -> str:
    status = row[column]
    if status.startswith("PARTIALLY RESOLVED"):
        return "partial"
    if status.startswith("RESOLVED"):
        return "full"
    return "open"


def tally(subset, column="REC-08 status") -> dict:
    counts = collections.Counter(state(r, column) for r in subset)
    return {"total": len(subset), "fully resolved": counts["full"],
            "partially resolved": counts["partial"], "open": counts["open"],
            "unresolved": counts["partial"] + counts["open"]}


print("REC-08 register:", DST)
print()
print("v7 as accepted (the baseline this batch builds on):")
for key, value in tally(rows[:133], "REC-07 status").items():
    print(f"   {key:20} {value}")
print()
print("v8:")
for key, value in tally(rows).items():
    print(f"   {key:20} {value}")
print("   by severity:", dict(sorted(
    collections.Counter(r["Severity"] for r in rows).items())))
print("   new this batch:", len(new_rows),
      "| closed in the same batch:",
      sum(1 for n in new_rows if n["REC-08 status"] == R),
      "| left unresolved:",
      sum(1 for n in new_rows if not n["REC-08 status"].startswith(
          "RESOLVED")))
print("   resolved in REC-08 itself:",
      sum(1 for r in rows if r["REC-08 status"] == R))
print("   partially resolved in REC-08 itself:",
      sum(1 for r in rows if r["REC-08 status"] == P))
print("   carried forward as resolved:", carried)
print("   P0 unresolved:", [r["Finding ID"] for r in rows
                            if r["Severity"] == "P0" and state(r) != "full"])
print("   partially resolved:", [r["Finding ID"] for r in rows
                                 if state(r) == "partial"])
print("   still open:", [r["Finding ID"] for r in rows
                         if state(r) == "open"])
print("   unresolved by batch:", dict(sorted(collections.Counter(
    r["Batch"] for r in rows if state(r) != "full").items())))

reverted = [r["Finding ID"] for r in rows
            if r["REC-07 status"].startswith("RESOLVED")
            and state(r) != "full"]
assert not reverted, f"resolutions silently reverted: {reverted}"
print()
print(f"carry-forward assertion passed: no earlier resolution was reverted "
      f"({carried} carried)")

# Section 16: the seven REC-07 partials must still be unresolved.
SEVEN = ["F-MOB-004", "F-MOB-006", "F-MOB-007", "F-SCAN-001", "F-SCAN-002",
         "F-SCAN-004", "F-UX-003"]
by_id = {r["Finding ID"]: r for r in rows}
wrongly_closed = [f for f in SEVEN if state(by_id[f]) == "full"]
assert not wrongly_closed, ("section 16 forbids closing these without their "
                            f"required evidence: {wrongly_closed}")
print(f"the seven REC-07 partial findings are all still unresolved: {SEVEN}")

# Section 4: every assigned finding accounted for explicitly.
ASSIGNED = ["F-BRW-008", "F-UX-001", "F-UX-002", "F-UX-004", "F-UX-005",
            "F-BRW-017", "F-BRW-018", "F-BRW-019", "F-SCAN-010",
            "F-INT-001"]
unaccounted = [f for f in ASSIGNED
               if by_id[f]["REC-08 status"] not in (R, P)]
assert not unaccounted, f"assigned to REC-08 and not accounted: {unaccounted}"
print(f"all {len(ASSIGNED)} findings assigned by section 4 are accounted "
      f"for: {sum(1 for f in ASSIGNED if by_id[f]['REC-08 status'] == R)} "
      f"resolved, "
      f"{sum(1 for f in ASSIGNED if by_id[f]['REC-08 status'] == P)} "
      f"partially resolved and counted as unresolved")

# Claims checked against the evidence files rather than asserted in prose.
steps = json.load(io.open(JOURNEY, encoding="utf-8"))["steps"]
failed = [s["step"] for s in steps if not s["passed"]]
assert not failed, failed
print(f"   {JOURNEY}: {len(steps)} observations, 0 failed")
panel = json.load(io.open(PANEL, encoding="utf-8"))["steps"]
assert not [s for s in panel if not s["passed"]], PANEL
print(f"   {PANEL}: {len(panel)} observations, 0 failed")

# The accepted REC-07 baseline, asserted rather than retyped.
baseline = tally(rows[:133], "REC-07 status")
assert baseline == {"total": 133, "fully resolved": 110,
                    "partially resolved": 7, "open": 16,
                    "unresolved": 23}, baseline
print("the accepted REC-07 baseline is reproduced exactly")
