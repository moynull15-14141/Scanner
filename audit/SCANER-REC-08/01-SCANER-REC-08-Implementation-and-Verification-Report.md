# SCANER-REC-08 — Implementation and Verification Report

**Mission:** Professional UI/UX, Workspace Completion & End-to-End Usability
**Branch:** `recovery/REC-08` · **Baseline:** `a83bbd8` (REC-07, accepted with limitations)
**Deliverable 01.** This is also the section 24 acceptance submission.

---

## 1. Executive summary

REC-08 was asked to turn a verified backend into an application an ordinary
office employee can use, and to prove it by driving the interface rather
than describing it.

**What was delivered.** A design system and a grouped application shell
with light, dark and system themes; a dashboard whose every figure is read
from an endpoint; a three-pane scan studio with deliberate clipboard
acquisition; a split-screen OCR and identity review; a PDF workspace that
renders; an instance-aware vault and profile workspace; real template and
batch workspaces; a browser panel that says where every value came from; a
redesigned Windows Quick Insert panel; settings that are enforced; complete
English and Bangla; and a second factor that, for the first time, can be
reached.

**What it cost to prove it.** The verification found **sixteen new
defects**, and the ones that matter were found only because the interface
was driven rather than inspected: a PDF viewer that had never rendered in a
production build, a second factor that locked the account out of the
application, four Quick Insert defects hidden behind a test seam, a service
worker that silently dropped the provenance it was sent, and a connection
pool of five. Fifteen are fixed.

**Headline figures.**

| | REC-07 accepted | REC-08 |
|---|---|---|
| Overall implementation | 152.0 / 180 = 84.4% | **152.0 / 180 = 84.4%** |
| Core MVP implementation | 140 / 145 = 96.6% | **140 / 145 = 96.6%** |
| Runtime-verified coverage | 110 / 180 = 61.1% | **131 / 180 = 72.8%** |
| Core runtime-verified | 110 / 145 = 75.9% | **125 / 145 = 86.2%** |
| Runtime or test | 163 / 180 = 90.6% | **163 / 180 = 90.6%** |
| Findings / resolved / partial / open | 133 / 110 / 7 / 16 | **149 / 133 / 10 / 6** |
| Unresolved (partial + open) | 23 | **16** |
| P0 unresolved | 0 | **0** |
| Backend tests | 463 | **517** |

**The implementation score did not move.** That is not modesty and it is
not under-reporting: the scale has one step between Partial and Complete
and none inside Complete, so eleven defects fixed inside capabilities
already scored 1.00 cannot appear in it. They appear in the gap register,
which is why section 21 asks for the two to be reported separately. What
moved is the thing this batch existed to move — the proportion of SCANER
that has been **watched working**, from 61.1% to 72.8% overall and from
75.9% to 86.2% of the core.

**Recommendation: accept REC-08 with limitations.** NO-GO for production;
GO for a supervised internal pilot against the ten written limitations in
deliverable 08. Four gates need the Product Owner personally, and
deliverable 09 is the checklist.

---

## 2. The accepted baseline, reproduced

Before anything was changed, both REC-07 generators were re-run:

```
gen_matrix_v7.py   152.0/180 = 84.4%   core 140/145 = 96.6%
                   runtime 110/180     runtime-or-test 163/180
gen_register_v7.py 133 findings: 110 resolved, 7 partial, 16 open,
                   23 unresolved, P0 unresolved []
backend suite      463 passed
```

Exactly as section 2 states them. `gen_matrix_v8.py` and
`gen_register_v8.py` both **assert** these figures and refuse to produce
v8 if they do not reproduce, so the baseline cannot drift silently.

---

## 3. Before and after

### 3.1 Measured

| | `a83bbd8` | REC-08 |
|---|---|---|
| Frontend components | 14 files, 3,190 lines | 17 files |
| Stylesheet | 113 lines | 870 lines, fully tokenised |
| Themes | one dark | light / dark / system, persisted |
| Translation keys | en 217 / bn 216 | **en 543 / bn 543**, parity type-enforced |
| Hardcoded strings | 113 | **0** (+ 4 reviewed exemptions) |
| Navigation | one flat list | six groups, role-aware |
| Workspaces in the initial chunk | all | four lazy-loaded |
| Initial JS | 240.10 kB (73.53 gzip) | 254.42 kB (79.65 gzip) |
| Controls rendered at zero font | 15 | 0 |
| Unreachable routed views | 1 | 0 |

The initial chunk is larger in absolute terms and the report says so: this
batch added a design system, a dashboard, two new workspaces and 326
translation strings. What changed is what is no longer in it —
`ScanStudio` 20.21 kB, `OcrStudio` 15.77 kB, `PdfTools` 8.54 kB,
`SecurityWorkspace` 3.42 kB, and the pdf.js chunk (321.13 kB) and worker
(1,339.63 kB) fetched only when a PDF is opened.

