# SCANER — Master Product Requirements & Capability Architecture

**Document ID:** SCANER-PH-01.03-PRD  
**Version:** v0.9 (consolidation draft for PH-01.04 acceptance)  
**Date:** 24 December 2026  
**Product Owner:** Md Moynul Hasan  
**Main Architect:** ChatGPT  
**Implementation Agent:** Muse AI  
**Project status:** Greenfield, according to Muse AI's PH-01.01 readiness report; repository state was not independently inspected. No application implementation authorized by this document alone.

## 0. Authority and document control

This PRD consolidates the Stage 01 research baseline (40 capability areas, C01–C40), the gap/UX addendum (22 refinements, U01–U22), the adopted 15-phase roadmap, and the Product Owner's explicit approval of DEC-01–DEC-15. The capability and enhancement IDs remain stable; neither list is multiplied into separate services or modules. The approved decisions are authoritative. This PRD is a proposed implementation baseline pending PH-01.04 acceptance; detailed technical choices remain conditional on PH-02 feasibility and PH-03 architecture.

**Source records:** Master Research Report, v0.1; Gap Analysis & UX Addendum; PH-01.01 agent readiness report; PH-01.02 owner decisions and approval. Research evidence, originally inspected on 23 December 2026, demonstrates enabling capabilities, not production readiness or measured performance. This document introduces proposed acceptance criteria and phase placements; they are not independent test results.

**Scope rule:** Product capability coverage != first-release commitment. P0 includes the essential pilot scope, P1 post-pilot or controlled expansion, P2 advanced or conditional. Foundational security is mandatory from day one; optional integrations and feature-specific scope must be approved before implementation. No real customer data, credentials, live portal submission, or external publishing is authorized by product approval.

## 1. Product decision register — owner approved

| ID | Approved decision | Operational interpretation |
|---|---|---|
| DEC-01 | Independent Universal Document OS | General-purpose platform; travel workflow is a first use case, not a hardcoded data schema. |
| DEC-02 | Personal + Professional + Business + Enterprise users | Shared core capabilities; differentiated journeys, access and entitlements where justified. |
| DEC-03 | Bangladesh first + international expansion | Bangla/English and local use cases first; geography, document schemas, languages and formats extensible. |
| DEC-04 | 40 capability areas + 22 UX enhancements | Governing full catalogue; staged release, no duplicate count, no promise of universal compatibility. |
| DEC-05 | Quick Tools + Professional Workspace | Temporary document utility actions; persistent authorized profile/case work. |
| DEC-06 | External AI API independent by default | Core supported workflows require no paid or external AI API; local models/rules; cloud AI optional only under explicit policy. |
| DEC-07 | Web + PWA + Browser Extension first; native integration progressively | Reuse shared backend and data contract; hardware/OS bridge only when justified. |
| DEC-08 | Local-capable + cloud-ready hybrid architecture | Office LAN hub is a candidate pilot deployment; no promise of device-offline sync until validated. |
| DEC-09 | Privacy-first, protected originals, verified reusable data | Immutable original while retained, separate derivatives/candidates/verified facts, explicit scope and disclosure. |
| DEC-10 | English + Bangla; multilingual-ready | Localized labels, Unicode, font/rendering validation and language-specific document schema rules. |
| DEC-11 | Personal, Professional, Business, Enterprise editions | Proposed entitlement strategy, not approved pricing or subscription implementation. |
| DEC-12 | 15 master phases + controlled batch acceptance | PH-00–PH-14; scoped assignments, risk-based tests, evidence, owner approval and gated release. |
| DEC-13 | React + TypeScript + Python + FastAPI + PostgreSQL direction | Conditional until technical feasibility, library licensing, device support and architecture review. |
| DEC-14 | M&N Holidays first pilot subject to authorization and data protection | Written organization approval, lawful data handling and IP/ownership clarity required before real records or production. |
| DEC-15 | SCANER working name; final branding later | Internal working identity, no trademark/domain availability claim. |

**Approval record:** The Product Owner agreed to all DEC-01–DEC-15 in the project conversation. This is product-direction approval, not approval to transmit personal data or initiate an unassigned build. All open implementation and authorization decisions remain open.

## 2. Vision, value and boundaries

**Vision:** Capture a document once; create a faithful digital copy; extract and review data; reuse verified information with purpose-specific consent and control. A user should not repeatedly crop scanned cards, type the same passport details, or prepare the same document package manually.

**Product promise:** Scan once. Verify once. Reuse with control.

The differentiating path is Capture → Document Intelligence → Verified Profile → Form/Document Reuse → Case/Workflow. SCANER also provides useful one-off document tools without forcing permanent personal records. The platform is not an issuer of identity documents, a universal identity-authenticity verifier, an unrestricted browser bot, a replacement for all office applications, or a legal decision-maker.

### 2.1 Success outcomes (measured in PH-02/13)

- Reduced manual crop/rotation/formatting and retyping for supported, authorized tasks.
- Reliable source-linked field extraction and human review without changing authoritative originals.
- Safe reuse into supported website/PDF forms, with manual fallback where mapping fails.
- Reduced time to find documents and prepare ordered, purpose-specific packages.
- Usable Bangla/English task UX and stable local processing; errors/failures reported clearly.
- Verified willingness to adopt and operational cost: no unmeasured time-saving, market-size, revenue or accuracy claims.
- No known critical unresolved security issue, unauthorized disclosure, wrong-profile fill or source corruption in required release regression tests.

## 3. Users, operating modes and product surfaces

| Persona / actor | User need | Primary mode | Access principle |
|---|---|---|---|
| Personal user | Scan, crop, search text, convert, print, archive personal documents | Quick Tools / private workspace | Minimum retention; explicit save; no access to other users |
| Professional operator | Repeated capture, approved extraction, selected field copy, form filling | Professional Workspace | Assigned subject/case; explicit disclosure |
| Reviewer / supervisor | Resolve conflicting data, approve extraction, review package and work status | Workspace review queue | Scoped review authority; no blanket all-record permission |
| Organization admin | Manage users, templates, policies, supported destinations, backup and audit | Admin | Tenant/workspace boundaries, least privilege; no implicit unlimited raw-ID access |
| Applicant / customer (later) | Supply requested documents or corrections | Scoped request portal | Upload-only or narrowly granted access; pending changes |
| Developer / integration operator (later) | Connect authorized systems, deploy engine adapters | API/integration administration | Explicit, versioned, purpose-scoped authorization |

