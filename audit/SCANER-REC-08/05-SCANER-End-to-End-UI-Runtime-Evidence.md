# SCANER — End-to-End UI Runtime Evidence

**Deliverable 05 · SCANER-REC-08 · branch `recovery/REC-08`**

Section 19 is explicit: *"A successful typecheck does not establish frontend
functionality. A screenshot does not establish that a button works."* This
document records what was actually executed against the running
application, what each run asserted, and what it did not.

Every figure here comes from a JSON journal written by the run itself. The
journals are under `audit/SCANER-REC-08/evidence/` and are machine-readable;
the scripts that produced them are under `audit/SCANER-REC-08/scripts/` and
are re-runnable.

---

## 1. Summary of runs

| Run | Script | Result | Journal |
|---|---|---|---|
| UI journey (the whole interface) | `verify_ui_journey.py` | **83 / 83** | `evidence/ui-journey.json` |
| Quick Insert panel, native Win32 | `verify_quick_insert_panel.py` | **15 / 15** | `evidence/quick-insert/` |
| Quick Insert, non-Win32 (Chromium) | `verify_quick_insert_nonwin32.py` | **10 / 10** | `evidence/quick-insert-nonwin32/` |
| Shipped extension, Edge 159 | `run_browser_verification.py` | **60 / 60** | `evidence/browser/msedge/` |
| Shipped extension, Chrome 159 | `run_browser_verification.py` | **60 / 60** | `evidence/browser/chrome/` |
| Inline Smart Autofill, Edge | `verify_inline_autofill.py` | **15 / 15** | `evidence/inline/msedge/` |
| Inline Smart Autofill, Chrome | `verify_inline_autofill.py` | **15 / 15** | `evidence/inline/chrome/` |
| Panel provenance + chooser, Edge | `verify_panel_provenance.py` | **19 / 19** | `evidence/provenance/msedge/` |
| Panel provenance + chooser, Chrome | `verify_panel_provenance.py` | **19 / 19** | `evidence/provenance/chrome/` |
| Mobile capture page JavaScript | `verify_mobile_page.py` | **13 / 13** | `evidence/mobile-page/` |
| Permission-grant investigation | `investigate_permission_grant.py` | inconclusive by design — see §6 | `evidence/permission/` |
| Concurrency measurement | `measure_concurrency.py` | 0 failures after the fix | `evidence/concurrency.json` |
| REC-06 regression (desktop) | `verify_desktop_journey.py` | **48 / 48** | `evidence/rec06-regression/` |
| REC-06 regression (companion security) | `verify_companion_security.py` | **11 / 11** | `evidence/rec06-regression/` |
| REC-07 regression (scanner) | `verify_scanner_journey.py` | **26 / 26** | `evidence/rec07-regression/` |
| REC-07 regression (mobile) | `verify_mobile_journey.py` | **49 / 49** | `evidence/rec07-regression/` |

The REC-06 and REC-07 journals are filed **here**, not in their own
batches' directories; their accepted evidence was restored from `a83bbd8`
after this batch's first re-run overwrote it. That is finding F-EVD-004,
and it is left unresolved because the four scripts still lack the
`--evidence-dir` option the REC-05 scripts have.

---

## 2. How the UI journey works

`verify_ui_journey.py` builds the production frontend, starts SCANER in a
disposable workspace on a port the OS hands out, launches a browser under
the debugging protocol with a disposable profile, and then **clicks**.

Three rules the harness follows, each of which was learned from a defect:

1. **Every step asserts what the click changed** — a request that was made,
   a row that appeared, a message that named the range it refused, a
   rectangle that was painted. The screenshot sits beside the assertion,
   never instead of it.
2. **Controls are addressed by `data-view` / `data-act`, not by label**, so
   the same journey runs in English and in Bangla.
3. **Nothing settles on "the table has rows"** — that is satisfied by the
   previous round's content. State is cleared before each round and read
   back from the thing that renders it.

The run also collects page exceptions and failed network requests per
workspace, because a React component that throws unmounts the tree and a
blank page looks exactly like a slow one. An early run reported fourteen
workspaces "unreachable" when one component had thrown.

---

## 3. What the journey covers

### 3.1 Every workspace opens, nothing is nameless

Sixteen workspaces, each opened, enumerated and photographed at 1366×768:
dashboard, scan, ocr, pdf, documents, profiles, cases, forms, templates,
batch, devices, sharing, jobs, audit, settings, security. **Zero** controls
without an accessible name, **zero** page exceptions, **zero** failed
requests.

### 3.2 Resolutions, scaling, themes and languages

| Capture | File |
|---|---|
| 1366×768 | `evidence/after/shell-1366x768.png` |
| 1920×1080 | `evidence/after/shell-1920x1080.png` |
| 390×844 (responsive) | `evidence/after/shell-390x844.png` |
| 125% scaling, **emulated** | `evidence/after/shell-scale-125.png` |
| 150% scaling, **emulated** | `evidence/after/shell-scale-150.png` |
| Light / English | `evidence/after/shell-light-en.png` |
| Dark / English | `evidence/after/shell-dark-en.png` |
| Light / Bangla | `evidence/after/shell-light-bn.png` |
| Dark / Bangla | `evidence/after/shell-dark-bn.png` |

