# SCANER — Full Workspace Capability and Usability Matrix

Phase A. What every workspace is for, what it can do today, what it is
missing, and how the gap will be verified as closed.

Measured, not estimated: `scripts/capture_interface.py` starts the accepted
application, drives Edge over the DevTools protocol, signs in through the
login form, visits every workspace, and records the controls that are
actually on screen, the backend requests each workspace makes, and a
screenshot. Evidence: `evidence/interface-inventory.json`,
`evidence/before/`.

---

## 1. The measurement

Every view carries five header buttons (sidebar, theme, language, lock, log
out). Subtracting those gives the controls each workspace actually owns.

| Workspace | Own controls | Inputs | Selects | Text on screen | API calls on load |
|---|---:|---:|---:|---:|---:|
| Dashboard | 5 | 0 | 0 | 423 | 8 |
| Smart Scan | 7 | 8 | 5 | 922 | 2 |
| Extract / Copy Text | 1 | 1 | 4 | 382 | 1 |
| PDF & Image Tools | 3 | 4 | 1 | 381 | 1 |
| Documents | 7 | 3 | 1 | 545 | 1 |
| Profiles | 1 | 2 | 0 | 188 | 2 |
| Cases | 7 | 3 | 2 | 643 | 5 |
| Fill Form | 1 | 0 | 3 | 231 | 3 |
| **Templates** | **1** | 0 | 0 | 180 | 1 |
| **Batch & Workflows** | **1** | 2 | 0 | 209 | 1 |
| Devices | 5 | 2 | 7 | 2618 | 5 |
| **Sharing & Collection** | **1** | 0 | 0 | 295 | 1 |
| **Jobs** | **0** | 0 | 0 | 163 | 1 |
| **Audit** | **0** | 0 | 0 | 403 | 1 |
| **Settings** | **0** | 0 | 0 | 233 | 1 |

The backend exposes **159 endpoints** across 17 modules. The frontend is
**3,190 lines** across 14 components and one 113-line stylesheet. Six
workspaces own one control or none.

---

## 2. The matrix

### Dashboard
*Objective:* see the state of the workspace and get to work.
**Has:** four counts, five shortcuts, a version line.
**Missing:** pending verification, failed jobs, expiring documents, incoming
captures, recent activity. The counts are derived by fetching whole lists
and measuring them client-side. A hardcoded sentence claims integrations are
"environment-blocked until PH-12.05 device validation" — the same class of
fabricated status REC-07 removed from Devices, still present here. Cards do
not navigate.
*Verify:* each card opens the matching filtered view; every figure traced to
an endpoint; no sentence on the page that is not measured.

### Smart Scan Studio
*Objective:* prepare a document for OCR.
**Has:** the most complete workspace. Import, drag-and-drop, **clipboard
paste**, vault selection, corner detection and manual corners, brightness,
contrast, grayscale, deskew, rotate, zoom, A4 layout, multi-page, PDF page
import, regions, presets.
**Missing:** the three-pane layout §9 asks for; scanner and mobile-capture
sources in the same place; provenance on a pasted image; preview before an
import is written.
*Verify:* a paste reaches the vault with `source: clipboard` recorded.

### Extract / Copy Text
*Objective:* read a document and correct the reading.
**Has:** language selection, run OCR, raw and corrected text, copy, export,
confidence highlighting.
**Missing:** the split-screen of §10 — no document beside the text, no page
navigation, no zoom, no clickable evidence regions linking a field to where
it was read.
*Verify:* clicking an extracted field highlights its region in the document.

### PDF & Image Tools
*Objective:* operate on PDFs.
**Has:** inspect, job submission, pending-preview confirmation.
**Missing:** the workspace of §12 — no thumbnail tray, no page navigation,
no zoom, no visible merge/split/extract/reorder surface.
*Verify:* each operation driven from the interface, with its output
distinguishable from the original.

### Documents (Vault)
*Objective:* find and manage documents.
**Has:** list, upload, search, preview, download, delete, integrity check.
**Missing:** grid view, filters, sorting, category and review status,
thumbnails, version history, retention and privacy actions.
*Verify:* filter and sort against a seeded set; version history opened.

