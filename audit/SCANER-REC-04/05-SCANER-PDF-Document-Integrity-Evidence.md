# SCANER-REC-04 — Deliverable 5: PDF & Document Integrity Evidence

**Mission:** SCANER-REC-04 — Core Workflow Functional Completion & Security Carryover
**Baseline:** `5ae41cb` (REC-03 accepted)
**Branch:** `recovery/REC-04`
**Platform:** Windows 10 Pro 19045, Python 3.12.13, pypdf 5.1.0, reportlab 4.2.5, Pillow 10.4.0
**Scope of this document:** brief §6 — C13–C18, C26–C27.

> **Deliverable list inference.** The brief was truncated mid-§10 at item 5,
> "PDF and document integrity". Items 5–10 follow the REC-03 pattern, as the
> Product Owner directed. This is item 5 under that inference.

---

## 1. What this document is for

§6 asks for redaction to be verified "by checking output pixels, extracted
text, metadata and embedded objects" — not by observing that a job returned
success. Doing that is what produced this document, and it found four defects
rather than confirming one capability.

Every claim below is backed by a named test or a recorded run. Where evidence
could not be obtained, the limit is stated rather than the claim softened.

---

## 2. C18 — Multi-region irreversible raster redaction

### 2.1 State at baseline

C18 stood at **0.50 (P0, weight 5)** with "verify irreversible redaction by
extraction test" outstanding. The REC-03 implementation was inline in
`src/scaner/modules/pdf/router.py`.

### 2.2 Defects found by verifying it

| # | Defect | Severity | Evidence |
|---|---|---|---|
| D1 | **Only page 1 was processed.** `reader.pages[0].images` / `images[0].data`. A ten-page document returned a one-page document. | P0 | `test_every_page_survives_a_redaction` |
| D2 | **Born-digital PDFs could not be redacted at all.** The code required an embedded raster and raised `pdf.redact_unsupported` otherwise. | P0 | Live probe before the fix: `{"status": "failed", "attempts": 3}` |
| D3 | **A signed document would have been silently altered.** The protected/signed gate sat *after* the redact branch had already returned. | P0 | `test_a_signed_document_is_refused_rather_than_silently_altered` |
| D4 | **Deterministic refusals were retried three times** and surfaced as a bare `ApiError` with no reason. | P1 | Same test, `attempts == 1` and `error_code == "pdf.signed"` |

D1 is the serious one. It is not a missed redaction — nine pages of content
left the output while the job reported success. That is data loss presented as
completion, which is worse than a visible failure.

D2 means the capability did not exist for the commonest case anyone needs:
a text PDF.

### 2.3 What was implemented

`src/app/backend/src/scaner/modules/pdf/redaction.py` (new, ~360 lines).
Two paths chosen per page by what the page actually contains:

* **raster** — the page carries an embedded scan. The image is decoded, the
  regions are painted, and the page is rebuilt from the painted raster. The
  original image object is **discarded, not covered**.
* **text** — the page is born-digital. Every text run is extracted with its
  position, any run intersecting a region is **dropped**, and the page is
  re-drawn from the surviving runs alone.
* **mixed** — a searchable PDF carries both. The raster is painted *and* the
  surviving text layer is re-drawn over it, so neither layer is lost.

Either way the output is a new document built from surviving content. Nothing
is layered over anything, so there is no original underneath to recover —
which is the failure mode of every redaction that draws a black box and stops.

**No new dependency was added.** No PDF rasterizer is installed in this
environment (`fitz`, `pymupdf`, `pdf2image`, `pypdfium2` are all absent) and
adding one was not in scope for this batch.

### 2.4 Verification — unit and integration

`src/app/backend/tests/test_rec04_redaction.py` — **27 tests, all passing**.

**Extracted text**
* `test_a_text_pdf_can_be_redacted_and_the_text_is_gone` — the redacted word
  is absent from `pypdf` extraction and content outside the region survives.
* `test_the_redacted_text_is_absent_from_the_raw_bytes` — extraction can miss
  text a grep would find, so the output bytes and every decompressed content
  stream are searched as well.

**Output pixels**
* `test_the_output_pixels_inside_the_region_are_black_and_outside_are_not` —
  the rebuilt page image is read back out of the output and sampled: the pixel
  inside the region is `(0, 0, 0)`, the pixel outside is not.

**Embedded objects**
* `test_the_original_image_object_is_not_carried_into_the_output` — every
  image object in the source is compared against every image object in the
  output; none survives.
* `test_an_undecodable_page_image_is_refused_not_passed_through`.

**Metadata**
* `test_the_output_carries_no_metadata_from_the_source` — a source carrying a
  title, author and subject naming the subject produces an output whose
  metadata contains none of them.

**Page integrity**
* `test_every_page_survives_a_redaction` (D1), plus per-page targeting,
  all-page application, and multiple regions on one page.

