# SCANER — Real Device Runtime Verification Report

What was run against this machine, what it showed, and what could not be
reached. Section 10 requires the environment to be inspected before anything
is tested against it, so a blocker found later can be checked against a
stated cause rather than an assertion.

---

## 1. Environment capability inspection (read-only)

`scripts/inspect_environment.py` — starts nothing, installs nothing, changes
no setting, touches no registry key. Machine and account names are redacted
because this file is published. Output: `evidence/environment.json`.

| Item | Measured |
|---|---|
| Windows | Microsoft Windows 10 Pro, 10.0.19045 |
| Python | 3.12.13 |
| Elevated | **False** |
| Windows Image Acquisition service (`stisvc`) | **Stopped**, start type Automatic |
| `WIA.DeviceManager` constructs | Yes |
| `WIA.CommonDialog` constructs | Yes |
| `DeviceInfos.Count` | **0** |
| PnP devices of class Image | **none** |
| TWAIN data source manager | **present** |
| Network addresses reachable from other devices | three (redacted to class) |
| Network category | Public, Private |
| Firewall | enabled on all three profiles |
| Physical scanner available | **No** |
| Second scanner available | **No** |
| Physical phone available | **No** |
| Inbound LAN rule for the capture port | **Not added** — not elevated, and §6.2 forbids automatic firewall modification |

Two of those deserve comment.

The WIA service being **stopped** is not an obstacle to this batch's main
discovery claim — it is the exact condition F-SCAN-006's required
verification asks for. Discovery was run in that condition and returned an
empty list with a reason, raising nothing.

The TWAIN DSM being **present** matters because it means the operating
system is not what blocks a TWAIN adapter. The blockers are a Python TWAIN
binding, which would be a new dependency requiring approval, and the absence
of any TWAIN source to talk to.

---

## 2. Scanner runtime journey

`scripts/verify_scanner_journey.py` → `evidence/scanner-journey.json`.
**26 observations, 0 failed, 1 recorded as BLOCKED rather than passed.**
Five consecutive runs, all 26/26.

| § 10 step | Observed | Against |
|---|---|---|
| 1. Discover devices | PASS | real adapters, live COM for WIA |
| 2. Select the exact device | PASS | synthetic device, by the identifier discovery gave |
| 3. Read capabilities | PASS | `measured: false` reported honestly |
| 4. Apply supported settings | PASS | and dpi 1200 refused with `scanner.unsupported_setting` |
| 5. Acquire a synthetic test page | PASS | synthetic adapter |
| 6. Validate the actual image format | PASS | signature `89504e470d0a1a0a`, filename `scan-page-001.png` |
| 7. Acquire multiple pages | PASS | three pages, order `[1, 2, 3]` |
| 8. Observe progress | PASS | `[0, 33, 100]` |
| 9. Test cancellation | PASS | caught mid-run; pages kept, `partial_reason: cancelled_by_operator` |
| 10. Review and save | PASS | three documents, device provenance on each |
| 11. Run OCR | PASS | job succeeded |
| 12. Confirm still unverified | PASS | `review_status: pending`, no verified flag |
| — Live WIA reachable | PASS | **real COM on this machine** |
| — Live WIA enumerates without raising | PASS | **real COM**, 0 devices |
| — Acquire from physical hardware | **BLOCKED** | no device attached |

### What is synthetic and what is not

Steps 1 and the two `W` observations touch real WIA COM. Everything from
step 2 to step 12 runs against the synthetic adapter. Section 12 forbids
reading that as hardware verification and this report does not: the matrix
holds C05 at Partial 0.50 and tier T for exactly this reason.

### Two things the journey found that the tests had not

* Cancelling a **queued** job is not cancelling an acquisition — the worker
  never picks it up, so there is nothing partial to report. Correct
  behaviour, but not what §5.4 asks about; the journey now waits until a
  page has actually arrived.
* A cancelled job reaches its terminal status **before** its handler has
  written the partial result. Registered as F-SCAN-010 and not fixed; the
  journey waits for the handler to settle and says so in its own docstring.

---

## 3. Mobile runtime journey

`scripts/verify_mobile_journey.py` → `evidence/mobile-journey.json`.
**49 observations, 0 failed.**

