# SCANER — Core Workflow Functional Completion Matrix

**Mission:** SCANER-REC-04 — Core Workflow Functional Completion & Security Carryover
**Deliverable:** 3 of 9
**Branch:** `recovery/REC-04`
**Baseline:** `5ae41cb` (REC-03, accepted)
**Date:** 2027-01-01

---

## 1. What this document is, and what it is not

This matrix traces one thing: whether a document can travel the whole way from
a capture to a filled output, with the identity it carries staying honest at
every step. It is organised by workflow step rather than by capability ID,
because that is the question the brief asks — a batch can raise eleven
capability scores and still leave the chain broken at one joint, and the chain
is what the product is.

Each step records the capabilities it rests on, whether it works, and the
evidence. "Works" here means it was observed working, not that the code reads
as if it should. Where the only evidence is a test and not a run against the
application, the row says so; where a step works but with a limitation that
matters, the limitation is in the row rather than in a footnote.

The authoritative per-capability scores are in deliverable 6,
`06-SCANER-Master-Capability-Matrix-v4.csv`. Where this document and that CSV
appear to disagree, the CSV is authoritative and the disagreement is a defect
in this document.

**Verification tiers**, used as in REC-02 and REC-03:

| Tier | Meaning |
|---|---|
| R | Observed running against the application on this machine |
| T | Verified by automated test, not by a run against the application |
| S | Verified at source level only |
| N | Not verified (deferred capability) |
| B | Blocked |

---

## 2. The chain, step by step

### Step 1 — A page gets in

| | |
|---|---|
| **Capabilities** | C01 Universal intake, C03 multi-document and multi-page |
| **State** | Works |
| **Tier** | R |

A page reaches the workspace from disk, from the scan studio, from the
clipboard, and from a paired phone. The original is stored immutably and its
SHA-256 is recorded at import.

Three defects in this step were found and fixed this batch, all of the same
shape — **loss presented as success**:

- The mobile intake route **could never have worked**. The capture page posted
  to `/api/v1/mobile/upload/<token>`; the route is `/api/v1/mobile/upload` with
  the token in an `x-scaner-pairing` header. Every capture answered 404, and
  because the page never checked `response.ok`, it reported "Uploaded to review
  queue: **undefined**". (F-MOB-001)
- A `multiple` file input sent only `files[0]`, and the clipboard handler
  imported only the first pasted image. The rest were dropped without a word.
  (F-MOB-009)
- The capture page **approved its own pairing**: `pair()` called the confirm
  endpoint one line after telling the operator to confirm on the desktop. The
  backend's human-approval gate was real, and was being satisfied by code
  rather than by a person, on every transfer. (F-MOB-002)

The third is the one worth dwelling on. The gate existed, the refusal existed,
a test of the refusal would have passed — and no human had ever approved a
transfer. A guard that something else satisfies automatically is not a guard,
and this is the class of defect that source review and a green suite both miss.

**Evidence:** `tests/test_rec04_intake.py`, 10 passed. The token-in-path route
is proven absent rather than merely unused; an unconfirmed pairing is refused
with 403 `mobile.not_confirmed`; a revoked pairing is refused; three pages
arrive as three distinct documents; a capture lands as `incoming_unreviewed`
with `metadata.review_status == "pending"`; originals come back byte-identical
with a matching SHA-256 on a version-specific download.
`evidence/core-workflow-run.txt` step 1 imports the passport fixture against
the running application and verifies the stored bytes are byte-identical.

**Limitation:** in this single-page build the approving operator and the
capturing phone are the same browser, so the approval separation is procedural.
The backend enforces it per pairing; the device does not.

---

### Step 2 — The page is made usable

| | |
|---|---|
| **Capabilities** | C02 scan studio, C04 capture quality control |
| **State** | Works |
| **Tier** | R |

Deskew, crop, perspective correction and quality assessment. Correction writes
a **derivative version**; the original is never modified. Re-verified by
re-reading the original's hash after correction.

One defect fixed: the clipping warning required a detected quad, so a document
clipped badly enough that **detection itself failed** — the worse case —
received only "no document detected, draw the corners manually". That reads as
"the software could not find it", not "part of your document is not in the
picture", and manual corners cannot recover content that was never captured.
(F-SCAN-007)

**Evidence:** `tests/test_rec04_scan_quality.py`, 30 passed — each of the ten
difficult fixtures' warning set asserted, with the required and the forbidden
warnings both named. The negatives carry the weight: a well-framed document is
**not** called clipped, and an image with no document in it is **not** called
clipped. `evidence/core-workflow-run.txt` step 2 corrects the fixture against
the running application and re-verifies the original's hash.

---

### Step 3 — Text is read

| | |
|---|---|
| **Capabilities** | C07 OCR orchestrator |
| **State** | Works, with a measured weakness |
| **Tier** | R |

Tesseract 5.4.0.20240606, `ben+eng`, run on the **corrected** version rather
than the original, with per-word confidence and coordinates retained.

Measured against fixture ground truth (deliverable 4):

