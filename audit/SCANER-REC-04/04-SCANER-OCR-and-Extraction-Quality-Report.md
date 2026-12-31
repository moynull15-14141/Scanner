# SCANER-REC-04 — Deliverable 4: OCR and Extraction Quality Report

**Mission:** SCANER-REC-04 — Core Workflow Functional Completion & Security Carryover
**Baseline:** `5ae41cb` (REC-03 accepted) · **Branch:** `recovery/REC-04`
**Scope:** brief §5 — C07–C11 and C19–C24
**Measurement harness:** `audit/SCANER-REC-04/measure_extraction.py`
**Recorded runs:** `evidence/extraction-measurement.txt`, `evidence/extraction-measurement.json`
**Engine:** Tesseract 5.4.0.20240606 (workspace-local), Windows 10 Pro 19045

---

## 1. What was measured, and why it is reported in three parts

§5 asks for extraction accuracy measured against synthetic fixture ground
truth, and for the limitations to be reported. Three different things are
measured here and they are deliberately never added together:

| # | Measure | Against | Why separate |
|---|---|---|---|
| 1 | OCR character similarity | `ground_truth_text` | What the engine read |
| 2 | Field resolution, split into **correct**, **wrong** and **unresolved** | `expected_fields` | A *wrong* value is not a milder form of *missing*. It is the system stating something it has got wrong |
| 3 | Abstention correctness | `expected_flags` | Six fixtures are deliberately broken. For those, resolving a value confidently is the failure |

A high score on (2) obtained by guessing at (3) would be worse than a low
one. That is not hypothetical: the first run of this harness scored 3
confidently-wrong values and met 1 of 7 required abstentions.

**24 fixtures**, all synthetic, all non-replica: 12 OCR fixtures
(English / Bangla / mixed × clean / degraded) and 12 identity fixtures
(passport-like and NID-like, including bad checksum, visual/MRZ conflict,
missing field, corrupt MRZ character and ambiguous date).

---

## 2. Results

### 2.1 OCR character similarity

Similarity of whitespace-normalised text against `ground_truth_text`.
**Not a formal CER** — a real character error rate needs an alignment library
that is not installed here, and inventing one would make the number look more
authoritative than it is. Reported as a similarity ratio and labelled as such.

| Fixture | Language | Variant | Similarity | Words |
|---|---|---|---|---|
| 01_eng_clean | english | clean | **1.000** | 39 |
| 02_eng_degraded_blur_noise | english | blur_noise | **1.000** | 39 |
| 03_ben_clean | bangla | clean | 0.601 | 30 |
| 04_ben_degraded_blur_noise | bangla | blur_noise | 0.711 | 36 |
| 05_mixed_clean | mixed | clean | 0.990 | 48 |
| 06_mixed_degraded_jpeg_blur | mixed | jpeg_blur | **1.000** | 48 |
| 07_eng_clean_paragraph | english | clean | **1.000** | 43 |
| 08_ben_clean_conjuncts | bangla | clean | 0.686 | 38 |
| 09_mixed_clean_table | mixed | clean | 0.954 | 42 |
| 10_eng_degraded_rotated_shadow | english | rotated_shadow | **1.000** | 39 |
| 11_ben_degraded_low_res | bangla | low_res | 0.682 | 35 |
| 12_mixed_degraded_low_contrast | mixed | low_contrast | **1.000** | 48 |

| Language | Mean similarity |
|---|---|
| English | **1.000** |
| Mixed | **0.986** |
| Bangla | **0.670** |

**English and mixed OCR are effectively exact on this fixture set, including
the degraded variants.** Bangla is materially weaker and is the honest
headline of this report: see §4.1.

### 2.2 Field resolution