### 3.1 Quick Tools
Use a file or camera image without creating a permanent profile. Default actions: scan/crop, extract/copy text, merge/split PDF, convert, compress, searchable PDF, print layout, permitted redaction. A bounded temporary workspace has defined cleanup; save/attach/download is explicit. Restricted organizational data cannot be exposed simply by using a Quick Tool. Advanced controls are progressively disclosed, not eliminated.

### 3.2 Professional Workspace
Persistent document vault, verified profile records, selected case, document checklist, destination-specific export and form reuse. Users can save/resume authorized tasks, inspect source evidence, correct or reject candidates, manage renewals and history. Separate tenant/case/user authorization is enforced server-side, not just through hidden UI.

### 3.3 Platform strategy
Responsive React web UI and installable PWA (where supported) share business API; browser extension uses explicit user invocation, selected destinations and minimal permissions; optional Windows-native scanner/region OCR helper communicates through authenticated, narrow contracts. Desktop wrapper and native mobile apps are not mandatory initial deliverables. PWA is not automatically offline-capable for private data; direct scanner and share-target support depends on devices/permissions and feasibility. Offline local hub requires local services and network; web forms require target connectivity.

### 3.4 Task-first navigation
Home → Scan/Add document, Extract/Copy data, Fill form, PDF & Image tools, Profiles & Cases, Continue work. Contextual tools in the document/profile/case; admin settings separate, role scoped. Users do not navigate technical engine names or 40 separate menus. Quick actions, saved processing presets, safe keyboard shortcuts, mobile-responsive review and language switch. All errors, review states and consequences are visible. Representative clean-input flows target about three meaningful decisions, not a fixed or guaranteed click count. Critical-field verification and consent cannot be skipped to reduce clicks.

## 4. Core workflow requirements

| ID | Workflow | Required behavior and failure path |
|---|---|---|
| WF-01 | Capture → derivative | Add image/PDF or supported scanner; validate intake, preserve source, propose crop/rotate/enhance. Preview and correct; save/export/attach explicit. Unknown boundaries or low-quality image prompt retake/manual review. |
| WF-02 | Passport → verified profile | Inspect authorized document, OCR visual/MRZ separately where applicable, check format/consistency, propose candidate fields. Show source regions; review critical fields; select/create subject explicitly; link verified data to exact source and history. Ambiguity/conflicts go to review. |
| WF-03 | NID/other document → fields | Recognize supported versions/front-back; extract printed Bangla/English values and schema-defined fields. No inference of unknown address/English name or authenticity. Manual entry/review available with provenance. |
| WF-04 | Quick text extraction | Select source area or document, get text and coordinate context, correct transcript, copy selected data or export. Original image/PDF unchanged. Optional native screen-region capture later uses explicit operator selection only. |
| WF-05 | Verify profile data | Compare raw and normalized candidate values, confirm source, reviewer and timestamp; keep conflicting/superseded values as history. Unknown, blank, not applicable and verified are distinct. |
| WF-06 | Browser form fill | User invokes on approved destination, selects profile/case/current document, reviews proposed visible field mapping and exact destination, explicitly approves disclosed values, fills supported controls, sees per-field results; manually checks and submits if authorized. |
| WF-07 | PDF form fill/export | Detect supported fillable fields; select template/profile, preview mappings, generate derivative, render/print verify. Flat form overlay only where authorized, supported and verified; signed/protected/unsupported formats handled explicitly. |
| WF-08 | Document preparation | Select recipe, format, page geometry, quality and required slot; preview size/dimensions and warnings; output corrected derivative only. ID front/back on A4 and document/photo sizing follow maintained rules, not fabricated identity features. |
| WF-09 | Case/package | Select purpose and versioned requirement checklist; link authorized records; show missing docs/data and conflict status; prepare ordered package manifest; operator confirms export. No guarantee of acceptance by embassy or third party. |
| WF-10 | Batch handling | User chooses recipe and files; per-item queue status, bounded retries, partial results and exception queue; assign unresolved documents explicitly; never silently attach to wrong person or bulk-disclose. |
| WF-11 | Phone handoff | Confirm destination case/workstation, issue short-lived opaque session, user captures/selects and confirms upload; verify receiving status, expiry and replay protection. No sensitive data in public QR. File import fallback. |
| WF-12 | Customer correction / sharing (later) | Authorized scoped request for missing data/docs, time-limited access, correction submitted as pending evidence; reviewer decides verified state. Share exact selected data/documents and destination; revoke eligible links. |
| WF-13 | Search and lifecycle | Search authorized metadata/full text and exact fields; expiry, renewal and replacement tracked; prior submitted snapshots retained according to policy; data export/delete/restore managed with correct scope. |

## 5. Master capability architecture — 40 areas

Priority wording remains compatible with the research baseline. Phase placement and testable acceptance evidence are proposed planning refinements. Phase numbers denote the planned primary delivery gate or later expansion—not a requirement that every feature in a row ship together. Earlier security and feasibility dependencies apply.

