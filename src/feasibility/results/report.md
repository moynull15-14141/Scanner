# SCANER-PH-02.02 — Measured Results

- Fixtures: 10
- Supported clean fixtures with IoU >= 0.90: 4/4
- Mean processing time: 96.6 ms/fixture
- All source files unchanged: True

| Fixture | Status | IoU | Retention | Markers | ms | Warnings |
|---|---|---|---|---|---|---|
| 01_clean_small_a4 | auto_detected | 0.9964 | 1.0 | 1.0 | 258.3 | - |
| 02_rotated_18deg | auto_detected | 0.9954 | 1.0 | 1.0 | 85.9 | - |
| 03_perspective | auto_detected | 0.9968 | 0.9993 | 1.0 | 83.8 | - |
| 04_low_contrast | no_detection | None | None | 1.0 | 70.6 | possibly_blurred, low_contrast |
| 05_blurred | auto_detected | 0.9489 | 0.9489 | 1.0 | 71.9 | possibly_blurred |
| 06_cluttered | auto_detected | 0.9612 | 0.9612 | 1.0 | 71.9 | - |
| 07_multiple_documents | ambiguous_multiple_documents | None | None | 1.0 | 94.9 | - |
| 08_partially_clipped | no_detection | None | None | 1.0 | 64.1 | - |
| 09_invalid_no_document | no_detection | None | None | None | 91.7 | possibly_blurred, low_contrast |
| 10_clean_shadow | auto_detected | 0.9954 | 0.9996 | 1.0 | 72.9 | - |
