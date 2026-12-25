# SCANER-PH-02.07 — Devices, Security & Licensing Assessment

## Evidence classification

**Runtime-tested in this VM:** OpenCV image processing, workspace-local
Tesseract OCR (eng/ben), TD3 MRZ parsing, PDF generation/manipulation/forms
(pypdf/ReportLab), extension mapping/fill logic on synthetic DOM (jsdom),
local CPU processing and memory measurements, workspace-local native-library
bundling (including recovery when a VM image change removed system
`libgif.so.7` and broke the extracted Tesseract binary until `libgif7` was
also bundled workspace-locally).

**Research-only (not runtime-tested):** Android/iOS camera capture, PWA
behaviour on real devices, Windows WIA/TWAIN, Linux SANE with a physical
scanner, Chrome/Edge extension loading in a real browser, companion-service
scanner access. No Chrome/Edge, scanner, phone, or office hardware was
available in the execution environment.

**Unverified:** All M&N Holidays office hardware, scanner model/driver,
office PC specification, network, and installation permissions remain
UNKNOWN. Nothing in PH-02 proves office deployment compatibility.

## Device capture assessment (research-only)

- **Android camera:** A PWA or web app can use `getUserMedia` for live
  capture with edge-detection overlay, or `<input capture="environment">`
  for the native camera. Requires HTTPS (or localhost) and user permission.
  Resolution, focus, and glare vary by device; capture guidance and quality
  gates from PH-02.02 are required.
- **iOS camera:** Safari supports `getUserMedia` and file capture with more
  restrictions (user-gesture requirements, PWA storage eviction risk, no
  background processing guarantees). A PWA is feasible for capture/upload;
  heavy OCR should run on the local companion/backend, not on-device.
- **PWA:** Installable shell, offline queue of captured images, resumable
  upload to the local service. Service-worker caching must never cache
  document images or profile data. iOS storage limits require prompt
  server-side persistence and explicit retention controls.
- **Windows scanner (WIA/TWAIN):** Browsers cannot access scanners directly.
  Options: (a) optional local companion service (Windows service/tray app)
  exposing a localhost-only authenticated API that drives WIA (preferred,
  driverless for many devices) or TWAIN (broader legacy support, 32/64-bit
  driver pitfalls); (b) scan-to-folder watched directory as a zero-integration
  fallback. TWAIN Direct / eSCL (AirScan) network scanners are a third path
  where hardware supports them.
- **Linux scanner (SANE):** `scanimage`/SANE backends via the same companion
  service pattern on Linux; no scanner was available to test.
- **Companion service:** Single local agent responsible for scanner access,
  OCR/PDF processing, and encrypted local storage; browser extension and web
  UI talk to it over localhost with per-install token authentication, origin
  allow-listing, and no inbound network exposure by default.

## Local processing, offline, hardware, deployment

Measured in PH-02: image detection/crop ~97 ms/fixture; OCR ~0.78 s/page
mean with ~217 MB peak child RSS per Tesseract run; identity extraction
~0.90 s/fixture; PDF operations sub-second. Sequential CPU processing is
viable; no GPU required.

- **Minimum office target (to verify on real hardware):** 64-bit CPU,
  4 GB RAM (8 GB preferred for concurrent OCR + browser), SSD storage sized
  for document retention policy, Windows 10/11 or Ubuntu 22.04+.
- **Offline operation:** Core capture → crop → OCR → extraction → PDF →
  autofill preview must work fully offline. Cloud sync, if ever added, is
  optional and opt-in per document/profile.
- **Deployment constraints:** Bundle every native dependency (Tesseract,
  Leptonica, libgif and peers) in the installer; never rely on system
  libraries being present — demonstrated by the `libgif.so.7` breakage.
  Pin versions, ship a smoke test (OCR one synthetic page, parse one MRZ,
  generate one PDF) in the installer/updater, and sign installers/extension
  packages. Extension distribution via Chrome Web Store / Edge Add-ons or
  enterprise policy; sideloading is not a production path.

## Security requirements (for PH-03 design)

- **Authentication:** Local user accounts with strong password hashing
  (Argon2id), optional OS-keychain-backed unlock, session timeout, role
  separation (operator vs admin). Companion API requires per-install token;
  extension communication uses native messaging or localhost token + origin
  checks, never unauthenticated localhost endpoints.
- **Encrypted storage:** Documents and profile database encrypted at rest
  (SQLCipher or field/file-level AES-256-GCM with keys in OS keychain /
  DPAPI / Secret Service). Keys never stored beside data in plaintext.
- **Access control:** Per-profile/per-document authorization, least-privilege
  service account, extension host permissions granted per site by the user,
  no broad `<all_urls>` default.
- **Audit logging:** Append-only log of document access, extraction,
  human verification, autofill events (site origin, fields, not values),
  exports, deletions, and permission grants. Logs must not contain document
  text or identity values.
- **Retention & deletion:** Configurable retention per document class,
  secure deletion (overwrite/crypto-shredding of per-document keys),
  deletion audit entries, and backup expiry aligned with retention.
- **Backup:** Encrypted backups with separately stored keys, restore tested,
  backup access audited. Cloud backup only with explicit opt-in and
  client-side encryption.
- **Autofill safety:** Verified-profile gating (PH-02.04A), preview before
  fill, no silent overwrite, no auto-submit, password/OTP/CAPTCHA fields
  always blocked, per-site permission, fill events audited.
- **Input handling:** Treat all documents as untrusted: parser sandboxing/
  resource limits for PDF/image decoding, decompression-bomb limits,
  malware scanning where available, no macro/script execution from documents.

## Licensing review (commercial distribution)

Verified from installed package metadata / Ubuntu copyright files:

| Component | Version | Licence | Commercial use |
|---|---|---|---|
| Tesseract OCR + eng/ben data | 5.3.4 / 4.1.0 | Apache-2.0 | Yes, with notices |
| Leptonica | 1.82.0 | BSD-style permissive | Yes, with notices |
| libgif | 5.2.2 | MIT-style permissive | Yes, with notices |
| OpenCV (headless wheel) | 4.10.0.84 | Apache-2.0 | Yes, with notices |
| NumPy | 1.26.4 | BSD-3-Clause (+ bundled notices) | Yes, with notices |
| Pillow | 10.4.0 | HPND | Yes, with notices |
| pypdf | 5.1.0 | BSD | Yes, with notices |
| ReportLab | 4.2.5 | BSD | Yes, with notices |
| chardet (transitive) | 7.8.0 | ISC-style permissive | Yes, with notices |
| Noto Sans Bengali | system | OFL-1.1 | Yes; font must not be sold alone, name conditions apply |
| DejaVu Sans | system | Bitstream Vera / permissive | Yes, with notices |
| jsdom (test only) | 25.0.1 | MIT | Test-only, not shipped |
| Poppler (system, inspection only) | 24.02.0 | GPL-2.0+ | **Do not bundle** without GPL compliance; production stack avoids it |

No copyleft component is required in the recommended runtime stack.
Production must ship a third-party notices file and re-verify licences at
packaging time. This is an engineering review, not legal advice.

## Verdict

**PASS WITH LIMITATIONS** — local processing, hardware sizing, security
requirements, and licensing are feasible on evidence; every device/scanner/
browser/office-hardware claim remains research-only or unverified until
tested on the intended hardware.