### 3.2 Screenshots

`evidence/before/` (20 images, the accepted baseline) and
`evidence/after/` (41 images). Every one depicts the actual running
application; none is a mock-up. Notable pairs: `dashboard-1366x768.png`,
`settings-1366x768.png`, `templates-1366x768.png`, `jobs-1366x768.png`.

---

## 4. Implemented workspace inventory

Sixteen workspaces, each opened, enumerated and photographed by the journey
with **zero** nameless controls, **zero** page exceptions and **zero**
failed requests: dashboard, scan, ocr, pdf, documents, profiles, cases,
forms, templates, batch, devices, sharing, jobs, audit, settings, security.

Deliverable 03 Part Two gives each one's capability, its runtime evidence
and what it still lacks.

---

## 5. The ten assigned findings

| Finding | Outcome | One line |
|---|---|---|
| **F-BRW-008** Confirm accumulates in the inline panel | **RESOLVED** | The panel had been removed by REC-05; rebuilt with the defect designed out — value-free trigger, one node per frame, no confirm control in the page. 15/15 both browsers |
| **F-UX-001** Settings display-only | **RESOLVED** | Validation both sides, persistence, per-value "enforced server-side: where" read from the endpoint; 13 tests, 4 journey steps |
| **F-UX-002** Localization incomplete | **RESOLVED** | en 543 / bn 543, parity enforced by the type system; 0 untranslated candidates from 90; rendered text sampled in four combinations |
| **F-UX-004** Templates and batch hardcoded | **RESOLVED** | Templates created, versioned, previewed and generated through the interface; batch on the existing shared jobs |
| **F-UX-005** PDF worker bundle not split | **RESOLVED** | Premise corrected — the worker was already dynamic; the workspaces were not. Measured before and after; verifying it found F-PDF-001 |
| **F-BRW-017** Shipped extension lacks operator-witnessed verification | **PARTIAL** | Exact shipped package driven 60/60 in both browsers — by the debugging protocol. No person has watched it. Deliverable 09 item 1 |
| **F-BRW-018** Unexplained permission self-resolution | **PARTIAL** | Investigated and **larger** than it was: both browsers, visibility hypothesis refuted, allowlist flag excluded, root cause unknown. Finding and fail-closed safeguards retained; C25 not raised |
| **F-BRW-019** Panel lacks document provenance | **RESOLVED** | `describe_instances()`, a From column naming document, type and state, a chooser by name; descriptors outside the binding hash, proved by a retitle test. 8 tests with a negative control; 19/19 both browsers |
| **F-SCAN-010** Cancelled job reports terminal status before its result | **RESOLVED** | A `cancelling` state settles before terminal; a dead worker's cancelling job settles rather than re-queueing. 5 tests with a negative control; cancelled through the UI in the journey |
| **F-INT-001** Desktop clipboard image import missing | **RESOLVED** | Premise corrected — it existed, attached to `window` for the life of the app, re-attached every render, uploading before the operator saw anything. Now a deliberate gesture, staged with a preview, provenance recorded. 9 tests |

**Eight resolved, two partially resolved and counted as unresolved.** Both
partials are partial by their own stated requirement, not by effort.

---

## 6. Newly discovered defects

Sixteen registered; fifteen fixed in this batch.

| ID | Sev | What | State |
|---|---|---|---|
| F-MFA-001 | P1 | MFA had no interface; enrolling locked you out of the application for ever | Resolved |
| F-MFA-002 | P2 | The MFA status endpoint returned HTTP 500 during a pending enrolment | Resolved |
| F-PDF-001 | P1 | The PDF viewer had **never** rendered in a production build — `.mjs` served as `text/plain` | Resolved |
| F-OCR-001 | P2 | The OCR evidence highlight drew an invisible box — a regression from this batch's own Phase B | Resolved |
| F-PERF-001 | P1 | Concurrent requests died at the socket; root cause a `SingletonThreadPool` of five | Resolved |
| F-QI-001 | P1 | Quick Insert's Confirm stole the destination focus and always refused | Resolved |
| F-QI-002 | P2 | Choosing a person listed one field instead of the window's fields | Resolved |
| F-QI-003 | P2 | A successful insertion was reported as failed on non-Win32 controls | Resolved |
| F-QI-004 | P2 | Form detection enumerated the panel instead of the destination | Resolved |
| F-UX-006 | P2 | Text and a primary button below WCAG AA contrast | Resolved |
| F-UX-007 | P3 | A layout rule that could not apply made a dashboard card unreadable | Resolved |
| F-BRW-020 | P2 | The extension's service worker dropped the provenance it was sent | Resolved |
| F-INT-002 | P2 | Intake provenance was whatever the client said it was | Resolved |
| F-SCAN-011 | P2 | A BMP-only scanner failed **after** the paper had moved | Resolved |
| F-EVD-003 | P2 | The UI journey could adopt a SCANER it had not started | Resolved |
| F-EVD-004 | P2 | Re-running an earlier batch's journey overwrites its accepted evidence | **Unresolved** |

