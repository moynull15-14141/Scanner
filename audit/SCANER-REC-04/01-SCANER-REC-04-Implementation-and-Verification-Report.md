# SCANER — REC-04 Implementation and Verification Report

**Mission:** SCANER-REC-04 — Core Workflow Functional Completion & Security Carryover
**Deliverable:** 1 of 9
**Branch:** `recovery/REC-04`
**Baseline:** `5ae41cb` (REC-03, accepted)
**Date:** 2027-01-01
**Verdict:** NO-GO for release; CONDITIONAL GO for supervised internal pilot of the document-processing core

---

## 1. What was asked, and what this batch did

The brief closes with the sentence that governed every decision in it:

> The objective is a genuinely functional and trustworthy document-processing
> core, not a higher completion percentage obtained through permissive tests.

So the method was: for each capability, exercise the thing against what it
**produces** — the output bytes, the extracted text, the read-back field, the
page count, the pixels — rather than against the status the operation returns.
That method is the reason this batch raised eighteen new findings in code that
had already passed two rounds of audit and a green test suite. Sixteen were
fixed in the same batch, five of them P0; two are limitations recorded rather
than fixed. Nine further findings already on the register were closed, three of
them P0.

Four of the defects fixed were in code written earlier in this same batch,
found because the tests were written to try to break the fix rather than to
confirm it.

---

## 2. Commits

Eight commits on `recovery/REC-04`, baseline `5ae41cb`:

| Commit | Scope |
|---|---|
| `6903b7f` | Entry gate: backup metadata, credential lifecycle, MFA replay, test isolation |
| `bd8a01f` | Entry gate: the register regression, and the recovery drill's own defects |
| `c2796d1` | §3 — close the chain from reviewed identity to reusable profile |
| `9aecbbb` | §6 — redaction and searchable PDF, verified against the output |
| `ac8b913` | §4, §7 — mobile intake, processing metrics, dependency inventory |
| `79d7671` | §5 — extraction measured against ground truth, four defects fixed |
| `d61e901` | §4 — tell the operator when the page is outside the frame |
| `c622715` | §8 — two guards that something else was satisfying |

Carryover corrections and functional completion are in separate coherent
commits, as §10 requires.

---

## 3. Results

### Implementation (deliverable 6)

| | REC-03 | REC-04 |
|---|---|---|
| Overall | 130.5/180 = 72.5% | **143.0/180 = 79.4%** |
| Core MVP | 120.0/145 = 82.8% | **132.5/145 = 91.4%** |

Capabilities whose score rose: **C01, C14, C18, C37, C40**. C31 was already at
1.00 and a P0 was found and fixed in it without the score moving — the
generator reports "changed", "raised" and "already at 1.00" as three separate
lists, because reporting the first as the second overstates the batch.

### Verification evidence (deliverable 8)

| | REC-03 | REC-04 |
|---|---|---|
| Overall, runtime-only | 38.9% | **58.3%** |
| Overall, runtime or test | 76.7% | **85.0%** |
| Core MVP, runtime-only | 48.3% | **72.4%** |
| Core MVP, runtime or test | 82.8% | **93.1%** |

Source-only evidence fell from 21 weight to 6.

### Register (deliverable 7)

99 findings; 60 resolved cumulatively; **39 open, nine of them P0**; 18 new
this batch.

### Suite

**289 passed**, twice, plus every module passing selected on its own in both
orders. 48 → 93 → 289 across REC-02, REC-03 and REC-04. No test was deleted,
skipped or weakened; three skips were removed by fixing the product.

---

## 4. The findings, by what they have in common

Grouping them by defect shape is more useful than grouping them by module,
because the shapes repeat across modules and that is the finding behind the
findings.

Eighteen new findings plus the nine pre-existing ones closed. The sixteen
defects fixed are grouped below with the two pre-existing frontend defects they
belong beside; the two recorded limitations are in §6.

### 4.1 Loss presented as success (5)

The operation reported completion and silently discarded content.

- **Redaction processed only page 1.** A ten-page document came back as one
  page, status `succeeded`. (F-PDF-002, **P0**)
- **Mobile intake could never have worked.** The frontend posted to a route
  that does not exist, got 404 on every capture, never checked the response,
  and reported "Uploaded to review queue: **undefined**". (F-MOB-001, **P0**)
- **Multi-file and multi-image intake dropped everything but the first.**
  (F-MOB-009)
- **A clipped document was not told it was clipped** when detection failed —
  the worse case got the weaker message. (F-SCAN-007)
- **The job-result allow-list stripped the fidelity disclosure** an operator
  needs to judge whether an output is safe to hand over. (F-EVID-002)

### 4.2 A guess presented as a fact (4)