| Language | Mean similarity |
|---|---|
| English | 1.000 |
| Mixed | 0.986 |
| **Bangla** | **0.670** |

Bangla is materially weaker and is recorded as an open finding (F-OCR-008,
batch REC-10) rather than smoothed over. It is an engine limitation, not a
pipeline defect, and it is reachable through the C40 engine interface that
this batch completed. What keeps it from becoming a correctness problem is
that weak reads are left unresolved rather than guessed: the measured
resolved-but-wrong count is **zero**.

**Evidence:** `evidence/extraction-measurement.txt` and
`extraction-measurement.json`; `evidence/core-workflow-run.txt` step 3, 36
words at mean confidence 91.6 with the ground-truth values present in the
output.

---

### Step 4 — Fields are proposed

| | |
|---|---|
| **Capabilities** | C09 classification, C10 schema registry, C11 MRZ, C21 reconciliation, C23 validation |
| **State** | Works |
| **Tier** | R |

Candidates carry coordinates and are bound to the version they came from.
Nothing here is verified; everything is a candidate.

Four defects fixed, every one of them a case of **a guess presented as a
fact**:

- `03/04/1990` resolved to 3 April and was marked **valid**. Only two-digit
  years were checked for ambiguity. The parse order happens to be right for
  most Bangladeshi documents — which is exactly what makes it dangerous on a
  date of birth feeding a visa application. Now both readings are parsed and,
  where they differ, the field abstains with both offered. (F-OCR-003)
- Bengali digits were rewritten to ASCII in free text, so an address reading
  `বাড়ি ১২` was **stored** as `বাড়ি 12` and reported verified. The system
  rewrote the document's content. Folding now applies to identifier, number
  and date fields only, and each schema field declares the normalisation it
  actually performs. (F-OCR-004)
- The MRZ name field was not terminated at its filler run, as ICAO 9303
  requires. OCR read a trailing `<<<<` as `CEECEEEECCC`, so `given_names`
  parsed as `'ARIF            CEECEEEECCC'` and **every clean passport looked
  like a visual/MRZ conflict**. (F-OCR-005)
- Visual and MRZ values were compared as raw strings, so "Male" against MRZ
  `M`, and "Bangladeshi" against `BGD`, were conflicts on every document. The
  reconciliation the PRD requires was not happening at all. (F-OCR-006)

The last two compounded: together they made the resolver abstain on four
fields of a perfectly clean passport. The behaviour was *safe* — it abstained
rather than guessed — which is precisely why it survived three batches without
being noticed. Safe and absent look identical from outside.

**Evidence:** `tests/test_rec04_extraction.py`, 38 passed, including five
cases that **must still conflict** after the equivalence tables were added
(among them the OCR `O`-for-zero confusion) and a test that a failed checksum
still abstains on everything.

Measured effect across the fixtures: resolved-but-wrong **3 → 0**, required
abstentions **1/7 → 7/7**, correct fields **20/78 → 51/78 (65.4%)**.

---

### Step 5 — A human verifies

| | |
|---|---|
| **Capabilities** | C19 subject manager, C20 verified field registry |
| **State** | Works |
| **Tier** | R, with the human simulated |
| **Qualification** | **The human review step in the recorded run is simulated, not performed by a person.** |

`candidate` → `resolved` → `human_verified` are three distinct states (DEC-09).
Nothing reaches `human_verified` without an explicit confirmation carrying the
reviewer's identity; `human_verified` is never set by the extraction path under
any input.

The recorded run drives this step through the API as a reviewer would, and the
evidence file labels it **SIMULATED** on its own line rather than in a
footnote, because a reader skimming for "verified" must not be able to miss it.
A person clicking the same buttons is listed as an outstanding item in
deliverable 8.

**Evidence:** `evidence/core-workflow-run.txt` step 5 — 6 fields
simulated-verified, 2 left unverified as uncertain. The resolver's refusal to
self-verify is covered by `test_human_verified_is_never_set_by_extraction`.

---

### Step 6 — The verified identity becomes reusable

| | |
|---|---|
| **Capabilities** | C19, C20, C24 expiry and lifecycle |
| **State** | Works |
| **Tier** | R |

This is the joint the brief's §3 asks about, and the one most likely to be
faked by a batch chasing a percentage: a profile that *exists* is easy, a
profile **built from the reviewed identity result** is the actual requirement.

The run builds it through `/profiles/from-identity` and then checks that the
reviewed values arrived **unchanged**, field by field: `date_of_birth`,
`expiry_date`, `given_names`, `nationality`, `sex`, `surname`. It is linked to
the source document. Eligibility is 6 of 7 — the unverified field is correctly
excluded — and one document-scoped field becomes reusable only after an
explicit current-document selection.

**Evidence:** `evidence/core-workflow-run.txt` step 6.

---

### Step 7 — Documents come out

| | |
|---|---|
| **Capabilities** | C13 PDF workspace, C14 searchable PDF, C16 conversion, C18 redaction |
| **State** | Works |
| **Tier** | R |

Covered in full by deliverable 5. In summary, six defects were fixed here, and
the three in redaction were each a case of the output not matching what the job
said about it:

