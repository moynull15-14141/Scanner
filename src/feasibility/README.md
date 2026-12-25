# SCANER Feasibility — PH-02.02 Image Processing Spike

Isolated feasibility experiment only. Not a production application or repository.

- `experiments/image_spike.py` — generates synthetic fixtures, runs document detection/cropping/perspective correction/quality checks, evaluates IoU, and writes results.
- `fixtures/synthetic/` — generated synthetic input images (clearly marked, fictitious content only).
- `fixtures/ground-truth/ground_truth.json` — ground-truth corners, expectations, and SHA-256 hashes.
- `results/` — measured results (`results.json`, `results.csv`, `report.md`), corrected outputs, and preview contact sheet.
- `.venv/` — isolated Python environment with pinned dependencies from `requirements.txt`.

Run (sequential, CPU-only):

```bash
.venv/bin/python experiments/image_spike.py
```

## PH-02.03 OCR spike

- `experiments/ocr_spike.py` — generates 12 synthetic English/Bangla/mixed OCR fixtures and evaluates workspace-local Tesseract (`eng`, `ben`, `ben+eng`).
- `tools/tesseract-root/` — workspace-local extraction of official Ubuntu noble Tesseract 5.3.4 packages (no system install); run via `LD_LIBRARY_PATH` + `TESSDATA_PREFIX`. Sources/hashes in `results/ocr/dependencies.json`; downloaded `.deb` files kept in `tmp/debs/`.
- `fixtures/ocr-synthetic/`, `fixtures/ground-truth/ocr_ground_truth.json`
- `results/ocr/` — `results.json`, `results.csv`, `report.md`, per-config OCR text outputs, preview contact sheet.

## PH-02.04 identity extraction spike

- `experiments/identity_spike.py` — ICAO TD3 MRZ parser/check digits, visual-field extraction, MRZ/visual consistency, Bangla/English generic NID-like extraction.
- `fixtures/identity-synthetic/` (12 fictitious non-replica fixtures), `fixtures/ground-truth/identity_ground_truth.json`
- `results/identity/` — `results.json`, `results.csv`, `report.md`, `field_schema.json`, OCR outputs, preview contact sheet.
- PH-02.03 primary-vs-recommended OCR configuration clarification appended to `results/ocr/report.md` from existing results only.
- PH-02.04A: `experiments/identity_resolution_regression.py` + `results/identity/resolution_correction.{md,json,csv}`; field schema updated to candidate/resolved separation.

## PH-02.05–02.08

- PH-02.05 PDF: `experiments/pdf_spike.py`, `results/pdf/`, `fixtures/pdf-synthetic/`
- PH-02.06 extension: `extension/` (MV3 prototype + synthetic test sites), `extension-test/` (jsdom tests), `results/extension/`
- PH-02.07: `results/devices-security-licensing/assessment.md`
- PH-02.08: `results/consolidation/PH-02-consolidated-report.md` + `summary.json`