- **`03/04/1990` resolved to 3 April and was marked valid.** Right for most
  Bangladeshi documents, which is what makes it dangerous on a date of birth
  feeding a visa application. (F-OCR-003, **P0**)
- **Bengali digits rewritten to ASCII in free text** — `বাড়ি ১২` stored as
  `বাড়ি 12` and reported verified. The system rewrote the document.
  (F-OCR-004)
- **A Bangla text layer written in Helvetica**, turning every glyph into `■`
  while the document was still marked searchable. (F-PDF-006)
- **A schema field with no candidate was omitted**, so "not found" and "not
  applicable" were indistinguishable. (F-OCR-007)

### 4.3 A guard something else satisfies (2) — the most serious shape

Both guards exist. Both refuse correctly. Both would pass a test of
themselves. Neither was ever reached.

- **The capture page approved its own pairing.** `pair()` called confirm one
  line after telling the operator to confirm on the desktop. For three
  batches, no human had approved a single mobile transfer. (F-MOB-002, **P0**)
- **The launcher granted itself permission to store data unencrypted.**
  `env.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")` on every
  non-production start. Starting SCANER with no key produced a running
  server, HTTP 200, and a database beginning `SQLite format 3`. For a product
  whose central promise is encryption at rest, the ordinary way to start it
  produced a plaintext workspace and said nothing. (F-SEC-010, **P0**)

Neither source review of the guard nor a green suite surfaces this class.
Only asking "who actually performs this step?" and then exercising the path a
person really uses does. Both were found because §8 named the path —
"the default application startup path" — rather than the behaviour.

### 4.4 Safe behaviour hiding an absent capability (2)

- **Visual/MRZ reconciliation compared raw strings**, so "Male" vs `M` and
  "Bangladeshi" vs `BGD` were conflicts on every document. The reconciliation
  the PRD requires was not happening at all. (F-OCR-006)
- **The MRZ name field was not terminated at its filler run**, so OCR noise
  after the filler stayed in the name and **every clean passport looked like a
  conflict**. (F-OCR-005)

Together these made the resolver abstain on four fields of a perfectly clean
passport. The behaviour was *safe* — it abstained rather than guessed — which
is exactly why it survived three batches. Safe and absent look identical from
outside, and only measurement against ground truth tells them apart. Before:
20/78 correct, 3 wrong, 1/7 required abstentions. After: **51/78 correct, 0
wrong, 7/7**.

### 4.5 A capability that did not exist for the common case (2)

- **A born-digital PDF could not be redacted at all** — the commonest thing
  anyone needs to redact. (F-PDF-003, **P0**)
- **A signed document would have been altered silently**: the signed gate sat
  after the redaction branch returned. Redaction exists to change the bytes,
  so it is the operation most certain to invalidate a signature. (F-PDF-004,
  **P0**)

### 4.6 Unactionable failure (3)

- **Every job failure was retried three times and reported as `ApiError`**, so
  a deterministic refusal burned three attempts and told the operator nothing.
  (F-UX-006) *(This corrected an assertion I had made earlier in the batch
  that a 422 prevented retry. It did not; the worker retried everything.)*
- **A non-PDF source raised a bare `PdfStreamError`**, retried three times.
  (F-PDF-007)
- **An already-searchable page got a second invisible text layer**, so every
  word extracted twice and search matched the same position twice. (F-PDF-005)

---

## 5. Verification performed

Twelve of §8's thirteen mandatory items were done; the thirteenth is blocked.
Deliverable 8 is the full account. In brief:

| Check | Result |
|---|---|
| Backend suite, isolated | **289 passed** |
| Backend suite, repeated | **289 passed** again |
| Backend suite, independently selected | every module passes alone, forward and reverse |
| Frontend typecheck / build | clean; 46 modules; and the built UI is **actually served** by the backend |
| Fresh encrypted migration | 35 tables, cipher 4.22.0 |
| **Existing-data upgrade** | **10/10**, on populated encrypted data, via the project's own downgrade |
| Live core workflow | **10/10** |
| Backup / restore / key recovery | **10/10**, six credential classes all refused |
| Fail-closed, default startup path | **verified — and it was failing open** |
| Redaction, live | **13/13** against output bytes, pixels, streams, page counts |
| OCR accuracy vs ground truth | English 1.000, mixed 0.986, **Bangla 0.670** |
| Extraction vs ground truth | 51/78 correct, **0 wrong**, 7/7 abstentions |
| **Manual UI checks** | **BLOCKED** |

Every verification script refuses to run without
`--i-understand-this-is-synthetic` (exit 2) and refuses a non-loopback target
(exit 2). Both refusals are recorded in the evidence files, because a safety
rail nobody demonstrated is a safety rail nobody has.

---