| ID | Capability area | Required capability (research baseline) | Priority | Planned phase(s) | Acceptance evidence |
|---|---|---|---|---|---|
| C01 | Universal intake | Drag/drop, file picker, mobile capture/upload, clipboard image, existing image/PDF, batch import, intake queue; quarantine suspicious or unsupported files | P0 | PH-05 | Valid supported files enter the correct scoped intake; invalid or oversized input is rejected safely; original integrity reference recorded. |
| C02 | Smart image scan studio | Edge proposals, manual four-corner crop, perspective correction, rotation, deskew, contrast, adaptive threshold, background/shadow reduction, non-destructive history | P0 | PH-05 | Crop, orientation and enhancement preview can be corrected; output saved as derivative; original byte hash unchanged. |
| C03 | Multi-document and multi-page processing | Multiple cards on a page, reorder, split, front/back pairing, page thumbnails, individual export | P0 basic / P1 automatic complex cases | PH-05; PH-10 advanced | User can order, split, pair and export pages; uncertain multi-document segmentation remains reviewable. |
| C04 | Capture quality control | Blur, clipping, glare, readability, DPI/resolution guidance, retake prompts, manual override and no hallucinated restoration | P0 | PH-05 | Detected quality issues prompt review/retake; manual override is explicit; no fabricated missing content. |
| C05 | Desktop scanner connector | WIA/TWAIN/eSCL as supported; device discovery, platen/ADF/duplex, DPI, source selection, native helper permissions | P1; earlier if observed office need requires it | PH-11; earlier spike only | One supported scanner fixture/device passes acquisition, settings and error recovery; unsupported devices retain file-import fallback. |
| C06 | Intake channels and imports | Email attachments, secure customer portal, QR upload handoff, watch folder, authorized cloud drives/device imports | P1/P2 | PH-10/11 | Supported authorized channel previews destination and files; failure, expiry and replay tests pass for implemented channel. |
| C07 | OCR engine orchestrator | Tesseract local baseline, engine abstraction, language selection, token bounding boxes, confidence, page image coordinates | P0 | PH-06 | Local OCR returns source-linked text, confidence and coordinates; engine/language version recorded; no mandatory external API. |
| C08 | Layout and reading-order analysis | Text blocks, columns, headings, key-value pairs, tables and cells, mixed image/text PDF | P1; limited P0 for target docs | PH-06; PH-11 advanced | Supported block/table fixtures retain readable order and source location; uncertain structure identified. |
| C09 | Document classification | Rules/templates for passport, NID, supporting docs; confidence, unknown class, human override | P0 | PH-06 | Known synthetic types route correctly within measured limits; unknown remains unknown; user can override classification. |
| C10 | Document schema and extraction registry | Configurable fields, aliases, types, validators, document version and region rules, coordinate/label templates | P0 | PH-06; PH-10 admin builder | Versioned field schema can extract and validate supported fixtures; missing/unknown/ambiguous values are explicit. |
| C11 | MRZ, barcode and QR processing | Standards-based parsing; check digits where applicable; QR/barcode decode without assuming authenticity; supported issuer variants | P0 passport MRZ; P1 additional codes | PH-06; later variants | MRZ parsing/check-digit tests pass on supported valid and corrupted synthetic fixtures; no authenticity claim. |
| C12 | Advanced retrieval and language intelligence | Search, translation, summarization, local semantic search, Q&A, handwriting and complex layout research | P1/P2; optional models | PH-11/14 optional | Each released optional intelligence action states engine/source limits, uses approved data scope and can fail safely. |
| C13 | PDF workspace | Preview, reorder, rotate, merge, split, extract pages, compress; preserve original for signed/official docs | P0 | PH-08 | Supported PDF operations return verified derivatives with expected pages; protected/signed files receive appropriate restrictions. |
| C14 | Searchable PDF and transcription studio | Select, search, copy OCR text; edit verified transcription; text-layer export; source image overlay with bounding boxes | P0 | PH-06/08 | Search/copy output is linked to source; corrected transcript is separate; searchable PDF render verified. |
| C15 | Document authoring | Lightweight original business documents, letters, generated templates, rich text, notes, headers/footers, future office integration | P1 | PH-08 advanced | Supported original authoring/template output renders correctly including Unicode; no misleading alteration of evidence. |
| C16 | Document conversion | JPG/PNG/PDF first; text/CSV/JSON, DOCX/XLSX conversion where supported; warn on layout loss | P0 basic / P1 advanced | PH-08 | Supported input-output pairs tested; loss warnings visible; invalid/unsupported conversions explicit. |
| C17 | Template and mail-merge studio | Dynamic fields, approved content, letters/cover sheets, reusable tables, batch generation, versioned layouts | P1 | PH-08/10 | Approved template versions merge selected verified fields into correct documents; batch outputs scoped and previewable. |
| C18 | Redaction, annotation and print studio | True redaction verification, highlight/comment, watermarks, ID front/back on A4, page size, scaling, print/export, visa-photo size and quality rules | P0 basic / P1 advanced | PH-08 | Print layout and export match settings; redaction tested against extraction and rendering before release; source retained. |
| C19 | Universal subject manager | Individual, organization and configurable subject types; search, access scopes, customer references | P0 individual / P1 others | PH-07 | Authorized operator can find/create subject and attach documents; scope controls deny unauthorized access. |
| C20 | Verified field registry | Stable canonical keys, raw/normalized values, confidence, source spans, reviewer/date, history; unknown vs blank vs not applicable | P0 | PH-07 | Candidate fields become verified only after appropriate review; raw value, normalized value, source and history preserved. |
| C21 | Identity reconciliation | Candidate matches, duplicates, conflicting identifiers, document renewals, no silent merge, reversible user-confirmed links | P0 | PH-07 | Duplicate/conflict candidates never silently merge; authorized resolution is reviewable and reversible where applicable. |
| C22 | Relationships and groups | Family, dependent, sponsor, travel group, organization representatives, authorization-specific views | P1 | PH-07/10 | Relationships record roles and valid context; selecting family/group does not disclose unrelated subjects. |
| C23 | Validation and normalization | Date formats, name parts, case/transliteration, country codes, passport expiry, phone formats; preserve original spelling | P0 | PH-07 | Field normalization preserves raw evidence and semantic distinctness; invalid formats/conflicts flagged. |
| C24 | Expiry and lifecycle tracking | Issue/expiry, renewal, superseded records, missing document flags, configurable alerts | P0 basic / P1 reminders | PH-07/10 | New/superseded documents remain separate; dates/expiry and alert logic match test fixtures. |
| C25 | Browser form inspection and autofill | Chrome/Edge extension, activeTab or approved host permissions, labels/types/options, staged fill and review, no autonomous submission | P0 pilot sites only | PH-09 | On approved test target, selected verified values fill visible mapped fields; wrong origin/subject blocked; no autosubmit. |
| C26 | Form mapping and template learning | Canonical fields to field fingerprints, aliases, transformations, origin/page fingerprint, corrections, approval, versioning and rollback | P0 | PH-09 | Template version binds target origin/fingerprint and mapping; can review changes/rollback; no stored client values in template. |
| C27 | PDF form filling | AcroForm fillable fields first; coordinate-based overlays for authorized flat application PDFs, alignment and print verification; XFA later | P0 basic / P1 advanced | PH-09 | Supported AcroForm/authorized overlay outputs render and print correctly as derivative; unsupported formats flagged. |
| C28 | Internal form builder | Define fields/constraints/choices, conditional logic, reusable registrations, draft/submission flow, export | P1 | PH-09/10 | Versioned form definition validates fields and drafts; user can review and export permitted data. |
| C29 | Case/checklist and package builder | Versioned purpose/route/country document requirements, ordered bundle, upload slot validation, checklist status, missing field checks | P0 simple case / P1 configurable | PH-09 basic; PH-10 advanced | Case shows effective requirement version, missing/ready items and ordered export preview; no visa approval guarantee. |
| C30 | Workflow and batch automation | Queues, approval, routing, notifications, group mail-merge/form generation, configured triggers, retry/idempotency, authorized APIs | P1/P2 | PH-10 | Jobs report per-item status, progress, safe retries and approval; unsupported action not silently executed. |
| C31 | Secure document vault | Immutable original, derivatives, MIME/hash, stable IDs, encryption, direct object access prevention, folder/tag/category, versioning, search | P0 | PH-04 foundation; PH-05/07 workflow | Original hash stable; authorized derivatives and search are scoped; no direct unauthorized object access. |
| C32 | Sharing and request portal | Expiring links, selected-document permissions, upload-only requests, revocation, consent, download logs, watermark where appropriate | P1 | PH-10/11 | Scoped expiring request/share links can be revoked; protected files are accessible only to intended authorization. |
| C33 | Review, signatures and approvals | Review tasks, approvals, history, ordinary e-signature workflow and separately evaluated cryptographic signature integrations | P1/P2 | PH-10/11 | Review decisions and approvals are auditable; signature states/integration boundaries explicit. |
| C34 | Retention and archival management | Policy-based retention, legal hold if applicable, export/portability, deletion workflow, backups and restores, searchable archival derivatives | P0 policy/backup / P1 automation | PH-04 policy; PH-12 verify | Retention policy, controlled deletion and tested restore cover originals, derivatives, indexes and backups per policy. |
| C35 | Identity, access and organization admin | Users, MFA, RBAC, tenant and case scopes, sessions, administrator controls, secrets management | P0 | PH-04; PH-14 tenancy | Auth and role/workspace/case permissions enforced server-side; denied-access tests pass. |
| C36 | Audit, privacy and security center | Consent/purpose records, redacted audit logs, disclosure previews, encryption, secure processing, access history and incident response | P0 | PH-04 onward; PH-12 verify | Disclosure/consent and changes logged without sensitive payload dumps; access, redaction and incidents handled. |
| C37 | Search, observability and reporting | Metadata/full-text search, filters, processing queue status, failure rates, workflow timings, user-visible quality status; sensitive telemetry controls | P0 | PH-04 onward; PH-10 reporting | Search and queue metrics respect access boundaries; no raw identity values in unrestricted logs/analytics. |
| C38 | Integration and developer platform | Versioned API, CLI, webhooks, adapters for storage, email, CRM/ERP, DMS; scoped API tokens; plugin contracts | P1/P2 | PH-11/14 | Implemented adapters use scoped API contract, explicit authorization, versioning and no data leakage. |
| C39 | Offline, sync and deployment management | Local/single-office mode, optional cloud, explicit offline queue, encrypted cache, change reconciliation, backups and device enrollment | P0 office hub baseline / P1-P2 disconnected sync | PH-04 office local; PH-11/14 sync | LAN-local workflows operate without external Internet when local services available; sync if released handles conflicts safely. |
| C40 | Extensibility and model policy | Engine plug-ins, schema/form editor, local model registry, optional provider allowlists, per-tenant configuration, license and model version inventory | P0 engine interface / P1 admin builders | PH-04 interface; PH-10/11 admin | Engine/schema/model adapters replaceable; versions, licenses and optional provider policy are recorded. |
## 6. UX and workflow enhancements — 22 traceable refinements