No capture overflows horizontally. The theme and language captures sample
the **rendered text**, so "Bangla" means Bengali characters were counted on
screen, not that a switch was flipped.

The scaling captures are honest about what they are: this machine reports
96 DPI with no per-monitor override, so 100% is the only scaling it offers,
and changing a Windows display setting is not authorised. 125% and 150% are
browser-emulated device scale factors. They are evidence about layout, not
evidence about the owner's desktop at 150%.

### 3.3 The complete synthetic workflow

Section 19 lists thirteen steps. Each is named below with the journey step
that performs it.

| § 19 step | Journey evidence |
|---|---|
| Import or paste a document | "Smart Scan opens with a source to import from"; "a chosen image waits for confirmation before it is saved" |
| Prepare and correct pages | PDF workspace: page selection, reorder, rotate; "a page chosen from the strip is carried into the operation" |
| Save the document | "the vault lists the synthetic documents" |
| Perform OCR | "OCR ran and returned words to the evidence pane" |
| Inspect the evidence | "a word clicked in the evidence pane is boxed on the image" — the **painted rectangle** is measured |
| Correct extracted information | "a corrected extraction value is accepted and saved" |
| Verify selected fields | "a field a person verified says so, and only then" |
| Create a profile | "the profile workspace opens with a way to create one" |
| Link a document instance | "two instances of one document type are told apart"; "a document-scoped value names the instance it came from" |
| Generate or fill a PDF | "a template preview is rendered from verified profile values"; "the generated document is written only on the confirmed call" |
| Run browser autofill | §5 below — driven in both browsers, outside this journey |
| Run Windows Quick Insert | §4 below — driven through the panel's own widgets |
| Inspect activity and audit records | "the audit workspace shows the events this run generated" — those rows are the journey's own actions |

Plus, in this batch and not in the list: the second factor enrolled,
challenged and reset through the interface; a running job cancelled from
the Jobs workspace and watched until the server settled it.

### 3.4 Negative tests

Section 19 asks for genuine negative UI tests. These are assertions that
something **did not** happen.

| What is refused | Evidence |
|---|---|
| Out-of-range input | "an out-of-range setting is refused with the range shown" — `Session timeout (minutes): 5–10080` |
| The server refuses it too | "the server refuses it too, not only the interface" — HTTP 422 against the same value |
| Authorization | "settings controls exist and reflect the caller's rights"; the non-administrator refusal is asserted server-side in `test_rec08_settings.py` |
| Blocked fields | "an unverified placeholder blocks generation and is named" — `Missing required fields: place_of_issue`, Generate disabled |
| A wrong second factor | "a wrong code is refused and nothing opens" — `That code is not valid` |
| A password alone | "the correct password alone reaches the second step and no workspace" |
| Disconnected service | "a disconnected backend is reported, not hidden" — the workspace must not show a stale or empty list as though it were current |
| A candidate that cannot be located | "a candidate can be located on the document, or honestly reported as not found" |
| Stale previews | `verify_panel_provenance.py`: a preview is retired on navigation, DOM change and source-version change |

---

## 4. Windows Quick Insert

`verify_quick_insert_panel.py` drives the **real Tk panel** through its own
widgets — `Entry.insert`, `Button.invoke()`, `event_generate` — against
`audit/SCANER-REC-06/scripts/synthetic_app.py`, which uses native Win32
controls. Inserted text is read back out of the destination with
`WM_GETTEXT`.

**The first run scored 11/15, and that is the most important number in this
deliverable.** REC-06's accepted evidence had driven the panel's underlying
Python methods, and four defects were hiding behind that seam:

* **F-QI-001** Confirm always reported `focus_changed`: clicking a panel
  button makes the panel the foreground window, and the safety check
  correctly saw the destination was no longer focused. Nothing restored it.
* **F-QI-002** The field list showed one row: the person chooser called
  `detect_focused()` instead of `detect_form()`.
* **F-QI-003** A successful insertion into a Chromium control was reported
  as failed: the read-back was immediate, and the provider returned `''` at
  0 ms and the correct value at 50 ms.
* **F-QI-004** Detection enumerated the panel itself for a control whose
  provider reports window handle 0.

After the fixes: **15/15**, three consecutive clean runs, and **10/10** on
Chromium through `verify_quick_insert_nonwin32.py`, which reads the value
back both through UI Automation's ValuePattern **and** through the page's
own DOM, so a provider that lies would be caught.

The UI Automation engine itself was not modified, which is what section 15
requires.

**Not claimed**: universal compatibility with every Windows application;
second-machine compatibility (only one machine was available); and no
software was installed or privilege elevated for any of this.

---

## 5. Browser integration

