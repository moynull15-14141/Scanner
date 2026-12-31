# SCANER — Production Readiness Gates and Remaining Blockers

**Mission:** SCANER-REC-04 — Core Workflow Functional Completion & Security Carryover
**Deliverable:** 9 of 9
**Branch:** `recovery/REC-04`
**Baseline:** `5ae41cb` (REC-03, accepted)
**Date:** 2027-01-01

---

## 1. Verdict

**NO-GO for production release. CONDITIONAL GO for supervised internal pilot of
the document-processing core only.**

The document-processing core now works and has been watched working: a page
gets in, is corrected, is read, produces candidates, is reviewed, becomes a
reusable verified profile, fills a form that is read back, and the whole chain
can be withdrawn. Redaction and searchable PDF produce outputs that match what
the job says about them. That is a real change from REC-03, where C18 and C14
sat at 0.50 with their verification outstanding and, as it turned out, with
redaction silently discarding nine pages of ten.

It is not a release. Two things stand in the way, and neither is a percentage
problem:

1. **The autofill surface the product is positioned on does not exist.**
   "Scan once. Verify once. Reuse with control." — the reuse leg, into any
   application outside SCANER, is absent. Nine open P0 findings sit there.
2. **Nobody has used the interface.** Manual verification through the running
   UI is blocked (deliverable 8 §7), and three of this batch's own findings
   were frontend defects that the API tests could not have caught.

A pilot of the core, run by people who know its limits and who are not relying
on browser or desktop autofill, is defensible. A release is not.

---

## 2. Where the numbers stand

Implementation and verification are reported separately, as §2 of the brief
requires. They answer different questions and averaging them would hide the gap
between "built" and "seen working".

### Implementation

| | REC-03 | REC-04 |
|---|---|---|
| Overall | 130.5/180 = 72.5% | **143.0/180 = 79.4%** |
| Core MVP | 120.0/145 = 82.8% | **132.5/145 = 91.4%** |

### Verification evidence

| | REC-03 | REC-04 |
|---|---|---|
| Overall, runtime-only | 70/180 = 38.9% | **105/180 = 58.3%** |
| Overall, runtime or test | 138/180 = 76.7% | **153/180 = 85.0%** |
| Core MVP, runtime-only | 70/145 = 48.3% | **105/145 = 72.4%** |
| Core MVP, runtime or test | 120/145 = 82.8% | **135/145 = 93.1%** |

The REC-03 column is recomputed from the same rows by the same definition and
reproduces the brief's figures exactly.

### Register

| | REC-03 | REC-04 |
|---|---|---|
| Findings | 81 | 99 |
| New this batch | — | 18 |
| Resolved cumulatively | 36 | 60 |
| Open | 45 | 39 |
| P0 total | 26 | 31 |
| **P0 open** | **12** | **9** |

**Read the P0 total before reading the completion percentage.** It rose by
five, because five of this batch's own discoveries are P0: redaction losing
nine pages of ten, redaction unavailable for born-digital PDFs, a signed
document altered silently, an ambiguous date resolved and marked valid, and the
default startup path storing data unencrypted. All five were fixed in the batch
that found them. Open findings fell while the total rose, which is the shape an
honest audit takes when the verification is made harsher: looking properly
finds more than it closes.

---

## 3. Production readiness gates

| # | Gate | State | What is left |
|---|---|---|---|
| G1 | Core document workflow functions end to end | **MET** | Nine steps traced, observed against the running application — deliverable 3 |
| G2 | Encrypted at rest, fail-closed | **MET** | Fixed this batch (F-SEC-010); verified through the default startup path, migration path and recovery drill |
| G3 | Backup, restore and key recovery | **MET** | Recovery drill 10/10, including six credential classes all refused after restore |
| G4 | Verified-only reuse, with explicit human confirmation | **MET in the engine**; human step **SIMULATED** in the recorded run | A person performing the review |
| G5 | Extraction accuracy measured, not asserted | **MET** | 51/78 correct, **0 resolved-wrong**, 7/7 required abstentions |
| G6 | PDF output integrity | **MET** | Verified against output bytes, pixels, streams and page counts — not job status |
| G7 | Test suite isolated, repeatable, independently selectable | **MET** | 289 passed; every module also passes alone, both orders |
| G8 | **Manual user-facing verification** | **NOT MET — BLOCKED** | Browser automation install (owner approval) or a person driving the UI |
| G9 | **Autofill into external applications** | **NOT MET** | REC-05 browser extension, REC-06 desktop companion |
| G10 | **System-wide quick insert (C41)** | **NOT MET** | REC-07; not to be marked implemented before its batch |
| G11 | Multi-machine / office-hardware validation | **NOT MET** | One workstation only; batch OCR load test (F-OCR-002) open |
| G12 | Bangla OCR fit for purpose | **NOT MET — quantified** | 0.670 vs 1.000 English; F-OCR-008, REC-10 |
| G13 | **DEC-14 authorization, IP and privacy review** | **EXTERNAL, NOT MET** | Independent release gate; outside every recovery batch |

Seven met, six not. G8, G9 and G13 are the ones that make this a NO-GO; G9 and
G13 by design of the programme, G8 by an environment limitation this batch
recorded rather than worked around.

---

## 4. The nine open P0 findings

All nine lie in work §9 of this brief explicitly excludes from REC-04. They are
untouched by design, not by omission.