The enhancements are subordinate requirements mapped to one or more C-IDs (not new master modules). Their delivery follows the referenced capability and priority. U05 can move into P0 if confirmed essential for the pilot; U04/U06/U12/U20 require compatibility/feasibility checks. Preserve the full mapping catalogue for later phase acceptance.

| ID | Proposed capability enhancement | Baseline relation | User benefit | Priority |
|---|---|---|---|---|
| U01 | Task-first home and universal drop zone | Refine C01, C13–C18, C37 | Start with Scan, Extract/Copy, Fill Form, PDF Tools, Profiles, or Resume rather than technical engine names | P0 |
| U02 | Temporary quick tools without mandatory case/profile | Refine baseline Section 2 and C13–C18 | Convert, crop, read, copy or merge files without creating permanent records; explicit save and safe cleanup | P0 |
| U03 | Saved processing recipes and scanner presets | New concrete UX under C02, C05, C16, C29, C40 | Select Passport, NID Front+Back, A4 Scan or a verified destination-specific export preset; no repeated settings [A1] | P0 basic; P1 direct scanner |
| U04 | Share-to-SCANER and desktop entry points | New specific channels under C01, C06 | Share selected file/photo from a supported mobile OS or installed PWA; future explicit right-click, open-with and native helper [A4–A5] | P1 |
| U05 | Secure phone-to-office handoff | Refine C06 | Short-lived QR/session transfer of selected files to a confirmed workstation/case; no publicly encoded personal data | P0 if pilot need; otherwise P1 |
| U06 | Screen-region OCR and quick clipboard extraction | New under C07, C14 | User explicitly selects a visible image/text region; copy recognized text without importing a whole document [A2] | P1 native helper; P0 in document viewer |
| U07 | Click field to copy / approved-format copy | New practical UX under C20, C23, C25 | Copy DOB, name, document number or selected fields in required format when autofill unsupported; no global clipboard monitoring | P0 |
| U08 | One-screen visual review and exception queue | Refine C04, C07, C20, C23, C37 | Auto-highlight uncertainty, missing data and mismatches; source preview and one-click corrections; critical fields always reviewed | P0 |
| U09 | Candidate profile suggestion and last-used context | Refine C19, C21, C25 | Remove unnecessary searches; confirm selected person/case/current passport before disclosure; no silent merge or auto-selection on ambiguous data | P0 |
| U10 | Case-based smart document routing and safe filenames | Refine C09, C29, C31 | Propose folder/file name using allowed metadata; attach to selected case; de-identified default export names where suitable | P0 |
| U11 | Specific output presets and upload-preflight assistant | Refine C16, C18, C29 | Prepare supported file count, format, dimensions, page size, size cap and required document slot; preserve original and warn on quality loss | P0 |
| U12 | Point-and-click mapping trainer | Refine C10, C26–C28, C40 | Nondeveloper can map a target field to a canonical field once, verify origin and version, approve and reuse mapping without saving client values | P1; developer-managed pilot templates P0 |
| U13 | Fill missing only, preview each disclosure, recover local fill | Refine C25–C26 | Skip already-correct values by default; compare old/new values; select or omit fields; best-effort restore prior local values only (cannot retract data already sent) | P0 |
| U14 | Save/resume, next action and independent task status | Refine C29–C30, C37 | Operator can resume interrupted cases, view missing documents, review status and partial failures; no task list for simple one-off actions [A7] | P0 |
| U15 | User-controlled batch queue with per-item results | Refine C03, C30, C37 | Multi-document imports process in background; failed/ambiguous items collected for review and safe retries; never assign unknown files to people silently | P0 basic |
| U16 | Package manifest and export review | Refine C29, C31–C32, C36 | Ordered file list, target/effective requirement version, missing items, derivative type, final preview; authorized download only | P0 |
| U17 | Applicant self-service data correction and upload request | Refine C06, C19–C20, C32 | Customer can provide missing data/docs to correct case; submitted corrections become pending candidates, not silent verified-field changes | P1 |
| U18 | Decimal/date/name/script-safe quick modes and multilingual UI | Refine C08, C20, C23, C37 | Separate Bangla/English entry, preserve spelling and identifiers; zoom, keyboard, screen reader, contrast; optional platform read-aloud | P0 accessibility; optional read-aloud P1 |
| U19 | Document comparison overlay and change summary | Refine baseline comparison use case and C14, C20, C21 | Compare old/new passport or revised document visually and field-wise; distinguish expected renewal and actual conflict, no automatic authenticity claims | P1 |
| U20 | Desktop print-to-workspace, open-with, intake from approved mail/export | New concrete integrations under C06, C13, C15, C38 | Bring an authorized office document into selected quick tool/case without manual download-and-upload loops; native integrations require separate review | P2 |
| U21 | Self-service data portability and purpose-limited sharing | Refine C32, C34, C36 | Owner selects approved fields/files, sees recipient and purpose, exports portable data and revokes eligible access. No sensitive data in public QR codes or links | P1 |
| U22 | PDF security/signature inspection and accessibility checks | Refine C13, C18, C33, C36 | Detect restrictions/signature state and explain editing consequences; qualified validation integration where available; inspect output privacy/accessibility | P1/P2 |
## 7. Document support and format contract