### Profiles
*Objective:* manage a person and their documents.
**Has:** list and create.
**Missing:** nearly everything §11 asks for — linked documents, document
instances, which instance is current or superseded, verification readiness,
conflicts, expiry, cases, reuse eligibility, per-value provenance.
*Verify:* a person with two passports shows which is current, and a
document-level value names the instance it came from.

### Cases
*Objective:* assemble a package.
**Has:** list, create, checklist, share link creation.
**Missing:** consistency with the rest of the shell; status clarity.

### Fill Form
*Objective:* fill a PDF form from a verified profile.
**Has:** profile select, document select, discover, preview, confirm.
**Missing:** mapping review, per-value provenance, missing and conflicting
values, prohibited-field disclosure, result summary.

### Templates — **F-UX-004**
*Objective:* create and generate documents from templates.
**Has:** one button. It posts a **hardcoded** template named "Service
letter" whose body is fixed in the source, including a `{{secret_note}}`
placeholder.
**Missing:** everything. No name field, no body editor, no versioning, no
search, no selection, no placeholder configuration, no preview, no
generation, no output review.
*Verify:* an operator creates a named template, edits it, previews it and
generates a document, without the source being touched.

### Batch & Workflows — **F-UX-004**
*Objective:* run an operation over many documents.
**Has:** document checkboxes and one button that creates a **hardcoded**
recipe named "Compress batch" with one fixed step, then prints a sentence
telling the operator to go and look at Jobs.
**Missing:** recipe selection, recipe creation, execution preview, per-item
progress, cancellation, retry, partial-success reporting, failure detail,
output management.
*Verify:* a batch run from the interface showing per-item progress, one
failure, and a retry of only that item.

### Devices
*Objective:* scanner and mobile capture.
**Has:** the REC-07 workspace — measured state, device selection,
capability-driven settings, acquisition, progress, cancel, pairing,
approval, revocation, incoming review.
**Missing:** operator-witnessed use (F-UX-003 remains partial); consistency
with the new design system; two bilingual concatenated headings this batch
introduced.

### Sharing & Collection
*Objective:* request documents from outside.
**Has:** one button creating a **hardcoded** "Document request", plus accept
and reject when a row is pending.
**Missing:** a title field, scope, expiry, revocation surface. A static
paragraph describes share-link behaviour this workspace does not provide.

### Jobs — **zero controls**
*Objective:* see what is running and what failed.
**Has:** an unpaginated list of lines. 163 characters on screen.
**Missing:** filters, status, progress, paging, cancel, retry, failure
detail.

### Audit — **zero controls**
*Objective:* see what happened.
**Has:** an unpaginated list of lines.
**Missing:** filters by actor, action, object and date; paging; export.

### Settings — **zero controls, F-UX-001**
*Objective:* configure the workspace.
**Has:** four values printed as text.
**Missing:** every control. See §3.

---

## 3. What the audit corrected about three assigned findings

Phase A is also where a finding gets checked against the code rather than
repeated. Three of the ten do not describe the current application, and one
of those three is this agent's own from REC-07. All three are restated in
the register with what is actually wrong.

### F-INT-001 — "Desktop clipboard image import is not implemented"

**Wrong, and it was my finding.** `ScanStudio.tsx:115-126` installs a paste
handler that takes *every* pasted image — not just the first — and routes
each through `importFile`, the same path a chosen file takes, into the
shared intake pipeline. I registered this in REC-07 from reading §3 against
a list of channels without checking the workspace. That is the failure mode
REC-06's F-EVD-002 was about, in the other direction: asserting absence
without looking.

What is *actually* wrong, and is the real work:
* **No provenance.** `importFile` posts filename, title and storage area and
  nothing else, so a pasted image is indistinguishable from an uploaded
  file. §9 requires acquisition provenance.
* **No preview before saving.** The import is written, *then* previewed.
* **The handler is re-registered on every render** — `useEffect` with no
  dependency array.

### F-UX-001 — "…and retention_days is not enforced anywhere server-side"

**No longer true.** `modules/admin/retention.py:122` reads `retention_days`
from the workspace settings, and `identity_access/service.py:121` reads
`session_minutes`. Two of the four settings *are* enforced.

What is actually wrong:
* **The interface is read-only** — 0 controls, as measured.
* **`PUT /api/v1/admin/settings` takes a bare `dict`.** No schema, no
  validation, no bounds. `{"retention_days": -5}` is stored.
