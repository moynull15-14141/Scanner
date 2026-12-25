# SCANER-PH-02.03 — Measured OCR Results (primary config)

- Clean: {'fixtures': 6, 'mean_cer': 0.1091, 'mean_wer': 0.1192, 'field_exact_accuracy': 0.9091, 'mean_seconds': 0.607, 'max_peak_rss_mb': 217.2}
- Degraded: {'fixtures': 6, 'mean_cer': 0.0984, 'mean_wer': 0.1052, 'field_exact_accuracy': 0.9444, 'mean_seconds': 0.707, 'max_peak_rss_mb': 217.2}
- All source files unchanged: True

| Fixture | Lang | Variant | Config | CER | WER | Fields | s | RSS MB | Mean conf |
|---|---|---|---|---:|---:|---|---:|---:|---:|
| 01_eng_clean | english | clean | eng | 0.0 | 0.0 | 6/6 | 0.628 | 217.2 | 95.2 |
| 02_eng_degraded_blur_noise | english | blur_noise | eng | 0.0 | 0.0 | 6/6 | 0.732 | 217.2 | 95.2 |
| 03_ben_clean | bangla | clean | ben | 0.3123 | 0.3077 | 5/6 | 0.428 | 217.2 | 75.9 |
| 04_ben_degraded_blur_noise | bangla | blur_noise | ben | 0.2751 | 0.3077 | 5/6 | 0.588 | 217.2 | 79.5 |
| 05_mixed_clean | mixed | clean | ben+eng | 0.0305 | 0.0417 | 6/6 | 0.785 | 217.2 | 92.2 |
| 06_mixed_degraded_jpeg_blur | mixed | jpeg_blur | ben+eng | 0.0203 | 0.0208 | 6/6 | 0.972 | 217.2 | 92.8 |
| 07_eng_clean_paragraph | english | clean | eng | 0.0 | 0.0 | 4/4 | 0.584 | 217.2 | 95.6 |
| 08_ben_clean_conjuncts | bangla | clean | ben | 0.2492 | 0.2727 | 4/5 | 0.467 | 217.2 | 75.1 |
| 09_mixed_clean_table | mixed | clean | ben+eng | 0.0628 | 0.093 | 5/6 | 0.747 | 217.2 | 86.0 |
| 10_eng_degraded_rotated_shadow | english | rotated_shadow | eng | 0.0 | 0.0 | 6/6 | 0.594 | 217.2 | 95.5 |
| 11_ben_degraded_low_res | bangla | low_res | ben | 0.2714 | 0.2821 | 5/6 | 0.472 | 217.2 | 75.0 |
| 12_mixed_degraded_low_contrast | mixed | low_contrast | ben+eng | 0.0237 | 0.0208 | 6/6 | 0.881 | 217.2 | 92.6 |

## Clarification (added in PH-02.04 from existing PH-02.03 results; PH-02.03 was not rerun)

Two different configuration definitions were used in PH-02.03 reporting, and they must not be conflated:

- **Primary configuration** (as coded in `experiments/ocr_spike.py`, used in the table above): `eng` for English fixtures, `ben` for Bangla fixtures, `ben+eng` for mixed fixtures. Under this definition the 12-fixture aggregate is mean CER 0.1038, mean WER 0.1122, exact fields 64/69. The Bangla subset under `ben` alone is mean CER 0.2770, mean WER 0.2925, exact fields 19/23, because `ben` alone garbles Latin header/reference text present in those fixtures.
- **Recommended configuration** (the configuration recommended for actual use, used for the headline metrics in the PH-02.03 chat report): `eng` for English-only documents and `ben+eng` for Bangla and mixed documents. Under this definition the 12-fixture aggregate is mean CER 0.0114, mean WER 0.0147, exact fields 68/69. The Bangla subset under `ben+eng` is mean CER 0.0000, mean WER 0.0000, exact fields 23/23.

English and mixed subsets are identical under both definitions (English mean CER 0.0000, fields 22/22; mixed mean CER 0.0343, fields 23/24). The entire primary-vs-recommended difference comes from the Bangla subset's configuration (`ben` vs `ben+eng`). Future batches should state which definition a metric uses; the recommended configuration is the operative one.