| Family / format | Pilot depth | Later expansion / boundary |
|---|---|---|
| Passport | Supported biodata layout fixtures, visual OCR and relevant MRZ parser, name parts/identifier/nationality/date/evidence review; multiple passports and renewal history | Further issuing/layout variants, authorized authenticity integrations separately evaluated |
| Bangladesh NID | Authorized or synthetic front/back variants, Bangla/English printed names, date/identifier/address where present; human review | Additional supported versions and cross-document validation; no issuer database scraping |
| Other identity/travel/personal | Generic capture, OCR, title/type and manual custom fields | Birth/driving/visa/other issuer-specific schemas only after accuracy/permission tests |
| Business, education, employment, financial, legal, general | Generic scan/archive/search and authorized manual fields; no automatic eligibility decisions | Structured tables, templates, receipts/invoices, certificates, NOC, letters, signed docs under tested adapters |
| JPG/PNG/PDF | Core supported intake; JPEG/PNG and PDF exports; page/pixel quality inspection | HEIC/TIFF codec/device support evaluated; documented supported import list |
| Born-digital/scanned/mixed PDF | Native text extraction where present and OCR for appropriate image pages; preserve source; searchable derivative | Complex layout/conversion fidelity and archives separately tested |
| AcroForm PDF | Supported named fields and control types, reviewed mapped fill | Coordinate-based authorized flat forms, XFA and protected/signed cases require explicit support validation |
| DOCX/XLSX/other office formats | Export selected text/structured data where supported; PDF/CSV/JSON early | Conversion/authoring adapters later; no universal fidelity claim |
| Web / native forms | Approved browser targets and manual fallback | Complex widgets, iframes, desktop apps and connectors only with permission and tested compatibility |

Document detection, language recognition and field extraction are schema/version-driven. Unknown type, missing field, unreadable text and low confidence are first-class states. No general assertion that all documents can be recognized or edited.

### 7.1 Passport and NID integrity
MRZ format/check-digit validation proves internal consistency, not authentic issuance, identity ownership or current validity. Preserve visual-zone Unicode and MRZ transliteration separately, do not infer an exact name or ambiguous two-digit year without review. Critical identity facts must be checked against source before reuse. Original passport/NID scan is not editable as a genuine official record: editing applies to the data candidate/transcript, permitted template, or clearly identified derivative. True redaction must remove underlying content from export; visual overlays alone do not qualify. No invented seals, signatures, characters, or official document reconstruction.

## 8. Conceptual domain architecture (not final database schema)

| Domain / entity | Required responsibility |
|---|---|
| Workspace / tenant | Data ownership/scope, user and policy isolation, enabled engines/destinations |
| Account / role / permission | Identity, session, least privilege, assignment, admin and review scope |
| Subject / profile | Stable internal ID independent of passport/NID numbers; individual/organization extensibility |
| Subject relationship / group | Explicit roles, dates and purpose-scoped links (family/sponsor/dependent/group) |
| Application / case | Selected subjects, purpose, template/checklist version, progress, authorized staff |
| Document type / schema version | Classification rules, field definitions, languages, aliases, validators, layout templates |
| Document | Source channel, immutable content reference/hash, owner/scope, document type, subject and case links |
| Document revision / derivative | Crop, enhancement, searchable PDF, redacted/filled export, transform lineage |
| OCR run / source span | Engine/model/version, page coordinate, raw tokens/confidence, language and quality |
| Extraction candidate | Raw candidate, normalized proposal, semantic key, source span, review state |
| Verified field / history | Approved value, semantic key, original evidence, verifier/time, status, version and validity |
| Identity record | Issuer/class, document number, issue/expiry, current/superseded/unknown state; multiple records allowed |
| Processing recipe / job | Versioned actions, selected input, queue status, retry/idempotency, per-item result |
| Form target / mapping template | Approved origin or PDF fingerprint, version, visible target schema, canonical field mappings/transforms; no client values |
| Form session / disclosure | Exact selected subject/document/case, destination, approved fields, fill outcome, audit reference |
| Requirement set / checklist / package | Versioned purpose/destination requirements and source, review status, ordered manifest |
| Access / consent / audit event | Purpose, actor, destination, field/doc references, result, minimal redacted metadata |
| Retention / export / deletion / backup | Policy, lifecycle, holds where applicable, cleanup/restore evidence, authorized portability |