Four deserve a sentence more.

**F-PDF-001** is the clearest argument for section 19's rule. The PDF
workspace passed typecheck, passed its tests, and had never once rendered a
page in anything the owner would run: `mimetypes.guess_type('.mjs')`
returns `text/plain` from this machine's registry, and Chromium refuses to
execute a module with a non-JavaScript MIME type. The development server
had always masked it. Negative control: removing the one-line fix makes the
test fail again.

**F-MFA-001** is the same argument from the other side. MFA was complete,
correct and tested on the server since REC-03 — and `grep -rn mfa` over the
whole frontend matched nothing. Turning it on did not secure the account;
it locked the account out of the product.

**F-QI-001 to F-QI-004** exist because REC-06's accepted evidence called
the panel's Python methods. Driving the panel's own buttons scored **11/15
on the first run**. The seam was the reason the evidence had looked green.

**F-EVD-004** is left unresolved on purpose. The accepted evidence of
REC-06 and REC-07 was restored from `a83bbd8` and this batch's re-runs were
filed separately — but the four scripts still lack `--evidence-dir`, so the
next person to re-run one will overwrite accepted evidence again. Closing
the incident is not closing the defect.

---

## 7. Browser and Windows integration

Deliverable 04 in full. In summary:

| Run | Edge 159.0.4402.78 | Chrome 159.0.8154.113 |
|---|---|---|
| REC-05 journey, exact shipped package | 60 / 60 | 60 / 60 |
| Inline Smart Autofill | 15 / 15 | 15 / 15 |
| Provenance and instance chooser | 19 / 19 | 19 / 19 |

| Quick Insert | Result |
|---|---|
| Native Win32, panel's own widgets | **15 / 15** (first run 11/15 — four defects) |
| Chromium, value read back through UIA **and** the DOM | **10 / 10** |
| Companion suite | 94 passed |
| REC-06 journeys re-run | 48/48 and 11/11 |

The Phase J registry authorization was used exactly as written: the
pre-existing state was read and recorded, only the two named HKCU keys were
created, they were removed in a `finally`, and their removal was confirmed
by the script **and** by an independent PowerShell read.

---

## 8. Genuine UI runtime results

Deliverable 05 in full. The UI journey is **83 / 83**.

* 16 workspaces, 0 nameless controls, 0 exceptions, 0 failed requests.
* 1366×768, 1920×1080, 390×844; 125% and 150% scaling **emulated and
  labelled as emulated** (this machine reports 96 DPI and changing a
  Windows display setting is not authorised).
* Light/English, Dark/English, Light/Bangla, Dark/Bangla with the rendered
  text sampled.
* All thirteen section 19 workflow steps performed, plus the second factor
  and a job cancelled from the interface.
* Nine negative tests, each asserting that something did **not** happen.

`verify_mobile_page.py` executes the shipped capture page's own JavaScript
in a desktop browser at 390×844 against the product's real HTTPS listener,
13/13 — reaching it by **pinning** the served certificate's public key,
not by disabling certificate checking or touching a store. It is frontend
evidence and not phone verification, and says so.

---

## 9. Regression results

| Suite | Result |
|---|---|
| Backend | **517 passed** (463 at baseline) |
| Companion | **94 passed** |
| Browser matcher | **31 / 31** |
| Frontend typecheck | clean |
| Production build | clean |
| Field registry parity | covered by the autofill and provenance suites |
| Document provenance | 9 tests (`test_rec08_intake_provenance.py`) |
| Security and credential | `test_rec03_security.py` and the MFA surface suite, 5 tests |
| Backup and recovery | unchanged; `user_mfa` deliberately excluded from the clearing list |
| Scanner and mobile | REC-07 journeys re-run 26/26 and 49/49; 4 new format tests |
| UI runtime journeys | **83 / 83** |

**Nothing was deleted, skipped or weakened.** The suite grew by 54 tests.
Five regression tests in this batch carry an explicit negative control — the
fix is removed, the test is observed failing, the fix is restored — because
REC-04's F-EVD-002 was a fixture that created the defect it was supposed to
catch.

---

