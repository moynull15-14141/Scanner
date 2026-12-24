# SCANER Outstanding Work Register

- Desktop Chrome/Edge extension runtime + native-host registration:
  unverified (release blocker, PH-12 validation).
- OCR batch step timed out under VM load during PH-10.02 test
  (Tesseract 120s timeout with retries); re-verify on office hardware.
- Rich template layout (formatting/tables/images) not implemented;
  plain-text EN/BN templates only.
- Windows packaging, SQLCipher packaging, OS keystore: PH-11/12.
- Office scanner/hardware verification: PH-12/13 gate.
- Windows UI Automation runtime (PH-11.02 source-only).
- Physical scanner WIA/TWAIN compatibility (PH-11.03 synthetic only).
- Mobile device pairing runtime on real phones (PH-11.04 local only).
- Windows installer, SQLCipher Windows, OS keystore (PH-11.05 source).
- Settings enforcement, full sharing recipient workflow, Bangla
  searchable PDF shaping, production security gates: PH-12.