The **exact shipped package** was driven — `package_extension.py validate`
reports PACKAGE VALID with permissions `activeTab, scripting,
nativeMessaging, sidePanel, storage, tabs` and `host_permissions` empty —
with no manifest modification and no hidden permission grant for the test.

| Run | Edge 159 | Chrome 159 |
|---|---|---|
| REC-05 full journey, shipped package | 60 / 60 | 60 / 60 |
| Inline Smart Autofill | 15 / 15 | 15 / 15 |
| Provenance and instance chooser | 19 / 19 | 19 / 19 |

The provenance run drives the case the backend tests cannot reach: a person
holding a current passport **and** a current driving licence, each carrying
a document number the registry permits from either. No rule can choose
between them, so nothing document-scoped is proposed and the refusal names
both documents and where to choose. With the passport chosen, the preview's
From column reads `Passport 2025 · passport_like · current` and that is the
value that lands in the form; with the licence chosen, the licence's number
does.

That run found **F-BRW-020**: the service worker's preview projection did
not forward `provenance_detail`, so the From column read "source not
reported" on every row — the server described the source and the worker
dropped the description. No backend test and no screenshot would have
caught it, because the column was present and honestly admitted it had
nothing.

### Registry

The Phase J authorization permitted two HKCU native-messaging keys. The
pre-existing state was read first (`evidence/browser/registry-before.json`:
Chrome held four unrelated hosts, Edge held none, and `com.scaner.host` was
absent from both), the keys were created, used, and removed, and their
removal was confirmed both by the script (`registry_restored: true`,
`scaner_host_absent: true`) and by an independent PowerShell read
afterwards. No other key, policy or permission was touched.

---

## 6. The permission investigation, and why it is not closed

`investigate_permission_grant.py` was written to find the cause of
F-BRW-018, the unexplained self-resolving Chrome permission grant.

| Configuration | Rounds | Granted without an operator | Pending |
|---|---|---|---|
| Chrome, allowlisted | 20 | 12 | 7 (1 error) |
| Edge, allowlisted | 20 | 6 | 13 |
| Chrome, no allowlist flag | 10 | 2 | 8 |

Three things follow, and all three are worse news than the finding was.

1. **It is not Chrome-specific.** Edge does it too.
2. **The visibility hypothesis is refuted.** 4 of Edge's 6 self-resolved
   grants had no visible prompt at all, and every pending one was hidden.
3. **The allowlist flag is not the cause.** It still happens without it.

The root cause is **not established**, and nothing here guesses at one.
Section 14 says that in that case the finding and the fail-closed
safeguards are retained; both are. One further consequence is recorded
plainly: earlier batches' passing assertions that "the grant waits for the
operator" are **not trustworthy evidence** under remote debugging, and
C25 is therefore not raised.

---

## 7. The mobile capture page

`verify_mobile_page.py` executes **the shipped capture page's own
JavaScript** in Edge at 390×844, against the product's own HTTPS listener:
13/13.

Reaching the product's real TLS listener needed a decision. The certificate
is self-signed, so the options were to disable certificate checking, to
change the certificate store, or to pin. It **pins**: the script reads the
served certificate's SubjectPublicKeyInfo, hashes it, and passes exactly
that hash to `--ignore-certificate-errors-spki-list`. The browser still
validates; it validates against one known key. No verification was
bypassed and no store was modified.

**This is frontend evidence and not physical phone verification.** No phone
paired, no camera scanned a code, and the seven REC-07 partial findings
that ask for those things remain unresolved.

---

## 8. Concurrency

The dashboard's parallel reads failed. Measured outside the browser against
the same server:

| Concurrent requests | Failures before | Failures after |
|---|---|---|
| 6 | 1 of 36 | 0 |
| 8 | 31 of 48 | 0 |
| 12 | 72 of 72 | 0 |
| 16 | 96 of 96 | 0 |

The server logged HTTP 200 for every one of them, so the responses were
produced and the connections died anyway. Root cause: the encrypted engine
was built with a `sqlite://` URL and a `creator`, which makes SQLAlchemy
choose `SingletonThreadPool` with five connections. `QueuePool` with a
stated size, overflow, pre-ping and recycle, plus `PRAGMA busy_timeout` on
both connection paths, fixed it. Four tests cover it, with a negative
control in which three of the four fail against the old engine.

The Cases HTTP 500 in the owner's screenshot is **consistent with** this
and is **not proven to be it**: it was never reproduced across eleven-plus
attempts. The journey now loads the Cases workspace ten times in a row as a
standing check.

---

## 9. What this evidence is not

* **Not operator-witnessed.** Every browser run was driven by the debugging
  protocol. F-BRW-017 asks for a person, and deliverable 09 is that
  checklist.
* **Not physical hardware.** No page came off a scanner; no phone paired.
* **Not a second machine.** One machine was available, so second-machine
  compatibility stays pending.
* **Not real Windows display scaling.** 125% and 150% are emulated and
  labelled as such everywhere they appear.
* **Not real data.** Every run used synthetic documents generated by the
  harness, in a disposable workspace that is deleted afterwards.
