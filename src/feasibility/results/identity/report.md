# SCANER-PH-02.04 — Measured Identity Extraction Results

- Parser unit tests correct: 7/7
- End-to-end fields exact: 76/78
- Mean OCR CER/WER: 0.0197 / 0.0287
- All source files unchanged: True

| Fixture | Kind | CER | Fields | s | Flags |
|---|---|---:|---|---:|---|
| 01_passport_clean | passport | 0.0358 | 7/7 | 1.294 | mrz_line1_filler_padded, visual_mrz_conflict |
| 02_passport_degraded | passport | 0.0478 | 7/7 | 1.517 | mrz_line1_filler_padded |
| 03_passport_bad_checksum | passport | 0.0358 | 7/7 | 1.303 | checksum_invalid, mrz_line1_filler_padded, mrz_validation_failed, visual_mrz_conflict |
| 04_passport_conflict | passport | 0.0358 | 7/7 | 1.261 | mrz_line1_filler_padded, visual_mrz_conflict |
| 05_passport_missing_visual_field | passport | 0.0423 | 7/7 | 1.17 | date_of_expiry_missing, mrz_line1_filler_padded, visual_field_missing, visual_mrz_conflict |
| 06_passport_mrz_corrupt_char | passport | 0.0388 | 6/7 | 1.187 | checksum_invalid, mrz_line1_filler_padded, mrz_validation_failed, visual_mrz_conflict |
| 07_nid_english_clean | nid_en | 0.0 | 6/6 | 0.477 | - |
| 08_nid_bangla_clean | nid_bn | 0.0 | 6/6 | 0.566 | - |
| 09_nid_bangla_degraded | nid_bn | 0.0 | 6/6 | 0.645 | - |
| 10_nid_english_missing_field | nid_en | 0.0 | 6/6 | 0.439 | father_missing |
| 11_nid_english_conflict | nid_en | 0.0 | 5/6 | 0.504 | date_of_birth_conflict |
| 12_nid_ambiguous_date | nid_en | 0.0 | 6/6 | 0.486 | date_of_birth_ambiguous |

## PH-02.04A correction (targeted, existing results only)

The PH-02.04 end-to-end merge unsafely preferred MRZ values, including resolving the corrupted-MRZ fixture DOB to 1900-01-15 despite failed validation. PH-02.04A separates raw candidates from final resolved fields and abstains (null + alternatives + review status) on invalid checksum, visual/MRZ conflict, missing corroboration, and century ambiguity. Machine validation is distinct from human verification; unverified critical identity fields are not autofill-eligible. Partial first-token source regions are nullified/labelled unverified. Targeted regression over existing captured results: candidate extraction 77/78, safe resolution 78/78, correct abstention 23/23, incorrect resolved values 0, assertions 13/13. See `resolution_correction.md/json/csv`. The earlier 76/78 end-to-end figure must not be used as a safe-resolution metric.