- Only **page 1** was processed. A ten-page document came back as one page,
  reported as success.
- A **born-digital PDF could not be redacted at all** — the commonest thing
  anyone needs to redact. The job failed, three times, per attempt.
- A **signed document would have been altered silently**: the signed/protected
  gate sat after the redaction branch had already returned. Redaction exists to
  change the bytes, so it is the operation most certain to invalidate a
  signature.

And in searchable PDF: an already-searchable page got a **second** invisible
text layer; a Bangla layer with no complex-script font available was written in
Helvetica, turning every glyph into `■` while the document was still **marked
searchable**; and a non-PDF source raised a bare `PdfStreamError`, retried
three times.

**Evidence:** `tests/test_rec04_redaction.py` 27 passed,
`tests/test_rec04_searchable.py` 12 passed with no skips,
`evidence/redaction-probe-run.txt` 13/13 against the running application —
verified by extracted text, raw bytes, decompressed content streams, output
pixels, embedded image objects and page count, not by the job status.

---

### Step 8 — A form gets filled

| | |
|---|---|
| **Capabilities** | C26 form mapping, C27 PDF form filling |
| **State** | Works |
| **Tier** | R |

Only `human_verified` fields are proposed. The filled value is **read back out
of the produced PDF** and compared, rather than trusted because the write
returned 200.

The §9 field-level boundaries hold: password, OTP, CAPTCHA, signature, consent
and legally binding declaration fields are never proposed. A `/Sig` field type
is refused on its type, not on its name. Ordinary fields are not swept up by
over-broad matching — a field called `notesignature` is not treated as a
signature — and no code path in the application submits a form.

**Evidence:** `evidence/core-workflow-run.txt` step 8 — `date_of_birth` read
back and matching ground truth, `full_name` reported missing and left empty,
notes blocked, consent unset, an ordinary choice field proposed: proposed 2,
blocked 1, missing 1. `tests/test_rec04_observability.py` parametrises
`SENSITIVE_FIELDS` per named class and scans the source for `.submit(`,
`requestSubmit(` and `form.submit`.

---

### Step 9 — The chain can be undone

| | |
|---|---|
| **Capabilities** | C24 lifecycle, C31 vault, C34 retention |
| **State** | Works |
| **Tier** | R |

Superseding the source document revokes the eligibility derived from it;
revoked fields stop being proposed. Archiving a profile revokes all its fields
**while destroying none**, and an archived profile proposes nothing.

This step matters more than its size suggests: reuse is only safe if it can be
withdrawn, and a system that proposes a field from a document that has been
superseded is filling forms from a document the operator has replaced.

**Evidence:** `evidence/core-workflow-run.txt` step 9 — 1 document-scoped field
revoked on supersede, then all 7 revoked on archive with none destroyed.

---

## 3. Where the chain is still broken

| Step | Gap | Capability | Batch |
|---|---|---|---|
| Browser autofill | The whole leg is absent: the native host cannot authenticate, the inline preview does not satisfy the backend schema, two actions are unrouted, and the registration points at a placeholder manifest. | C25 | REC-05 |
| Desktop insertion | The companion crashes on every insertion attempt, its password guard is inert, its `ValuePattern` insertion is dead code, and it bypasses the shared eligibility engine. | C25 | REC-06 |
| System-wide quick insert | Not started. Not to be marked implemented before its batch. | C41 | REC-07 |
| Table reconstruction | Layout analysis does not reconstruct tables. | C08 | REC-07 |

These four are where the nine open P0 findings live. §9 of the brief excludes
REC-05 and REC-06 from this batch, so they are untouched by design, not by
omission.

**The chain as it stands is complete from capture to filled PDF output, and
absent from verified field to any application outside SCANER.** A reader should
take the completion figures in deliverable 6 with that sentence attached: the
document-processing core works, and the autofill surface that the product's
positioning rests on does not exist yet.

---

## 4. Summary

| | Count |
|---|---|
| Workflow steps traced | 9 |
| Working, observed against the running application | 9 |
| Working with a stated qualification | 1 (step 5, human review simulated) |
| Defects found and fixed in the chain steps above | 14 |
| Further defects fixed this batch outside the chain steps | 3 (job retry, result disclosure, startup fail-closed) |
| Legs of the chain still absent | 2 (browser autofill, desktop insertion) |

Every defect listed in this document was observed before it was claimed, and
each fix was verified against the thing it produced — the output bytes, the
extracted text, the read-back field — rather than against the status the
operation returned. Four of the eighteen findings this batch raised were
defects in code written earlier in this same batch, found because the tests
were written to try to break the fix rather than to confirm it.

How that reconciles with the register, which counts findings rather than
defects: the batch raised **18 new findings**, of which **16 were fixed in the
same batch** and 2 are disclosed limitations recorded rather than fixed
(F-PDF-008, F-OCR-008). Separately, **9 pre-existing findings were closed**,
three of them P0. Of the 14 defects listed in the chain steps above, 12 are
among this batch's new findings and 2 — F-MOB-001 and F-MOB-002 — were already
on the register from earlier batches.