**Refusals and disclosure**
* Empty region list, malformed regions, out-of-range page, encrypted
  document, page with several embedded images (disclosed as unsupported
  rather than half-applied), signed document, password-protected document.
* `test_the_report_discloses_the_text_path_fidelity_limit` and
  `test_the_fidelity_disclosure_reaches_the_job_result`.

### 2.5 Verification — against the running application

`audit/SCANER-REC-04/probe_redaction.py`, recorded at
`audit/SCANER-REC-04/evidence/redaction-probe-run.txt`.

This drives the real job API end to end against a live server: import,
submit, wait, confirm the pending output, download, read back. It runs the
exact case that previously returned `status: failed, attempts: 3`.

```
0. authenticated
1. imported native_english.pdf document=e97af6a7-...
   [PASS] source carries extractable text (target='SYNTHETIC')
   [PASS] redaction job completed (status=succeeded, attempts=1)
   [PASS] the report states the redaction is irreversible
   [PASS] the report states the output is rebuilt, not overlaid
   [PASS] every source page is accounted for (1 of 1)
   [PASS] at least one word was removed (1)
   [PASS] the report discloses the output's fidelity to the operator
3. pending=True confirmed document=9ee722ea-...
   [PASS] redacted output downloaded (200)
   [PASS] the downloaded output keeps every page (1 of 1)
   [PASS] the redacted word 'SYNTHETIC' is not extractable from the downloaded output
   [PASS] the redacted word 'SYNTHETIC' is not present in the output bytes at all
   [PASS] the output carries no revealing metadata ({'/Producer': 'pypdf'})
   [PASS] no original embedded image object survives in the output
   [PASS] content outside the region survives (11 words kept)
```

Both safety gates were exercised and recorded: the probe **refuses** without
`--i-understand-this-is-synthetic` (exit 2) and **refuses** a non-loopback
target (exit 2, `--base http://192.168.1.50:8765`).

### 2.6 Disclosed limits — stated, not implied

These are real and an operator must see them before handing over an output.
They are carried in `report["per_page"][n]["fidelity"]` and, since this batch,
**published through the job result** so the UI can show them.

1. **The text path is content-faithful, not typography-faithful.** Surviving
   text is re-drawn in a standard font at its recorded position. Original
   fonts, exact glyph spacing, vector artwork, colour and annotations are not
   carried into the output. An operator who believes they are getting a
   pixel-faithful document is being misled about which document they are
   handing over, so the report says so for every page.