## 10. Remaining physical device and manual testing requirements

| Requirement | Finding | Who |
|---|---|---|
| One operator-witnessed journey in Edge | F-BRW-017 | Owner, deliverable 09 A1 |
| One operator-witnessed journey in Chrome | F-BRW-017 | Owner, deliverable 09 A2 |
| Whether an **undebugged** browser prompts for the native-host permission | F-BRW-018 | Owner, deliverable 09 A3 |
| Root cause of the self-resolving grant | F-BRW-018 | Unassigned; finding stays open |
| Physical scanner, make and model recorded | F-SCAN-001/002/004 | Owner + hardware |
| A second scanner | F-SCAN-002 | Owner + hardware |
| A real phone on an isolated network | F-MOB-004/006/007 | Owner + device |
| Quick Insert on a second machine | — | Owner |
| Native-speaker Bangla review | — | Owner, deliverable 09 A5 |
| Screen reader and keyboard-only pass | — | Owner, deliverable 09 A6 |
| **MFA policy decision** | C35 gate | **Owner, deliverable 09 A4** |

---

## 11. Updated release blockers

Deliverable 08 lists fifteen gates, of which **eleven are not met**. None
of the eleven is a defect in the code this batch wrote. The four that the
Product Owner can close personally are A1–A4 of deliverable 09; the MFA
policy decision (G4) is the only one that is purely a decision.

---

## 12. Commit history

Focused commits on `recovery/REC-08` from `a83bbd8`. The twenty-two that
existed when this report was written, in order (this report and the final
push add one more):

```
e0a9c1a  Phase A: the interface, measured rather than described
b685939  Phases B, C, D, I, M: a shell, a dashboard and settings that work
ee0991f  Phase L: a cancelled job that has its result (F-SCAN-010)
72c788f  Phase E: clipboard acquisition with provenance and a preview
df95aeb  Phases G and N: a real case workspace, and no untranslated labels
bf06f93  Phase O: UI journeys that assert, and three defects they found
dfd061b  Phase J: the panel says where each value came from (F-BRW-019)
d22caeb  Phase J: inline Smart Autofill, and a browser that would not serve it
d90083c  Phase J: the chooser and the provenance, driven in both browsers
a2e994a  F-PERF-001 has a cause, and it was the connection pool
d67a009  Phase K: the panel's own buttons, and four defects behind them
751565a  Phase K: restore REC-06's accepted evidence, file the re-run here
f017624  Phase F: evidence beside the review, and a highlight that was invisible
2c9f237  Phase H: a PDF workspace that renders, and a viewer that never had
52edefc  Phase G: a vault you can search, and two passports you can tell apart
c245c54  Phase L: the capture page's own JavaScript, and a scanner that refuses early
9453060  Phase M: the second factor, and a screen to reach it with
150bdf6  Phase M: jobs you can act on, and the authority behind the buttons
416b4a1  Phase I/O: the template that generates, and the one that refuses
0b91e05  the measurement, with every claim asserted against its evidence
f684d5c  deliverables 02, 04 and 05, and display scaling in the journey
8b12012  deliverables 03, 08, 09 and 10
```

No force-push. No earlier branch altered. No unrelated environment change.
No system-wide installation. No elevation. No production deployment.

---

## 13. What this batch explicitly does not claim

* Not operator-witnessed. Every browser run was machine-driven.
* Not physical hardware. No scanner, no phone.
* Not a second machine.
* Not real Windows display scaling.
* Not universal Windows application compatibility — two frameworks, one
  machine.
* Not a closed MFA gate. The capability is complete and optional, and
  nothing can require it.
* Not a native-speaker Bangla review, a screen-reader pass, or an automated
  accessibility audit.
* No real customer records, identity documents or visa portals were used
  anywhere in this batch. Every run used synthetic data in a disposable
  workspace.

---

## 14. Recommendation to the Main Architect

**Accept REC-08 with limitations**, on these grounds:

1. All ten assigned findings are accounted for explicitly — eight resolved,
   two partially resolved by their own stated requirement and counted as
   unresolved, asserted by the register generator rather than claimed here.
2. The seven REC-07 partial findings remain unresolved, asserted by the
   same generator, because none received the evidence it actually asks for.
3. Sixteen new defects were found and registered, fifteen fixed; the one
   left open is named and explained.
4. Runtime verification rose from 61.1% to 72.8% of capability weight, and
   every tier upgrade names the journey steps that earn it, checked against
   the journal by the generator.
5. No security boundary was weakened, no test was deleted or relaxed, and
   the suite grew by 54 tests.
6. No implementation score was raised on the strength of styling, a page
   existing, or a verification build passing.

**Stop here.** REC-09 is not begun.
