# SCANER — Device Security and Negative Test Evidence

What each security requirement of sections 5, 6 and 9 is covered by, how to
reproduce it, and which requirements are not covered by anything.

---

## 1. How this evidence is produced

`audit/SCANER-REC-07/scripts/verify_device_security.py` maps each listed
requirement onto the tests that cover it, runs the real suite filtered to
them, and records the result. It does not assert anything itself.

That choice is deliberate. A second harness asserting the same properties a
second time produces a second number, not more evidence — and a requirement
covered by *nothing* would still look covered, because the script's author
chooses what to assert. Driving the real suite by requirement makes an
uncovered requirement visible as an empty selection, reported as
`UNCOVERED`, which is not a pass.

```
src/app/backend/.venv/Scripts/python.exe \
    audit/SCANER-REC-07/scripts/verify_device_security.py
```

Result: **25 of 25 requirements covered.** Output in
`evidence/device-security.json` and `evidence/device-security.txt`.

---

## 2. The requirement table

| § | Requirement | State | Tests |
|---|---|---|---|
| 6.5 | Early request-size enforcement; no unbounded buffering | COVERED | 2 |
| 6.5 | Missing or invalid Content-Length | COVERED | 2 |
| 6.5 | Unsupported formats refused | COVERED | 6 |
| 6.5 | MIME / signature mismatch judged by signature | COVERED | 3 |
| 6.5 | Malformed images refused | COVERED | 5 |
| 6.5 | Duplicate transfer attempts | COVERED | 1 |
| 6.5 | Concurrent uploads | COVERED | 1 |
| 6.5 | Expired tokens | COVERED | 2 |
| 6.5 | Revoked tokens | COVERED | 3 |
| 6.5 | Unauthorized devices | COVERED | 4 |
| 6.5 | Unconfirmed devices | COVERED | 2 |
| 6.2 | Rate and request limits | COVERED | 1 |
| 6.3 | The client never approves its own pairing | COVERED | 3 |
| 6.3 | Credentials excluded from URLs and history | COVERED | 3 |
| 6.1 | The backend is not exposed to enable capture | COVERED | 3 |
| 6.4 | Page ordering preserved across transfer and retries | COVERED | 3 |
| 6.4 | Every selected file uploaded, not just the first | COVERED | 1 |
| 9 | Immutable originals preserved byte for byte | COVERED | 1 |
| 9 | Document provenance recorded | COVERED | 2 |
| 9 | A capture is unverified until human review | COVERED | 3 |
| 5.2 | A discovered scanner can be selected, never substituted | COVERED | 2 |
| 5.3 | Unsupported scanner settings visibly rejected | COVERED | 9 |
| 5.2 | COM and driver faults never become unhandled failures | COVERED | 3 |
| 5.4 | Partial results kept and labelled | COVERED | 1 |
| 5.1 | The synthetic scanner is distinguishable from hardware | COVERED | 2 |

The exact `-k` selection behind each row is in the JSON, so a row can be
re-run on its own and a renamed test turns the row `UNCOVERED` rather than
silently dropping it.

---

## 3. The refusals, with what they actually return

| Attempt | Result |
|---|---|
| Declared `Content-Length` of 13 MB | `413` before a byte is read |
| Chunked 13 MB body | Stream cut at 12 MB; over TLS the sender sees the connection close |
| `Content-Length: banana` | `400`, refused outright |
| Empty body | `422 document.empty_file` |
| `<html>hello</html>` | `415 document.unsupported_type` |
| `GIF89a…` | `415 document.unsupported_type` |
| PNG header with no image | `422 document.invalid_image` |
| JPEG header with no image | `422 document.invalid_image` |
| Truncated PDF | `422 document.invalid_pdf` |
| A genuinely valid PDF | `415 mobile.not_an_image` |
| A PNG named `page.jpg` | Accepted, stored as `.png` — judged by bytes |
| Page 9 of a 3-page batch | `422`, out of declared range |
| The same page bytes resent | `200`, idempotent on sha256 |
| Six concurrent uploads | All six land, positions preserved |
| 31st page request in a minute | `429` |
| The QR's request secret used to upload | `401` |
| No credential | `401` |
| An unknown credential | `401` |
| A credential from another pairing | `401` |
| An unapproved pairing | `403` |
| A revoked pairing | `401`; approving it again is `409 mobile.pairing_not_approvable` |
| An expired capture window | `403` after the window closes on its own |
| A desktop session on the capture port | Nothing; the routes do not exist |
| Any backend path on the capture port | `404` |
| `GET .../qr.png?code=…` | Not a route |
| dpi 1200, sepia, A0, flatbed+duplex, 0 pages, 50 pages, source "drum" | `422 scanner.unsupported_setting`, each naming the setting |
| `wia:{00000000-…}` and `wia:nonsense` | `404 scanner.device_not_found` — not substituted |
| Any TWAIN call | `501 scanner.twain_not_implemented` |