### 8.1 Non-negotiable data rules
- Original bytes are protected while retained; derivative/transcript and canonical changes never overwrite source evidence.
- Raw and normalized values are distinct. Confidence score is not verification or consent. Critical fields require source-linked human review.
- Semantic keys distinguish given names, surname, full name, nationality, country of birth, issuer, document number, etc. Date formats/mapping must not create semantic substitutions.
- Profile/document duplicate suggestions are candidates only. No silent merge or entity reassignment. Resolve conflicts and maintain reviewable history.
- Historical applications preserve the authorized snapshot/reference; later profile changes cannot silently rewrite submitted history.
- Use field-specific validation and state (unknown, blank, not applicable, pending, rejected, verified). Missing values are not generated.
- Data ownership and retention are explicit per workspace. Cleanup covers derivatives, temporary files, OCR cache/index and backups according to authorized policy; restoration remains tested.
- Avoid sensitive data in filenames, diagnostic logs, QR tokens, public links and telemetry.

## 9. Form automation and mapping contract

Browser MV3 candidate: use user-initiated session, temporary active-tab or explicitly approved host permissions; narrow destination and allowed content controls. Read relevant visible field descriptors (label, accessible name, input type, options, semantic token, section). Do not collect passwords, OTP, hidden tokens or unrelated page data. Show recipient origin, selected subject and exact proposed values/fields before disclosure. Fill only approved fields, skip already-correct values by default, show filled/skipped/ambiguous/unsupported/failed counts. Never promise to undo disclosure already transmitted.

Mapping records contain origin and form fingerprint, field identifiers, semantic keys, transformation rules, version and reviewer—not applicants' values. Human-reviewed mapping corrections may be reused; this is configuration learning, not autonomous model retraining. Changed destination, page or schema must trigger revalidation. Supported fixtures and allowed live targets form a maintained support registry. Plain HTML fields first; complex controls, cross-origin frames, closed shadow DOM, canvas and native targets are conditional or unsupported. No security/terms bypass, CAPTCHA or OTP automation, autonomous final submission, declarations, legal signature or payment. User checks actual page; manual copy fallback remains available for supported verified fields.

PDF form workflow uses reviewed supported AcroForm fields first; output separate file and verify rendered results. Flat application overlay later, only authorized and supported; enforce geometry, actual form suitability and printed output. XFA, encrypted or digitally signed forms require detection, legitimate access, warning and specific handling; no bypass or misleading signature edits.

## 10. Architecture constraints and technology direction

**Modular monolith + isolated background processing workers.** A single business backend exposes versioned scoped APIs; keep UI/business/data and processing adapter boundaries. A shared domain and permissions model supports Quick Tools, Web/PWA, extension and future native helpers. No mandatory microservices, Kubernetes, multiple native apps, cloud model API, vector DB or custom OCR neural-network training at initiation.

| Layer | Direction / candidate | Required verification before freeze |
|---|---|---|
| UI | React + TypeScript, Vite; Tailwind CSS / suitable accessible primitives | Bangla typography, keyboard, responsive scan/review, shared state; original visual design |
| API and domain | Python + FastAPI, SQLAlchemy/Alembic candidate | API contracts, auth, validation, migrations, bounded uploads, testable domain services |
| DB | PostgreSQL | Transactions, scope enforcement, migrations, verified field history, backup/restore |
| Processing | Python workers, OpenCV/Pillow; Tesseract OCR baseline, evaluated PaddleOCR candidates | Measured crop/OCR accuracy, language layouts, latency, memory and failure paths |
| PDF | PDF.js preview; pypdf/pdf-lib/OCRmyPDF or reviewed alternatives | Format/fidelity/Unicode/rights/security/redaction/archival limits; exact licensed versions |
| Queue | Durable jobs + separate worker; Redis/RQ or suitable reviewed simpler durable queue | Recovery, retries, idempotency, resource limits, minimal data references |
| Storage | Encrypted controlled local/object storage | Key/access model, hashes, preview isolation, retention, signed/short-lived scoped access, backups |
| Browser | Chromium Manifest V3 TypeScript | Permissions, origin/fingerprint, controlled field fill, test targets, privacy boundaries |
| Local device | Optional .NET Windows helper, WIA/TWAIN/eSCL candidates | Specific office OS, scanner driver/device compatibility, signed distribution, narrow permissions |
| Deployment | Docker Compose candidate for managed hub; controlled local/hosted environments | Hardware/OS, network/TLS, backup, access and updates; no unsupported offline promise |
| AI | Deterministic rules; local OCR/ML; optional provider interfaces disabled by default for sensitive docs | Quality, licenses, resource consumption, consent/purpose restrictions, no silent external fallback |

No final database DDL, framework versions, dependency selection, production hosting, or code structure until technical feasibility and architecture acceptance. Open-source project license alone does not settle commercial redistribution; inspect pinned code, weights, transitive dependencies, font and native installer licenses and retain notices/SBOM. Evaluate external model providers separately; no external AI key needed for supported core processing. Local computation remains subject to hardware cost and installed dependencies.

## 11. Non-functional requirements and release quality

| ID | Requirement | Acceptance direction |
|---|---|---|
| NFR-S01 | Server-side access enforcement | Negative auth/scope tests for object, profile, case, jobs, search, export, extension; no cross-scope reads/writes |
| NFR-S02 | Local-first sensitive-data processing | No raw personal data to external AI by default; explicit eligible provider policies; audit network boundaries |
| NFR-S03 | Secure intake and file processing | Allowlist, signature/MIME, size/page/dimension/decompression bounds, quarantine, isolated workers, safe previews; no file execution |
| NFR-S04 | Integrity and privacy | Source hash stable, derivatives linked, log/clipboard controls, encryption at rest and transit as deployment requires; redaction verification |
| NFR-S05 | Secure lifecycle | Least privilege, session/secret management, retention, export/delete, backup/restore, patch/dependency/SBOM and incident plan |
| NFR-Q01 | Extraction correctness | Field-level exact-match/coverage with separate low-quality cases; source review; no unsupported accuracy claims |
| NFR-Q02 | Reliability and recoverability | Bounded queue, background jobs, retry/idempotency, status, interruption recovery; no silent partial completion |
| NFR-Q03 | Performance | Measure local crop/OCR/PDF latency, throughput and resource usage on target hardware; agree targets PH-02 and verify PH-12 |
| NFR-U01 | Accessible bilingual UX | English/Bangla locale and source characters correctly rendered; labels, keyboard/focus, readable contrast, errors and mobile responsiveness |
| NFR-U02 | Task simplicity | Demonstrate clean capture→export, passport→profile and profile→form target in about three meaningful decision stages where safe; necessary review remains |
| NFR-M01 | Maintainability | Named capability boundaries, versioned schemas/templates, typed API/contracts, migration strategy, no duplicated core logic |
| NFR-P01 | Platform/deployment | Actual supported OS/browser/device list, local LAN test, controlled cloud option; user-visible connectivity limitations |
| NFR-C01 | Commercial readiness | License/legal review, tenant isolation, onboarding/entitlement, monitoring/support, authorized processing agreements before public rollout |