| Fixture | Classified as | Correct | **Wrong** | Unresolved | Abstentions |
|---|---|---|---|---|---|
| 01_passport_clean | passport_like | 6 | 0 | 1 | — |
| 02_passport_degraded | passport_like | 7 | 0 | 0 | — |
| 03_passport_bad_checksum | passport_like | 0 | 0 | 7 | 1/1 |
| 04_passport_conflict | passport_like | 4 | 0 | 3 | 1/1 |
| 05_passport_missing_visual_field | passport_like | 5 | 0 | 2 | 1/1 |
| 06_passport_mrz_corrupt_char | passport_like | 0 | 0 | 7 | 1/1 |
| 07_nid_english_clean | nid_like | 6 | 0 | 0 | — |
| 08_nid_bangla_clean | nid_like | 4 | 0 | 2 | — |
| 09_nid_bangla_degraded | nid_like | 4 | 0 | 2 | — |
| 10_nid_english_missing_field | nid_like | 5 | 0 | 1 | 1/1 |
| 11_nid_english_conflict | nid_like | 5 | 0 | 1 | 1/1 |
| 12_nid_ambiguous_date | nid_like | 5 | 0 | 1 | 1/1 |

| Measure | Result |
|---|---|
| Fields expected | 78 |
| Resolved **correct** | **51 (65.4%)** |
| Resolved **wrong** | **0 (0.0%)** |
| Left unresolved | 27 |
| Clean fixtures only, correct | 61.5% |
| **Required abstentions met** | **7 / 7 (100%)** |

Every one of the 12 fixtures was classified correctly. No field was resolved
to a value that contradicts ground truth.

### 2.3 Why each unresolved field is unresolved

27 unresolved fields, **none of them unexplained**:

| Reason | Count | Assessment |
|---|---|---|
| `mrz_checksum_failed` | 14 | Fixtures 03 and 06 are deliberately broken; abstaining on all seven fields of each is the designed and correct answer |
| `missing` | 5 | The field was not read from the page — Bangla OCR coverage, §4.1 |
| `visual_mrz_conflict` | 4 | Genuine disagreement, including a real OCR confusion, §3.5 |
| `century_ambiguous_or_conflicting_date` | 2 | Correct abstention |
| `conflicting_candidates` | 1 | Correct abstention |
| `invalid_or_ambiguous_candidate` | 1 | Correct abstention |

---

## 3. Defects found by measuring, and what was changed

Measuring against ground truth found four defects. **Three of them made the
system state something it had got wrong** — the failure mode §5 names
explicitly.

### 3.1 A numeric date was resolved day-first and called valid (P0)

`DATE_FORMATS` listed `%d/%m/%Y` and not `%m/%d/%Y`, and the only ambiguity
check was for *two-digit years*. So `03/04/1990` parsed as 3 April 1990 and
returned `status: "valid"`. Fixture `12_nid_ambiguous_date` carries exactly
that date and its ground truth says `date_of_birth: null` — it must not be
resolved at all.

Day-first is usually right for a Bangladeshi document, and that is the
problem: a guess that is usually right, presented as a verified fact, on a
date of birth feeding a visa application.

**Changed:** a purely numeric date with a four-digit year is now read both
ways. If both are real calendar dates and they differ, the field is
`ambiguous` with both readings as alternatives and reason
`day_month_order_ambiguous`. If only one reading is a real date (`25/12/1990`
— 25 cannot be a month) it still resolves. A non-date is still `invalid`,
not `ambiguous`.

*Evidence:* `test_a_numeric_date_readable_two_ways_is_not_resolved` (4
cases), `test_an_unambiguous_date_is_still_resolved` (5 cases),
`test_a_date_that_is_not_a_date_is_invalid_not_ambiguous`,
`test_a_two_digit_year_is_still_reported_as_century_ambiguous`.

### 3.2 Bengali digits were rewritten in free text (P1)

`normalize_value` folded Bengali digits to ASCII for **every** field type. An
address reading `বাড়ি ১২, সড়ক ৫, ঢাকা` was stored as `বাড়ি 12, সড়ক 5, ঢাকা`.
That value is later filled into a form, where it no longer matches the
document it came from — the system silently rewrote the content of a
document while reporting it verified.