2. **Word positions are approximate.** pypdf has no word API; positions come
   from text-run origins and the advance width is estimated. The overlap
   threshold is deliberately low (5% of the word's area) so a word at the edge
   of a region is **removed rather than clipped** — leaving a fragment of a
   name behind is worse than removing a neighbouring character.
3. **A page with more than one embedded image is refused,** not half-redacted.
   The raster path rebuilds a single page image, so such a page would lose
   content.
4. **Pixel evidence covers the raster path only.** No PDF rasterizer is
   installed, so the vector black mark drawn on the text path is not sampled
   as pixels. The text path is instead verified by extraction, raw-byte
   search and content-stream search, which is stronger evidence for the
   question that matters (is the text recoverable) and weaker for the question
   of visual appearance.
5. **Complex-script shaping in the text path depends on the embedded font,**
   which this path does not preserve. For Bangla documents the raster path is
   correct. See §3.

### 2.7 Status

**C18: 0.50 → 1.00** for "multi-region irreversible raster redaction".
Annotation and watermark remain P1 and out of this batch, as recorded at
baseline.

---

## 3. C14 — Searchable PDF and Bangla extraction

### 3.1 State at baseline

C14 stood at **0.50 (P0, weight 5)**: "Complete Bangla shaping fidelity;
verify search/copy round-trip".

### 3.2 Defects found by verifying it

| # | Defect | Severity | Evidence |
|---|---|---|---|
| D5 | **Duplicate-layer prevention keyed on a character count.** The guard skipped a page only when `content_kind == "native_text"`. A scanned page that had already been made searchable classifies as `mixed`, so a second run stacked a second invisible layer: every word then extracted and copied twice, and a search matched the same position twice. | P1 | `test_running_searchable_twice_does_not_stack_a_second_layer` |
| D6 | **With no complex-script font available the layer was written in Helvetica,** which turns every Bangla glyph into U+25A0. The document was then marked searchable while its text layer contained nothing but boxes — search and copy both return rubbish and nothing says so. | P1 | `test_bangla_ocr_text_is_refused_when_no_font_can_be_loaded` |
| D7 | **A non-PDF source raised a bare `PdfStreamError`,** retried three times, and the operator was shown `error_code: "PdfStreamError"`. | P2 | `test_a_non_pdf_source_is_refused_with_a_usable_reason` |

### 3.3 Bangla conjuncts — the evidence §6 asks for

> "Test Bengali conjuncts using actual rendering, search, copy and
> extraction evidence."

Not a source-level assertion. A text layer was rendered with the real font
and read back:

| Input | Extracted | Searchable |
|---|---|---|
| বাংলাদেশ | বাংলাদেশ | yes |
| ক্ষ (conjunct ka+virama+ssa) | ক্ষ | yes |
| ঢাকা | ঢাকা | yes |
| পাসপোর্ট | পাসপোর্ট | yes |
| DHAKA | DHAKA | yes |

No U+25A0 in the output. The conjunct is findable on its own, not only
inside the longer word it was drawn in.

Fonts available on this machine, in preference order: `Nirmala.ttf`,
`NirmalaS.ttf`, `NirmalaB.ttf` (`C:\Windows\Fonts`), then the user-installed
`NotoSansBengali-*.ttf` family — 38 candidates, all resolving. The REC-02
fix to `_bengali_font_candidates` (F-PDF-001, the searchable-PDF member of
the same Linux-absolute-path defect class as F-OCR-001) holds on Windows.

Evidence: `test_bengali_conjuncts_survive_extraction_and_copy`,
`test_a_bengali_capable_font_is_found_on_this_machine`.

`test_helvetica_turns_bangla_into_placeholder_boxes` pins the failure the
guard prevents, so that if reportlab ever starts rendering Bangla in a
standard font the guard is reconsidered rather than quietly becoming dead
weight.

### 3.4 Per-page mapping and duplicate-layer prevention

`_has_invisible_text_layer(page)` now looks at the page itself — a `3 Tr`
text rendering mode operator in its content stream — instead of inferring
from a character count. Three cases are pinned: a page with an invisible
layer is detected, ordinary visible text is **not** mistaken for one, and an
empty page is not reported as layered.

The searchable operation now reports a skip with its reason
(`page_already_has_native_text`, `page_already_has_an_ocr_text_layer`)
rather than passing a no-op off as work done.

**Verified round-trip, through the real operations** (import a synthetic
scan → OCR → `image_to_pdf` → `searchable` → confirm → download → read
back): the output extracts text, the layer is invisible (so it will not
print over the scan), the page count is preserved, and the result names the
OCR result it was built from. Running `searchable` again on that output is
skipped as a duplicate, and each word still appears exactly once in the
extracted text.

Evidence: `test_a_scanned_page_gets_a_text_layer_and_becomes_searchable`,
`test_a_native_text_page_is_skipped_rather_than_double_layered`,
`test_running_searchable_twice_does_not_stack_a_second_layer`.

### 3.5 Disclosed limits

1. **One page per job.** The searchable operation takes a `page_index` and
   maps one page's OCR to one page. A multi-page scan needs one job per
   page. This is correct mapping, not a defect, but it is a usability limit
   worth stating: there is no "make this whole document searchable" call.
2. **Shaping fidelity depends on the loaded font.** The text layer is
   invisible, so visual shaping of the *scan* is untouched; what is verified
   here is that the Unicode round-trips through extraction, copy and search.
   Glyph-level shaping of the invisible layer is not visible to a reader and
   is not claimed.
3. **OCR accuracy itself is not a C14 claim.** This section verifies that
   whatever OCR produced reaches the text layer intact. Extraction accuracy
   against fixture ground truth belongs to §5 and the OCR quality report.

### 3.6 Status

**C14: 0.50 → 1.00** for searchable PDF across native, scanned and mixed
pages, per-page OCR mapping, duplicate-layer prevention, and Bangla Unicode
extraction with complex-script evidence.

---

## 4. Reliability defect corrected during execution

§7 permits correcting "any critical reliability issue discovered during
current execution". D4 above is one.

`src/scaner/modules/jobs/worker.py` retried **every** exception up to
`max_attempts`. A 4xx refusal is the handler's considered answer about that
input: retrying cannot change the outcome. The effect was that every rejected
document burned three attempts, and the operator was shown `error_code:
"ApiError"` with no reason at all.

The worker now distinguishes a deterministic refusal (`ApiError` with a 4xx
status) from a transient fault: the former fails immediately and records the
real code (`pdf.signed`, `pdf.protected`, `redact.no_regions`), the latter
still retries. The job event records `retryable` either way.

Evidence: `test_a_signed_document_is_refused_rather_than_silently_altered`
asserts `attempts == 1` and `error_code == "pdf.signed"`.

---

## 5. Disclosure carried to the operator

A disclosure the API strips out is not a disclosure. `job_result_view` in
`modules/jobs/router.py` filtered the job result to an allow-list of
top-level keys, which dropped the entire redaction report — so an operator
deciding whether an output was safe to hand over could not see that its
typography had been rebuilt.

The allow-list now publishes the `redaction` block, and the block is itself
filtered by a second allow-list (`BLOCK_KEYS`) so that a later change to the
report cannot quietly start publishing something else. Both behaviours are
pinned: `test_the_fidelity_disclosure_reaches_the_job_result` and
`test_the_published_block_is_itself_filtered`.