* **`ocr_language` is stored and never read.** Nothing consults it; OCR
  takes a per-request language defaulting to `ben+eng`.
* **`language` is stored and never read.** The interface keeps language in
  React state initialised to `"en"` on every load.

### F-UX-005 — "pdf.worker.min ships at 1.34 MB in a single chunk"

**No longer true.** `PdfTools.tsx:40-41` already imports `pdfjs-dist` and
its worker dynamically, and the production build emits them as separate
chunks: `pdf-*.js` 321 kB and `pdf.worker.min-*.js` 0.07 kB, loaded only
when a PDF operation runs.

What is actually wrong: **every workspace is in the initial chunk.**
`App.tsx` statically imports all fourteen components, so `index-*.js` is
240 kB and contains Smart Scan, PDF tools, Devices and the rest whether or
not they are opened. Route-level splitting is the remaining work, and the
measurement to beat is the current initial payload, not the worker.

### F-BRW-008 — "Confirm button accumulates in the inline panel"

**Cannot occur today: there is no inline panel.** REC-05 rebuilt the
extension as a five-step popup and removed the inline preview path;
`content.js` constructs no DOM at all. §14 requires the inline Smart
Autofill workflow to be *built*, which would reintroduce exactly this risk,
so F-BRW-008 is treated as a constraint on the new panel — one panel, one
confirm, replaced not appended — rather than as a bug to repair.

---

## 4. Defects Phase A found

| New | What |
|---|---|
| The collapsed sidebar empties its buttons | `font-size: 0` hides labels, and the icon is in the same text node, so **15 controls render with no visible content** |
| A routed view nothing can reach | `mobile` is still routed in `App.tsx` after REC-07 moved its controls into Devices |
| Light theme is partial | Base styles hardcode dark hex values; only `.card`, `button`, `aside` and inputs are overridden, so tables, dropzones, badges and previews keep dark-theme colours in light mode |
| Dead code in the shell | `runDemoJob` and `navPlanned` are defined and never rendered |
| Bilingual concatenated headings | "Jobs / কাজ", "Audit / অডিট", "Settings / সেটিংস", and two introduced by REC-07 in Devices — exactly what §18 forbids |
| The dashboard states integration status it never measured | "environment-blocked until PH-12.05 device validation" |
| 113 hardcoded user-facing strings | Across 9 components; worst are Devices (33), the shell (21), Cases (17), Workspaces (17) |

Localization is not, as the finding suggests, a thin dictionary: the
dictionary has **217 English keys and 216 Bangla** — only `mode` is missing.
The gap is that components do not use it.

---

## 5. Verification method, per gap

| Gap | How it will be shown closed |
|---|---|
| Dead controls | The inventory run re-executed; zero controls rendered at zero font; no unreachable routed view |
| Settings | A setting changed through the interface, then asserted enforced server-side; invalid values refused with a named code |
| Localization | Every workspace captured in both languages; a missing-key check that fails the build |
| Templates and batch | An end-to-end run driven through the interface, with per-item progress and a retry |
| Provenance | A pasted image in the vault carrying `source: clipboard` |
| Bundle | Initial payload measured before and after, with PDF operations still working |
| Theme | Contrast sampled in both themes across the surfaces that are currently wrong |
| Inline autofill | One panel, one confirm, asserted after repeated previews |

Styling alone closes none of these, which is what §21 requires.

---

# Part Two — the delivered state

Written at the end of REC-08. Sections 1–5 above are the Phase A
measurement of the accepted baseline `a83bbd8` and are left unaltered, so
the before-state cannot be quietly revised after the fact.

## 6. Every workspace, what it now does, and what shows it