**Changed:** digits are folded for `identifier`, `number` and `date`, where a
canonical form is the point, and **not** for free text. The schema's declared
`normalization` list is now per type as well, so a field that says it folds
digits actually does.

*Evidence:* `test_free_text_keeps_the_digits_the_document_uses`,
`test_typed_fields_still_canonicalise_their_digits`,
`test_a_bengali_date_still_normalises`,
`test_the_schema_declares_the_normalisation_it_actually_does`.

### 3.3 The MRZ name field was not terminated at its filler run (P1)

`parse_td3` replaced every `<` with a space and stripped. Per ICAO 9303 a run
of two or more `<` **ends** the name; everything after it is filler. OCR reads
a passport's trailing filler as letters often enough that this is the common
case, not an edge case — this fixture's `<<<<…` came back as `CEECEEEECCC`,
so the given name parsed as `ARIF            CEECEEEECCC`, disagreed with the
visual field, and **every clean passport looked like a visual/MRZ conflict**.

**Changed:** each side of the name field is truncated at its first filler run
of two or more, then single `<` becomes a space (multiple given names).
Verified on the real fixture: `given_names` now parses as `ARIF`.

*Evidence:* `test_the_name_field_ends_at_its_filler_run`,
`test_several_given_names_are_kept`, `test_a_multi_word_surname_is_kept`.

### 3.4 Visual and MRZ fields were compared as raw strings (P1)

A passport writes sex as `M` in the MRZ and `Male` on the page, nationality
as `BGD` and `Bangladeshi`. These were compared as strings, so both were
conflicts on every document — meaning **the visual-field reconciliation §5
asks for was not happening at all**. The behaviour was safe (it abstained)
but the capability did not exist.

**Changed:** an explicit equivalence step for `sex` and `nationality`. The
nationality table is deliberately short — it covers the issuing states this
product is built for, and anything not listed **stays a conflict** rather
than being guessed at, because a wrong nationality on a visa application is
not a small error. The MRZ value is kept as the resolved one: it is the
check-digit-protected form.

Reconciliation does **not** override the checksum gate: a failed checksum
still abstains on every field.

*Evidence:* `test_the_same_fact_written_two_ways_reconciles` (8 cases),
`test_a_genuine_disagreement_is_still_a_conflict` (5 cases),
`test_an_unlisted_nationality_is_a_conflict_not_a_guess`,
`test_reconciliation_resolves_a_clean_passport_to_the_mrz_value`,
`test_a_failed_checksum_still_abstains_on_everything`.

### 3.5 A schema field with no candidate was omitted, not reported (P2)

A field the schema defines but for which nothing was found never appeared in
the result. A caller asking "is `father_name` verified?" got no key back —
indistinguishable from "that field is not part of this schema".

**Changed:** `resolve_identity` accepts the schema's field ids and gives
every one of them an answer, even when the answer is `missing`.

*Evidence:* `test_a_schema_field_with_no_candidate_is_explicitly_missing`.

### 3.6 Effect of the five fixes

| Measure | Before | After |
|---|---|---|
| Resolved correct | 20 / 78 (25.6%) | **51 / 78 (65.4%)** |
| **Resolved wrong** | **3** | **0** |
| Required abstentions met | 1 / 7 (14%) | **7 / 7 (100%)** |

The correct rate rose because the reconciliation and MRZ-parsing defects were
suppressing correct answers, not because anything was loosened. Abstentions
went **up** at the same time.

---

## 4. Limitations, stated rather than softened

### 4.1 Bangla OCR accuracy is the weakest link — 0.670 mean similarity

This is the honest headline. English and mixed fixtures are effectively
exact; Bangla sits at 0.670 on clean fixtures and does not improve on
degraded ones (0.601 clean vs 0.711 blurred — the variation is noise, not a
trend). Two of the five `missing` fields in §2.3 are Bangla NID fields
(`father_name`, `document_number` on `08_nid_bangla_clean`) that were simply
not read.