---

## 4. Section 9's safety properties, and where each is enforced

| Property | Where |
|---|---|
| Encrypted vault storage | Unchanged; every page goes through `documents.service.create_document` |
| Workspace isolation | Unchanged; every query is workspace-scoped |
| RBAC | `require_permission("documents.read"/"documents.write")` on every desktop route |
| Explicit user authorization | No pairing reaches `approved` without a desktop action |
| Immutable originals | Retake marks the superseded page `superseded`; it does not overwrite |
| Document provenance | Device id, device name, adapter, hardware flag, page number, requested settings, capture timestamp |
| Verified field eligibility | Untouched; the shared `_readiness` engine is the only one |
| Current document-instance rules | Untouched; REC-06's shared boundary |
| No silent cross-document mixing | Untouched |
| No credentials in logs | Only hashes are stored; the capture credential is staged in memory and forgotten after one handover |
| No plaintext production fallback | `lan.enable()` refuses to start without protected TLS |
| No external OCR transmission | Unchanged; Tesseract is local |
| A new passport does not replace the verified one | A capture is `review_status: pending`, `verified` unset, attached to nobody |

The last row is the one section 9 singles out and it is asserted three
times: in `test_accepting_enters_the_pipeline_but_verifies_nothing`, in
`test_a_mobile_capture_lands_in_review_and_not_in_reuse`, and in both
runtime journeys.

---

## 5. What this evidence does not cover

* **No hostile client has been written.** Every negative case above is a
  well-formed request doing something it is not allowed to do. Nobody has
  fuzzed the capture service, attempted TLS downgrade against it, or
  replayed a captured handshake.
* **No network attacker position.** The capture service has only ever been
  reached over loopback, so nothing here says anything about its behaviour
  against a hostile device on the same LAN.
* **No phone.** Every mobile refusal was observed against a Python client.
  A real browser may do things this client does not — chunked uploads with
  different framing, connection reuse, a different TLS stack.
* **The capture page's JavaScript has never run.** Its security properties —
  the secret cleared from the URL, no credential before approval — are
  asserted against its source, not against its behaviour in a browser.
* **No camera.** The QR is verified by a software decoder.
* **Penetration testing remains an external gate**, as in every prior batch.

---

## 6. Reproducing all of it

```
cd src/app/backend
.venv/Scripts/python.exe -m pytest tests -q                    # 463 passed
.venv/Scripts/python.exe -m pytest ../companion/tests -q        # 94 passed
cd ../../..
node --test src/app/extension/tests/match.test.mjs              # 31 passed
src/app/backend/.venv/Scripts/python.exe audit/SCANER-REC-07/scripts/inspect_environment.py
src/app/backend/.venv/Scripts/python.exe audit/SCANER-REC-07/scripts/verify_device_security.py
src/app/backend/.venv/Scripts/python.exe audit/SCANER-REC-07/scripts/verify_scanner_journey.py
src/app/backend/.venv/Scripts/python.exe audit/SCANER-REC-07/scripts/verify_mobile_journey.py
```

The mobile journey takes about two minutes because it waits out a real
one-minute capture window rather than simulating the clock.

Every script writes only into `audit/SCANER-REC-07/evidence/`. None of them
touches an earlier batch's evidence — that was F-EVD-001 and REC-06 fixed
the mechanism that allowed it.