| Workspace | What it does now | Runtime evidence | Still missing |
|---|---|---|---|
| **Dashboard** | Eight figures, each read from an endpoint; cards navigate to the matching workspace; an unreadable figure says so instead of showing zero | "every dashboard count was read from the server" — 8 cards, 0 unreadable, no invented banner | Expiring-document and pending-verification cards are counts, not filtered views |
| **Smart Scan** | Three-pane studio; file picker, drag-and-drop and **clipboard** all stage into one tray; preview before saving; provenance recorded; original bytes preserved | "Smart Scan opens with a source to import from"; "a chosen image waits for confirmation before it is saved" | Multi-page reordering before save |
| **Extract / Copy text** | Split screen: page evidence on the left, tabbed review (text / extraction / identity) on the right; click-to-locate in both directions; candidate vs resolved vs verified distinguished; low-confidence guidance | Six journey steps, including the **painted** highlight rectangle | Region-level re-OCR |
| **PDF & image tools** | Every page rendered, thumbnail strip doubling as page selector, zoom, keyboard **and** drag reordering, redaction drawn on the page, temporary output labelled as temporary | Six journey steps, including "confirming saves it as a new document beside the original" | Redaction is visual-plus-removal on text layers only; form filling is in Fill form |
| **Documents** | List and grid, server-side type and area filters, search, expiry badges, version history per document | Four journey steps, including a filter that **discriminates** rather than merely emptying | Bulk operations |
| **Profiles** | Instance-aware: current / superseded / expired per document, each document-scoped value naming its source document | "two instances of one document type are told apart"; "a document-scoped value names the instance it came from" | Relationships and groups (C22, unassigned) |
| **Cases** | Real create form; the title is the one typed in | "a case created through the form appears in the list"; loaded ten times in a row without error | Package manifest and wrong-subject prevention not runtime-verified (C29 held at tier T) |
| **Fill form** | Field selection against the shared registry; verified-only values | Covered by the templates path and the browser runs | — |
| **Templates** | Create, search, version, placeholders, preview, generate; generation only on the confirmed call; unverified placeholders refused **by name** | Four journey steps | Per-value manual override at generation; mail-merge over a recipient list |
| **Batch & workflows** | Recipe steps, per-item progress, retry, cancellation — on the **existing** shared job system | Covered by the jobs steps and `test_templates_batch.py` | Notifications |
| **Devices** | Measured device states, no fabricated connectivity | "the device workspace reports measured device states" | Physical hardware (G7, G8) |
| **Sharing & collection** | Collection requests with a typed title | Workspace opens clean, 0 nameless controls | Recipient workflow (C32 at 0.50) |
| **Jobs** | Filters, paging, status, and **authorized actions** — cancel and retry exactly where they apply | "job actions are offered only where they apply" (7 rows checked, 0 wrong); "a running job is cancelled … and settles as cancelled" | — |
| **Sign-in security** *(new)* | Per-account enrolment, status, recovery-code count, administrator reset | Five journey steps | Nothing can **require** a second factor (gate G4) |
| **Audit** | Filters, paging, the run's own events | "the audit workspace shows the events this run generated" | Export |
| **Settings** | Validation on both sides, persistence, per-value **"enforced server-side: where"** read from the endpoint, clear restart requirements | Four journey steps including two negative ones | Retention and destructive operations stay outside this screen by design |

## 7. The Phase A defects, settled

| Phase A defect | Outcome |
|---|---|
| Collapsed sidebar empties its buttons | Fixed; `--target-min` holds every control at 32px, asserted by "collapsed navigation keeps every control usable" |
| A routed view nothing can reach (`mobile`) | Removed; its controls live in Devices |
| Light theme partial | Replaced by a two-theme token system; all four theme/language combinations captured |
| Dead code in the shell | Removed |
| Bilingual concatenated headings | Gone; one dictionary per render |
| Dashboard states status it never measured | Removed; every figure traced to an endpoint |
| 113 hardcoded strings | 0, with four reviewed exemptions, parity enforced by the type system |

## 8. The verification promises of §5, kept

| Promised check | Result |
|---|---|
| Zero controls at zero font; no unreachable view | Passing |
| A setting changed, then asserted enforced server-side; invalid refused with a named code | Passing (HTTP 422) |
| Every workspace in both languages; a missing-key check that fails the build | Passing; the check is the type system |
| Templates and batch driven end to end with per-item progress and a retry | Passing |
| A pasted image carrying `source: clipboard` | Passing; and forged provenance is now refused (F-INT-002) |
| Initial payload measured before and after, PDF operations still working | Passing — and it found F-PDF-001 |
| Contrast sampled in both themes | Passing — and it found F-UX-006 |
| One panel, one confirm, asserted after repeated previews | Passing, 15/15 in both browsers |

Nothing in this table was closed by styling.