| § 10 step | Observed |
|---|---|
| 1. Enable secure LAN capture | PASS — TLS issued before the listener starts |
| — A client that does **not** trust the CA is refused | PASS |
| — The same client, trusting the CA, connects | PASS |
| — Plain HTTP on the capture port | PASS — refused |
| — The CA is served; the private key is not | PASS |
| 2. Generate a QR code | PASS — decoded by OpenCV, matches the capture URL |
| — The secret is in the fragment, not the path | PASS |
| 3. Open from the capture device | PASS — the page loads over HTTPS |
| 4. Observe a pending pairing | PASS — and no credential exists before approval |
| 5. Approve on the desktop | PASS — `credential_returned: false` |
| — The credential is collected once and not twice | PASS |
| — The QR secret alone cannot transfer | PASS |
| 6. Capture multiple synthetic pages | PASS — three |
| 7. Preview, retake, reorder | PASS — retake replaced page two; the desktop saw the new order |
| 8. Transfer | PASS — with oversized, malformed and out-of-range pages refused first |
| 9. Review on the desktop | PASS — provenance, page count, capture timestamp, `verified: false` |
| 10. Accept into the encrypted vault | PASS — in the pipeline, still unverified, attached to nobody |
| — The stored page is byte-identical | PASS — sha256 match |
| 11. Test expiration | PASS — waited out a real 60.3-second window |
| 12. Test revocation and unauthorized retry | PASS — revoked credential refused; re-approval refused `409` |
| — Disabling stops the listener | PASS — nothing answers on that port |

### The client is not a phone

The journal records this in its own `environment` block:
`physical_phone: false`, the client type, the loopback binding, and the
statement that the phone is not real. The client is Python's `ssl` with
`check_hostname=True` and `verify_mode=CERT_REQUIRED` — real certificate
verification, which is why observation 1's refusal of an untrusting client
means something. It is not a handset and no browser has executed the capture
page.

---

## 4. Device security by requirement

`scripts/verify_device_security.py` → **25 of 25 requirements covered.**
See deliverable 04.

---

## 5. Regression (§ 11)

| Suite | REC-06 | REC-07 |
|---|---|---|
| Backend | 368 passed | **463 passed** |
| Companion | 91 passed | **94 passed** |
| Browser matcher (Node) | 31 passed | **31 passed** |
| Frontend typecheck | clean | clean |
| Frontend production build | clean | clean, 2.38 s |

Nothing was deleted, skipped or weakened. One test changed:
`test_ph1205b.py::test_mobile_token_not_in_path`, re-pointed to assert its
property where that property now lives and made stricter in the process — no
route in either mobile file takes a credential as a path parameter. The
string it used to look for no longer exists anywhere, because transfer moved
off the desktop router and the one token became two.

`test_scanner.py` went from 1 skipped to **0 skipped**: the live-WIA test was
silently skipping on `CO_E_NOTINITIALIZED`, which turned out to be a product
defect (F-SCAN-009) rather than a test artefact.

---

## 6. Carried forward unverified

Unchanged from REC-06 and not advanced here, as §11 requires:

* **F-BRW-017** — shipped-package extension verification after a genuine
  permission grant, witnessed by an operator.
* **F-BRW-018** — the intermittent Chrome self-resolved permission grant.
  Record stands at 9 of 10 pending, 1 self-resolved. Twenty successful
  observations would still be supporting evidence, not proof of root-cause
  correction.
* **F-BRW-019** — browser document-provenance display.
* Human-operated Quick Insert verification.
* Second-machine and non-Win32 application verification.

---

## 7. Everything that could not be reached, in one list

| Not verified | Why | Needs |
|---|---|---|
| Acquisition from a physical scanner | No device of WIA class Image attached; `stisvc` stopped | A scanner, and the service started |
| Selection among two scanners | No devices attached | Two scanners |
| Applied-versus-requested against a real driver | No device | A scanner that can disagree |
| USB versus network port classification | No device | A network scanner |
| TWAIN | Not implemented | An approved binding and a source |
| BMP-only devices | No device | A BMP-only scanner; also needs a documents-module decision |
| Transfer from a real phone | No handset; capture port has no inbound rule | A phone, and an approved firewall rule |
| The capture page in a browser | No browser has run it | Any phone browser |
| A camera reading the QR | Software decode only | A phone camera |
| The device workspace clicked by a person | Typechecks and builds; nobody used it | Ten minutes and an operator |
| Hostile-client behaviour | No adversarial testing performed | External penetration testing (a standing gate) |

Deliverable 09 turns the first ten rows into a checklist for the owner.
