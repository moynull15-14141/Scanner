# SCANER Windows Owner Test Guide (PH-12.05)

Build environment note: this package was prepared on Linux. No Windows
installer was built or executed here. Follow these steps on a genuine
Windows 10/11 PC with synthetic documents only.

## 1. Install (portable source distribution)
1. Install Python 3.12 (python.org, "Add to PATH").
2. Extract `scaner-owner-test.zip`.
3. PowerShell: `cd app\backend; py -m venv .venv; .venv\Scripts\pip install -r requirements.lock.txt`
4. Install Tesseract with Bengali data (UB Mannheim build, select Bengali),
   set `SCANER_TESSERACT_BIN` to its `tesseract.exe` path.
5. Set keys (production, no plaintext fallback):
   `$env:SCANER_ENV="production"; $env:SCANER_DB_KEY="<strong passphrase>"; $env:SCANER_MASTER_KEY_B64="<base64 32 bytes>"`
6. Run migrations: `.venv\Scripts\alembic upgrade head`
7. Start: `py ..\packaging\launcher.py start` then open http://127.0.0.1:8765
8. Health/stop/restart: `launcher.py health|stop|restart`

## 2. Browser extension (Chrome and Edge separately)
1. chrome://extensions (or edge://extensions) → Developer mode → Load unpacked → `app\extension`.
2. Register native host per `extension\native-host\README.md` (registry key
   HKCU\Software\Google\Chrome\NativeMessagingHosts\com.scaner.host;
   Edge: HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.scaner.host).
3. Open `extension\test-site\multistep.html`, activate extension, select the
   synthetic profile, test Fill This Field / Fill All Matched Fields.
4. Confirm password/OTP/consent fields are never filled and existing values
   are preserved. Revoke the extension token in SCANER and confirm rejection.

## 3. Desktop companion
1. `pip install comtypes` in the venv.
2. Run companion Quick Insert; press Ctrl+Shift+Space in Notepad and a
   synthetic desktop form; verify focused-field detection, preview,
   confirmation, clipboard clearing, password-control refusal.

## 4. Scanner
1. Connect office scanner; note make/model/driver (WIA/TWAIN).
2. Devices workspace → discovery, capabilities, single page, ADF, duplex,
   cancel; confirm transfer into Smart Scan Studio.

## 5. Mobile
1. Same LAN only; do not port-forward. Create pairing QR in SCANER,
   approve on desktop, capture with phone camera, confirm review queue,
   expiry and revocation.

## 6. Upgrade/uninstall preservation
Back up the data folder, reinstall over the top, confirm data intact;
uninstall must not delete the data folder.

## Troubleshooting
- Port in use: stop other SCANER instance (`launcher.py stop`).
- OCR fails: check `SCANER_TESSERACT_BIN` and Bengali data (`tesseract --list-langs`).
- Production refuses to start: keys missing — this is intentional fail-closed.