## 6. Limitations — read these with the percentages

1. **Manual user-facing verification is blocked.** No browser automation is
   installed; installing it is an environment change needing the owner's
   approval, which was not sought while they were unavailable. Nobody has
   clicked through the interface. Three of this batch's findings were frontend
   defects found by reading the frontend against the backend contract — a
   weaker method than using the product. Assume more of that class remains.
2. **The human review step in the recorded workflow is SIMULATED.** Driven
   through the API as a reviewer would; labelled on its own line in the
   evidence file.
3. **Bangla OCR is 0.670** against 1.000 for English. Open, F-OCR-008, REC-10.
   Weak reads abstain rather than guess, so resolved-but-wrong is zero.
4. **A page with several embedded images cannot be redacted** — refused, never
   half-applied. No rasterizer installed. Open, F-PDF-008, REC-09.
5. **Mobile pairing approval is procedural** in this single-page build: the
   approving operator and the capturing phone are the same browser.
6. **One machine only.** Nothing here speaks to other Windows versions or to
   office hardware under load.
7. **Nine open P0 findings**, all in REC-05/REC-06/C41 work this brief
   excludes.

---

## 7. Two corrections to my own work in this batch

Recorded because a report that only corrects the product is not an audit.

- **A coverage definition that could not reproduce its own baseline.** My
  first metric weighted tier T at 0.5 over a denominator excluding tier N,
  giving REC-03 as 41.4% and 61.5% — plausible figures that silently redefined
  the metric mid-programme. The brief states 38.9% and 76.7%. The definition
  was replaced with the one that reproduces them exactly, and the REC-03 column
  is recomputed from the same rows on every run.
- **Two findings recorded against the wrong IDs.** F-PDF-001 (the REC-02
  Bengali font glob, already resolved) had the redaction evidence attached, and
  F-OCR-002 (OCR timeout and concurrency, REC-10) had the Bangla
  searchable-PDF evidence. Both would have put a true statement beside the
  wrong finding. Caught by cross-checking every cited ID against the register.
  F-OCR-002 remains open.

Also: my earlier inference of **ten** deliverables, made when the brief arrived
truncated, is superseded by the complete brief's **nine**. "Production
Readiness Gates" and "Remaining Blockers" are one document.

---

## 8. Governance

- **The register regression is fixed and cannot recur silently.**
  `gen_register_v3.py`'s blanket `else` had reverted twenty findings REC-02
  resolved, five of them P0, with no regression demonstrated. `gen_register_v4.
  py` has no fall-through that can change a status, and **asserts** the
  carry-forward on every run: `carry-forward assertion passed: no earlier
  resolution was reverted (35 carried)`. A `CONFIRMED` entry additionally
  asserts the finding was genuinely resolved earlier, guarding the opposite
  error.
- **All 81 prior finding IDs and both prior status columns are preserved**;
  new findings continue each prefix's sequence. A rediscovered defect
  (F-MOB-008) was folded into the existing F-MOB-001 rather than carried as a
  duplicate.
- **All 41 capability IDs preserved.** Capabilities not advanced each carry
  the reason they were not advanced, so an unadvanced capability can be told
  from a forgotten one.
- **C41 is not marked implemented.**
- **Implementation and verification denominators are consistent** with REC-03
  and reproduce its published figures.

---

## 9. Scope boundaries observed

No REC-05 extension or REC-06 companion work. No visa portal interaction. No
real customer or identity records — synthetic fixtures only. No unauthorized
installation; the one install that would have unblocked G8 was **not** made,
and the item was recorded as blocked instead. No owner data deleted; every
scratch directory was created by the run that deleted it and carried an
ownership marker validated before removal. Local-first processing, encrypted
storage, shared eligibility services and explicit user confirmation preserved —
and two of the latter were repaired this batch. No password, OTP, CAPTCHA,
signature, consent or binding-declaration field is ever autofilled; no code
path submits a form. DEC-14 remains an independent external release gate.

**One boundary was crossed on the owner's explicit instruction**: §9 forbids a
repository push. The owner, going away for the night, instructed me to commit
and push to their public repository so the work could be cloned at the office.
I raised that these deliverables publish a register of open P0 findings for a
product handling identity documents; they confirmed the repository is public
and told me to push. That is their decision as owner. It is recorded here and
in deliverable 9, once each.

---

## 10. Recommendation

**Accept REC-04 with the limitations in §6.** The document-processing core is
functional and has been verified against what it produces. Before REC-05
begins, resolve G8 — approve a browser-automation install, or have a person
drive the interface and record what they find. Building the autofill leg while
nobody has used the application it extends would put it on an unexamined
foundation.

REC-05 will not be started independently. This batch stops here for Main
Architect acceptance.