Specific performance thresholds, retention periods, security key management, supported document/website coverage and hardware minimums must be determined on evidence in PH-02/03 and operational validation; no invented results or legal-compliance certification.

## 12. MVP and staged product releases

**MVP (planned PH-09 milestone, synthetic/controlled validation):** valid JPEG/PNG/PDF intake; manual + proposed crop/rotate/enhance; source vault, authorized derivatives; local Bengali/English OCR and supported passport MRZ; limited NID and custom generic fields; source review and verified subject; click-to-copy; basic PDF workspace/searchable output/AcroForm; small supported user-invoked browser mappings; basic case checklist and package preparation; scoped auth, permissions, privacy, audit, jobs and backup/restore foundation; bilingual task-first UX. No real-data rollout until PH-12 and PH-13 gates.

**Professional expansion:** richer profiles/groups, configuration/trainer, batch/case automation, document templates, secure customer/request portal, scan and mobile transfer bridges, wider supported document/form variants, sharing/review and lifecycle. Later optional features depend on evidence, user value and consent. Advance features need not block first internal production unless they are required by pilot.

**Commercial expansion:** multi-tenant isolation and self-service onboarding/entitlements (initial data model must be tenancy-aware), approved edition definitions, billing only after pricing/config decisions, operational/security readiness, deploy/update/monitor/support/contract obligations and review. Pricing, payment provider, final brand and publication are unapproved. Public commercial release is not equivalent to every P2 capability being implemented.

### 12.1 Edition direction (entitlements not yet frozen)
- Personal: quick tools, private workspace, local processing and selected document utilities.
- Professional: verified profile, form mapping/autofill, document preparation and customization.
- Business: multi-user cases, collaboration, review, workflow, organization settings and permissions.
- Enterprise: governance, on-premise / controlled deployment options, approved integrations, stronger administration/support as validated.
- Optional authorized cloud AI/processing/storage may incur separate costs. No mandatory per-page external AI charge on supported local baseline.

### 12.2 Explicit non-goals for pilot
Perfect OCR/handwriting or arbitrary document type; all sites/forms/PDF-to-Word fidelity; unsupported signed/protected/XFA edits; real-time issuer database scraping; auto submission/OTP/CAPTCHA; unrestricted autonomous agents; full Office suite; direct scanner driver coverage for all devices; full disconnected multi-device sync; global SaaS from day one; collection of unnecessary personal fields. No real personal data outside authorized protection and retention policy.

## 13. Master delivery roadmap — 15 phases

| Phase | Scope | Exit gate / result |
|---|---|---|
| PH-00 | Research & Discovery | Research baseline and gap analysis delivered with limitations; not a tested implementation |
| PH-01 | Governance & Product Requirements | Owner decisions, stable capability/UX catalogue, scope and requirements accepted |
| PH-02 | Technical Feasibility | Bounded experiments on synthetic documents and owned form fixtures; OCR/crop/MRZ/PDF/browser/hardware/license findings; select working candidates and limits |
| PH-03 | System Architecture & Design | Approved logical/data/API/security/UI/deployment architecture, engine adapter interfaces, risk and release test plan |
| PH-04 | Core Application Foundation | Authorized repo initialization, application structure, DB/migrations, auth/scopes, storage/jobs, UI shell, basic observability; integration acceptance |
| PH-05 | Document Capture & Processing | Validated secure intake, crop/rotation/enhancement, derivative, presets, page/batch controls and QA |
| PH-06 | Document Intelligence | Local OCR, provenance, schema classification/extraction, MRZ, review and searchable text capabilities |
| PH-07 | Universal Profile & Data Management | Verified source fields, profile search, document linking, normalization, duplicate/conflict and lifecycle rules |
| PH-08 | Document Productivity Studio | Supported PDF/image tools, transcription, conversion, print/export, redaction tests and permissible templates as staged |
| PH-09 | Form & Autofill Engine | Approved mapping registry, browser extension on supported fixtures/authorized targets, field-copy fallback, PDF fill and basic case integration; core functional MVP |
| PH-10 | Workflow & Business Automation | Case/checklist/package, configurable forms/templates, collaboration/review, batch jobs, scoped customer request/share portal as prioritized |
| PH-11 | Platform & Device Integration | PWA/mobile handoff, supported scanner/native helper, screen OCR/share/desktop integrations and authorized adapters when validated |
| PH-12 | Production Hardening & QA | Security and privacy review, license/legal readiness, reliability/performance, accessibility, backup/restore, end-to-end release gates |
| PH-13 | Authorized internal pilot / controlled production | M&N or alternative approved pilot; measured actual workflows, resolved blockers, operating/consent/IP approvals and controlled deployment |
| PH-14 | Commercial & public production | Multi-tenant/entitlement/optional billing, onboarding, policy, monitoring and support, deployment/security/operational gates; public launch requires owner authorization |

Phase 05 yields useful test tools; PH-09 is the planned core functional MVP, not automatically safe for customer production; PH-13 is the internal production target and PH-14 commercial rollout. Feature classification P0/P1/P2 and prerequisites may justify controlled resequencing at approval gates. Do not delay essential security to PH-12.

## 14. Feasibility and verification plan (PH-02)

| Spike | Synthetic / authorized verification | Required output |
|---|---|---|
| SP-01 crop/image | A4 passport/card surrounded by whitespace; skew, glare, mixed orientation, multiple/split pages, bad inputs | Crop quality and critical content retention, manual fallback, runtime/memory, source hash |
| SP-02 OCR | Printed Bangla/English mixed-script, variable quality, source spans, unreadable cases | Compare eligible engines/models on field-level exact match, CER/coverage, timing and hardware; raw/normalized evidence |
| SP-03 MRZ/NID | Valid/corrupted synthetic MRZ, ambiguous years, visual conflict, NID front/back layout schema | Deterministic valid/invalid checksum/parse fixtures; conflict behavior and verification requirement |
| SP-04 PDF | Scanned/born-digital/mixed PDF, AcroForm, Unicode rendering, protected/signed/unsupported specimens | Search/copy, fill, page operations, visible output, renderer and library limitations, original hash |
| SP-05 browser | Owned simple and dynamic synthetic forms, wrong-host/subject, changed fields, unsupported controls | Approved visible field mapping and values, zero wrong-origin/wrong-subject writes in regression fixtures, no submit, manual fallback |
| SP-06 device/local hub | Inventory approved target hardware, OS and scanners; local network, HTTPS/mobile capture, compatible driver | Supported profile, import fallback, measured resource needs and local connectivity; optional bridge feasibility |
| SP-07 security/license | file validation bounds, access-denial and derivative/redaction fixtures; candidate software/model/font/license inventory | Risk list, mitigation, exact version/license review questions; no real-data processing |
| SP-08 workflow usability | Synthetic clean capture, profile review and autofill flows, pilot baseline plan | Step counts, failures, review needs and proposed quality/performance targets; eventual real pilot measured after authorization |