| ID | Capability | Batch | Finding |
|---|---|---|---|
| F-BRW-001 | C25 | REC-05 | Native host cannot authenticate to the backend |
| F-BRW-002 | C25 | REC-05 | Inline preview payload does not satisfy the backend schema |
| F-BRW-003 | C25 | REC-05 | Native host does not route two actions the background worker sends |
| F-BRW-004 | C25 | REC-05 | Inline panel has no profile or document-instance selection |
| F-PKG-004 | C25 | REC-05 | Native-host registration points at a placeholder manifest |
| F-DESK-001 | C25 | REC-06 | Companion crashes on every insertion attempt |
| F-DESK-002 | C25 | REC-06 | Password-control guard is inert |
| F-DESK-003 | C25 | REC-06 | `ValuePattern` insertion is dead code |
| F-DESK-004 | C25 | REC-06 | Companion bypasses the shared eligibility engine |

F-DESK-002 and F-DESK-004 deserve naming together: an inert password guard and
a bypassed eligibility engine mean the desktop companion, if it worked, would
insert values the core has refused to make eligible, into controls the core
forbids. The companion crashing on every insertion (F-DESK-001) is currently
the thing preventing that. **Do not fix the crash before fixing the guards.**

---

## 5. Remaining blockers by theme

### 5.1 The reuse leg is missing (REC-05, REC-06, C41)

This is the largest gap and the one most easily hidden by a completion
percentage. Core MVP implementation reads 91.4%, and a reader could take that
as "nearly shippable". The chain is complete from capture to filled PDF and
**absent from verified field to any application outside SCANER**. Those are not
the same product.

### 5.2 Nobody has used the interface (G8)

Deliverable 8 §7 sets this out in full. The short version: every workflow claim
rests on the API plus the build; three frontend defects were found this batch by
reading the frontend against the backend contract; it is reasonable to assume
more of that class remains.

### 5.3 Deferred capability work

| Capability | State | Batch | Not advanced because |
|---|---|---|---|
| C08 layout / reading order | 0.50 | REC-07 | Tables not reconstructed |
| C15 document authoring | 0.50 | REC-08 | Interface work deferred |
| C17 template / mail-merge studio | 0.50 | REC-08 | Interface work deferred |
| C32 sharing and request portal | 0.50 | REC-08 | Interface work deferred |
| C06 intake channels | 0.50 | post-pilot | Scope decision |
| C22 relationships and groups | 0.00 | post-pilot | Scope decision |
| C05 desktop scanner connector | 0.00 | REC-07 | Hardware dependency |
| C12 advanced retrieval | 0.00 | optional | Optional in the PRD |
| C30 workflow automation | 0.50 | REC-07 | Partial |
| C33 review and approvals | 0.00 | REC-07 | — |
| C38 integration platform | 0.50 | REC-07 | Partial |
| C39 offline sync / deployment | 0.50 | REC-07 | Office hub baseline only |
| C41 system-wide quick insert | 0.00 | REC-07 | Governance: not to be marked implemented before its batch |

Each carries its reason in the matrix CSV, so an unadvanced capability can be
told from a forgotten one.

### 5.4 Known limitations that are disclosed, not fixed

- A page embedding several images cannot be redacted — refused, never
  half-applied (F-PDF-008, REC-09). No rasterizer is installed.
- Bangla OCR at 0.670 (F-OCR-008, REC-10).
- OCR timeout fixed at 120s with unbounded concurrency; no load test on office
  hardware (F-OCR-002, REC-10).
- Mobile pairing approval is procedural in this single-page build: the
  approving operator and the capturing phone are the same browser. The backend
  enforces it per pairing; the device does not.

---

## 6. Two notes the owner asked for, and one correction

### 6.1 The repository is public, by the owner's decision

These deliverables include a register of **nine open P0 findings**, with
reproduction detail, for a product that handles identity documents. I raised
that before pushing. The owner confirmed the repository is public and
instructed me to push it anyway. That is their call as owner, it is recorded
here once, and it is not a technical finding — but anyone reading this register
from outside should understand that it was published deliberately, and anyone
deciding whether to keep it public should weigh that nine P0 findings in
browser and desktop autofill are a roadmap for the version that exists today.

### 6.2 A correction to my own earlier scoping

The REC-04 brief was first pasted **truncated** mid-§10. Asked how to proceed,
the owner chose "infer from the REC-03 pattern", so I inferred ten deliverables,
splitting "Production Readiness Gates" and "Remaining Blockers" into two
documents. The complete brief was later re-pasted and shows **nine**: they are
one document, which is this one. Items 5 through 9 are now taken from the brief
itself rather than inferred. Item 5's name matched what had already been built.

### 6.3 Misattributions corrected during the batch

Two findings were initially recorded against the wrong IDs, caught by
cross-checking every cited ID against the register rather than against memory:
F-PDF-001 (the REC-02 Bengali font glob, already resolved) had the redaction
evidence attached, and F-OCR-002 (OCR timeout and concurrency, batch REC-10) had
the Bangla searchable-PDF evidence attached. Both would have put a true
statement next to the wrong finding. F-OCR-002 remains **open**.

---

## 7. Recommendation

**Accept REC-04 with the limitations stated.** The batch did what it was asked:
the document-processing core is functional and has been verified against what it
produces rather than against what it reports. Eighteen new findings were raised
and sixteen fixed, five of them P0, four of them in code written earlier in
this same batch; nine pre-existing findings were closed, three of them P0.

**Before REC-05 begins**, resolve G8 — either approve a browser-automation
install or have someone drive the interface and record what they find. Starting
the browser extension while nobody has used the application it extends would
build the autofill leg on an unexamined foundation.

**Do not read 91.4% core MVP as near-shippable.** It describes a
document-processing core that works, attached to an autofill surface that does
not exist and an interface nobody has clicked.

REC-05 is not to be started independently. This batch stops here for Main
Architect acceptance.