This is an **engine** limitation, not a pipeline defect: Tesseract's Bengali
model on synthetic renderings. It is not something this batch can fix by
changing SCANER code, and it is **not** disguised: the fields it causes are
left unresolved, never guessed, which is why the wrong-value count is zero
despite the weak OCR. Improving it needs a different or retrained engine and
belongs with the model-policy work (C40 engine interface already supports
substitution) and REC-10 tuning.

### 4.2 The accuracy figures are fixture figures

78 fields across 12 synthetic, machine-rendered fixtures. They are not an
estimate of accuracy on real photographed documents, and must not be quoted
as one. Real-document validation needs REC-07 (physical scanner and phone).

### 4.3 Similarity is not a character error rate

§2.1 reports a normalised similarity ratio, not a CER. Labelled throughout.

### 4.4 One correct abstention looks like a miss and is not

`01_passport_clean` leaves `document_number` unresolved: OCR read the visual
field as `SYNO00142` (letter O) against MRZ `SYN000142` (digit zero). Nothing
in the document says which reading is right, so the system abstains. That is
the correct answer and it costs a point in §2.2 — which is the right trade
and is why §2.2 is not the only number in this report. The same O-for-zero
case is pinned as a test that must *stay* a conflict.

### 4.5 Table and multi-column layouts

`reading_order` emits `unsupported_table_layout` and `ambiguous_columns`
warnings, and `09_mixed_clean_table` scores 0.954 — the text is read but the
table structure is not reconstructed. C08's "table and multi-column support"
remains open and is **not** claimed by this batch.

### 4.6 What was not changed

No OCR engine substitution, no retraining, no new dependency, no change to
the MRZ check-digit algorithm, no relaxation of any existing abstention.

---

## 5. §5 requirement coverage

| §5 requirement | State | Evidence |
|---|---|---|
| English, Bangla and mixed OCR | **Verified, with Bangla limitation stated** | §2.1 |
| Region-based extraction | Verified | Core workflow step 4: 7/7 candidates with `source_region` and `source_tokens` |
| Editable and selectable OCR text | Carried (REC-02) | `tests/test_ocr_studio.py` |
| Reading order and evidence coordinates | Verified | 7/7 candidates carry coordinates; duplicate-free reading order |
| Passport MRZ | **Fixed and verified** | §3.3, §3.4 |
| NID-like and generic schemas | Verified | §2.2, all 12 classified correctly |
| MRZ checksum validation | Verified | 03 and 06 abstain on all fields |
| **Visual-field reconciliation** | **Implemented this batch** | §3.4 |
| Duplicate, conflicting, uncertain handling | **Fixed and verified** | §3.1, 7/7 abstentions |
| Verified person / document / custom fields | Carried (REC-03) | `tests/test_profiles.py` |
| Searchable subject profiles | Carried | `tests/test_profiles.py` |
| Current selection, expiry, supersession | **Verified this batch** | Core workflow steps 6 and 9 |
| Correct source lineage and eligibility | **Verified this batch** | Core workflow step 6 |
| Measure accuracy against ground truth | **Done** | This document |
| Never invent values / never promote uncertain ones | **Verified: 0 wrong, 7/7 abstentions** | §2.2, §3.1 |

---

## 6. Capability movement

| Capability | Before | After | Note |
|---|---|---|---|
| C07 OCR engine | 1.00 | 1.00 | Unchanged; Bangla limitation now quantified |
| C08 Reading order / tables | 0.50 | 0.50 | **Not advanced.** Tables remain open (§4.5) |
| C09 MRZ and identity resolution | 1.00 | 1.00 | Four defects fixed within it; see §3 |
| C19–C24 Verified data | 1.00 | 1.00 | Unchanged |

C08 is deliberately **not** advanced. The text of a table is read; its
structure is not reconstructed, and the warning that says so is the honest
state.