Do not create a dataset of actual passport/NID documents without written authorization and proper governance. Synthetic examples distinguish clearly from valid identity evidence. Feasibility results are evidence, not guarantees of production support. PH-03 selects architecture after scope and risks are known.

## 15. Project governance, batch and acceptance protocol

**Roles:** Product Owner decides scope, release and approvals. ChatGPT is Main Architect/reviewer, creates task prompts, consolidates decisions and reviews evidence when supplied. Muse AI implements only assigned batches, documents actual state and stops before advancing. No established direct monitoring or independent agent connection; owner conveys reports/code access/evidence. No work is inferred to be complete solely from an agent narrative.

**Batch format:** SCANER-PH-XX.YY — objective; allowed files/areas; explicit out-of-scope; linked IDs and dependencies; required behavior/acceptance; focused verification; deliverable/evidence; stop rule. Assign one batch at a time. Inspect relevant actual changes and runtime evidence (when available); no unnecessary full audit. Use source-safe synthetic fixtures, meaningful tests and integration checks. Record changed files, migrations/dependencies, commands/results, known limitations, blockers, Git status/commit and screenshots if helpful. Never hide placeholders/non-functional paths as complete. No stack changes, new major dependency, publishing or live data without authorized scope/approval. No secrets/customer data in code, samples/logs or reports.

**Acceptance status:**
- PASS — all assigned acceptance criteria evidenced; no blocking defect.
- PASS WITH LIMITATIONS — explicit, owner-approved bounded limitations do not violate security or essential release requirements; defer work with ID/owner.
- FAIL — corrective focused batch required; no dependent work starts.
- NOT VERIFIED / BLOCKED — missing runtime/access/authorization/evidence; no false PASS.
Only owner-approved acceptance permits the next phase; a written agent report alone is not independent runtime verification. Use risk-based regression and do not perform broad repeat audits unless warranted. Formal change control: record request, impact on C/U/phase IDs, decision/rationale, approved scope, version and tests. Preserve baseline research and decision history. Requirements, technical choices and planned implementation do not count as delivered capabilities.

## 16. Production gates and open decision register

| ID | Open issue | Must be resolved before |
|---|---|---|
| O-01 | Actual Muse project path/repository and owner authorization to initialize; readiness report says none | PH-04 or approved dedicated planning workspace step |
| O-02 | Target office hardware, scanner models, OS, throughput, authorized site/form targets | PH-02/03 |
| O-03 | Supported document schema/layout fixtures, OCR performance/accuracy, table/handwriting limits | PH-02, recheck per phase |
| O-04 | Pinned licenses (libraries, OCR weights/fonts, native SDK/packaging), vulnerability inventory, redistribution obligations | PH-03 and PH-12 |
| O-05 | Exact deployment, auth/key management, storage/queue, local network/TLS, backup restores | PH-03/04 |
| O-06 | Current Bangladesh/applicable jurisdiction privacy/legal obligations, processor terms, retention, consent and data rights | Before real data / PH-12 |
| O-07 | M&N Holidays authorization, pilot purpose/sample rules, IP/ownership and commercial rights | Before real data and PH-13 |
| O-08 | Live destination terms and permission, support registry, target proof; no bypass or autosubmit | Before each live integration |
| O-09 | Actual UX/performance acceptance targets and representative test coverage | PH-02/03, verified PH-12/13 |
| O-10 | Commercial packaging, pricing, billing, support and final brand/trademark/domain | PH-14; owner approval |

Before any real applicant data, require organization authorization, scope, law/retention, secure processing/access, backup/recovery and tested controls appropriate to that deployment. Before public commercial production, verify tenant isolation and compliance, operational support, secure update/patch procedures, license obligations and product messaging. Pilot authorization is not commercial IP permission, and this PRD is not a legal opinion.

## 17. PH-01.04 consolidation acceptance checklist

- [x] DEC-01–DEC-15 owner-approved direction recorded without converting conditional choices into verified implementation.
- [x] All 40 C-IDs retained with priorities, proposed phase placement and evidence criteria.
- [x] All 22 U-IDs retained and mapped to existing capability areas, avoiding duplicated module count.
- [x] 15-phase roadmap, Quick Tools/Workspace, source/verification integrity, form automation, MVP and non-goals documented.
- [x] Unresolved feasibility, licenses, legal, authorization and commercial decisions logged.
- [ ] Product Owner accepts this PRD and any new proposed phase/detail refinements.
- [ ] Main Architect records accepted version and prepares focused PH-02 feasibility batches.
- [ ] No coding or production action inferred from acceptance; Muse waits for explicit assignment.

**Recommended next action:** Review PH-01.03 as a requirements consolidation draft, then accept or correct in PH-01.04. Prepare PH-02 technical feasibility tasks, beginning with target environment inventory and safe synthetic fixture plan. Do not start PH-04 application foundation or real customer processing until the required gates pass.

## 18. Reference records and traceability

- SCANER-Stage-01-Master-Research-Report.md — 19 sections; C01–C40, research sources S1–S13, feasibility plan and original scope/limitations.
- SCANER-Stage-01-Gap-Analysis-and-UX-Addendum.md — U01–U22, sources A1–A7; two modes, task-first UX, specific workflow enhancements.
- SCANER-PH-01.01 readiness report — protocol accepted; no existing Muse project directory/repo/code according to agent report (not independently inspected).
- SCANER-PH-01.02 owner decision table — DEC-01–DEC-15 explicitly approved in project conversation on 24 December 2026.
- Prior master roadmap PH-00 through PH-14 — accepted in project conversation.

The underlying evidence register remains in the research records. Additional acceptance criteria and phase mappings in this document are architectural proposals, not claims of measured outcomes.

**End of document.**

