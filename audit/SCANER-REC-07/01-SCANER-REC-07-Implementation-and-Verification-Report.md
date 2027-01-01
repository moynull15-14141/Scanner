# SCANER-REC-07 — Implementation and Verification Report

**Mission:** Physical Scanner, Mobile Capture & Secure Device Integration
**Branch:** `recovery/REC-07`
**Baseline:** `9121001` (`recovery/REC-06`, accepted with limitations)
**Verdict:** NO-GO for release. CONDITIONAL GO for supervised pilot, on the
same terms REC-06 was accepted under, with the device channels added to the
pilot's supervised list rather than to its verified list.

---

## 1. What this batch was asked for, and what it delivered

Eleven findings were assigned. Four are resolved. Seven are partially
resolved, which this register counts as unresolved. Eight new defects were
found, six of them closed in the same batch.

| Finding | Subject | REC-07 status |
|---|---|---|
| F-SCAN-001 | A discovered scanner cannot be selected | Partially resolved |
| F-SCAN-002 | WIA acquisition always uses the first scanner | Partially resolved |
| F-SCAN-003 | Acquired image format does not match the stored filename | **Resolved** |
| F-SCAN-004 | Paper size and duplex recorded but never applied | Partially resolved |
| F-SCAN-005 | No acquisition progress or cancellation | **Resolved** |
| F-SCAN-006 | Device discovery can return a server error | **Resolved** |
| F-MOB-004 | Secure LAN transport not implemented | Partially resolved |
| F-MOB-005 | Upload body read without an early size bound | **Resolved** |
| F-MOB-006 | Multi-page capture preview and retake missing | Partially resolved |
| F-MOB-007 | QR pairing renders no QR code | Partially resolved |
| F-UX-003 | Device workspace partially implemented | Partially resolved |

The seven partials share one cause and it is not the code. In each case the
defect itself is gone and the correction is verified by every means this
environment allows; what is not met is the *required verification* the
register asked for, because each of those names something this machine does
not contain — a scanner with a make and model, a second scanner, a real
phone on an approved network, a camera pointed at a code, or a person
clicking the workspace controls. Section 12 says to count partially resolved
findings as unresolved, so they are counted that way, and deliverable 09
states the exact remaining step for each in language that needs no
programming knowledge.

Calling those seven resolved would have produced better numbers on weaker
evidence. That is the trade this report declines to make.

---

## 2. The accepted baseline, reproduced

Both generators assert the REC-06 figures before computing anything, and
stop if they do not reproduce.

| Measure | REC-06 accepted | REC-07 |
|---|---|---|
| Overall implementation | 150.5/180 = 83.6% | **152.0/180 = 84.4%** |
| Core MVP implementation | 140/145 = 96.6% | **140/145 = 96.6%** |
| Runtime-only verification | 110/180 = 61.1% | **110/180 = 61.1%** |
| Runtime-or-test verification | 163/180 = 90.6% | **163/180 = 90.6%** |
| Core MVP runtime-or-test | 145/145 = 100% | **145/145 = 100%** |
| Register findings | 125 | **133** |
| Fully resolved | 100 | **110** |
| Partially resolved | 1 | **7** |
| Open | 24 | **16** |
| Unresolved (partial + open) | 25 | **23** |
| P0 unresolved | 0 | **0** |

### Why three of those figures did not move

**Core MVP did not move because nothing in REC-07's scope is in it.** C05,
the desktop scanner connector, and C06, intake channels, are both classified
Deferred (post-pilot). That classification is the Architect's and section 12
forbids changing it here. A batch can therefore do a great deal of work and
leave the core figure untouched; this one did.

**Implementation moved by one step on one row.** C05 goes from Defective
0.00 to Partial 0.50. C06 was already 0.50 for a mobile channel that
existed, and the scale — Complete 1.00, Partial 0.50, Missing 0.00 — has no
step between them, so a channel that went from present-but-broken to
working-but-unseen-by-a-phone cannot be shown as movement. That is a limit
of the scale, recorded rather than worked around.

**No verification tier moved.** Section 12 forbids upgrading a capability to
runtime-verified because one adapter or synthetic fixture passed, and that
is precisely what this batch's runtime evidence is. C05 and C06 stay at tier
T. The runtime figure therefore reads as REC-06 left it, which is the true
statement about this machine.

---

## 3. The scanner

### Six findings, one cause

F-SCAN-001 and F-SCAN-002 were the same bug seen from two ends. Discovery
published identifiers of the form `wia:<DeviceID>`; acquisition looked the
whole string up in a dictionary keyed by *adapter name* (`synthetic`,
`wia`). Selecting a discovered scanner was therefore a 404 every time, and
the WIA path, having failed to find a match, connected to `scanners[0]`
regardless of what had been asked for. Routing is now by the prefix before
the colon and the identifier discovery hands out is the one acquisition
takes. There is no path left that reads the first available device;
`_resolve` raises `scanner.device_not_found` instead.

The old test file is why this survived five batches. It asserted that
`devices[0]["hardware_verified"] is False` and that the literal string
`"wia"` was refused — and never once took an identifier out of the device
list and handed it back. A test that had done that would have failed on day
one.

### Three more defects, found by reading the path that was never run

The tests only ever exercised the synthetic adapter. Reading the real WIA
code path found three things the suite could not see:

* **The transfer format was BMP**, and BMP is not in
  `documents.service.MAGIC`. `validate_upload` would have refused every page
  the real path produced — after the scan, after the transfer, with the paper
  already through the feeder. The format mismatch in F-SCAN-003 was hiding a
  complete inability to store a physical scan. Registered as F-SCAN-007.
* **Colour wrote `1`**, which in WIA is `WIA_DATA_DITHER`. An operator asking
  for a colour scan would have received a one-bit dither of it with no error.
  Registered as F-SCAN-008.
* **The worker thread had no COM apartment.** COM apartments are per-thread
  and nothing called `CoInitialize` on the job worker, so the first WIA call
  from it fails with `CO_E_NOTINITIALIZED`. Section 5.4 requires acquisition
  to run off the HTTP worker, which is exactly how the work reaches that
  thread — so every real acquisition would have failed in a background job
  with an unnamed HRESULT. Found because a test that should have exercised
  live WIA turned out to be *skipping* on that HRESULT. Registered as
  F-SCAN-009, P0.

### What is there now

A shared adapter interface (`scanner/adapters.py`) with three adapters kept
strictly distinguishable: a synthetic one that draws `SYNTHETIC SCAN -- NOT
A REAL DOCUMENT` on every page and reports `hardware=false`; a real WIA
adapter; and a TWAIN adapter that refuses honestly with 501
`scanner.twain_not_implemented`. Acquisition is a job on the existing
worker, so the request returns 202 rather than holding an HTTP worker while
paper moves, and progress and cancellation go through the existing jobs API
rather than a second mechanism. Settings are validated against the selected
device *before* a job exists, so an unsupported setting is a 422 naming it.

Requested settings and applied settings are recorded as two separate facts,
because the difference between them is the operator's answer to "did the
scanner do what I asked?".

### TWAIN

Section 5.6 permits an explicit unsupported status with the future
requirements documented, and forbids fabricating compatibility. The status
is unsupported. For the record, the blocker is not the operating system: the
TWAIN data source manager is present on this machine. What is missing is a
Python TWAIN binding, which would be a new dependency this batch is not
authorized to add, and a TWAIN source to talk to, which needs hardware. See
deliverable 02.

---

## 4. Mobile capture

### Not exposing the backend

Section 6.1 says not to expose the complete SCANER backend to the office LAN
merely to enable mobile capture. The old `POST /api/v1/mobile/upload` sat on
the main application, so enabling capture meant exposing everything else
too. Transfer now lives in its own ASGI app with ten routes, no session
handling and no backend surface reachable from it. The test
`test_the_capture_service_carries_nothing_but_capture` asserts the exact
route set and a 404 on every backend surface, and
`test_a_desktop_session_buys_nothing_on_the_capture_port` asserts that a
desktop session is worth nothing there.

### Two secrets, not one

Section 6.3 says a QR code is not permission to access the document vault.
That is now true by construction. The QR carries a *request* secret whose
only capability is to ask to pair. Approval on the desktop mints a separate
capture credential, staged in memory for the phone's next poll and never
returned to the desktop that approved it. The phone cannot approve itself
because there is no route by which it could; the capture page's own request
paths are extracted and checked in a test rather than searched for the word
"approve".

`confirm_pairing` used to set `status = "confirmed"` without reading the
current status, so revoke-then-confirm restored a revoked pairing along with
its ability to transfer. Terminal states are terminal now and revocation
clears the credential as well as the status. Registered as F-MOB-008, P0.

### Transport

A workspace CA and a short-lived leaf are issued *before* the listener
starts, so there is no plaintext fallback to fall back to: if the private
key cannot be proved owner-only, capture does not start at all
(`mobile.tls_key_not_protected`). The private key is never served; only the
CA certificate is. Nothing disables TLS validation and nothing instructs the
operator to ignore a certificate warning.

The runtime journey proves the verification is real rather than assuming it:
a client that does *not* trust the CA is refused, then the same client
trusting it connects, then plain HTTP is refused on the same port. A test
that only shows the trusting client succeeding shows nothing.

### Early refusal

A declared `Content-Length` over the page limit is refused before a byte is
read; a non-numeric one is refused outright; and because neither guard helps
with a chunked body, the stream is cut mid-read at the limit. Over real TLS
the refusal arrives at the sender as a closed connection, which is what
early enforcement looks like from that end — the alternative, draining the
rest of an oversized body so a tidy 413 can be written, is the resource
exhaustion the limit exists to prevent. The journey records both outcomes
and treats each as the refusal it is.

### The QR code

Encoded in-project, because `qrcode` is not a declared dependency and this
batch is not authorized to add one. Byte mode, versions 1 to 10, EC levels L
and M, correct format and version information, all eight masks with the
standard's penalty rules. Read back by OpenCV's `QRCodeDetector` — a decoder
with no knowledge of how it was built.

About two per cent of symbols rendered at the mask the standard selects
could not be *detected* by OpenCV, at every scale and quiet-zone size tried.
That was traced rather than retried: for a failing payload seven of the eight
mask variants decoded and `detect()` returned False on the eighth, and the
same symbol decoded at a larger module size — so the data and the error
correction were right and the limit was in detection. `to_png` now reads its
own output back and falls through to the next-best mask when the standard's
choice cannot be read, trying the standard's choice first. Three hundred
consecutive codes decoded after the change, at 77 ms each. Registered as
F-QR-001.

One test in that file was wrong in a way worth recording: it asserted the
Reed-Solomon codewords for "HELLO WORLD" against a table written from
memory, and that worked example is in alphanumeric mode, not byte mode. It
was replaced with two tests that check properties rather than recall — the
codeword is divisible by the generator with zero remainder, and the
generator has the expected roots. An assertion against a table copied from
memory proves only that the memory and the code agree.

---

## 5. Verification

| Suite | Result |
|---|---|
| Backend | **463 passed** (368 at REC-06; nothing deleted, skipped or weakened) |
| Companion | 94 passed |
| Browser matcher (Node) | 31 passed |
| Field registry parity | 14 passed, inside the backend suite |
| Document provenance | 20 passed, inside the backend suite |
| Backup and restore | 18 passed, inside the backend suite |
| Security and credentials | 27 passed (`test_rec03_security.py`), inside the backend suite |
| Frontend typecheck | clean |
| Frontend production build | clean, 2.38 s |
| Scanner runtime journey | 26 observations, 0 failed, 1 recorded BLOCKED |
| Mobile runtime journey | 49 observations, 0 failed |
| Device security by requirement | 25/25 requirements covered |

New test files this batch: `test_qr.py` (23). Rewritten:
`test_scanner.py` (28, 0 skipped — the live-WIA test now runs),
`test_mobile.py` (44), `test_rec04_intake.py` (12, ported with every
assertion's intent preserved and its docstring history kept).

One existing test changed rather than passed: `test_ph1205b.py`'s
`test_mobile_token_not_in_path` read the desktop router for the literal
string `x-scaner-pairing`. That literal no longer exists anywhere, because
transfer moved off that router and the one token became two. It now asserts
the property across both mobile files and more strictly than before: no route
anywhere takes a credential as a path parameter. The test was re-pointed, not
relaxed.

---

## 6. What was not verified

Stated plainly, because section 12 requires separate verification categories
and section 10 requires blockers to be documented rather than worked around.

* **No page has come off a physical scanner.** No device of WIA class Image
  is attached and the Windows Image Acquisition service is stopped. What was
  measured against real WIA is that the adapter reaches COM, enumerates,
  returns an empty list and says why.
* **No second scanner**, so selection picking the right one of several is
  unproven.
* **No real phone.** The mobile journey's client is Python with real
  certificate verification, on loopback. It is not a handset and the journal
  says so in those words.
* **No LAN-reachable capture.** This machine sits on a network Windows
  classifies Public and the session is not elevated, so an inbound firewall
  rule for the capture port cannot be added — and section 6.2 forbids
  automatic firewall modification without separate approval.
* **No browser has executed the capture page's JavaScript.** Its behaviour is
  asserted against its source and its request paths.
* **No camera has been pointed at a QR code.**
* **Nobody has clicked the device workspace.** The frontend typechecks and
  builds and every endpoint behind it is verified; the two have not been put
  together by a person.
* **Carried forward from REC-06, unchanged:** F-BRW-017, F-BRW-018,
  F-BRW-019, shipped-extension verification, browser provenance display,
  human-operated Quick Insert, second-machine and non-Win32 verification.
  Twenty successful Chrome permission observations would still not close
  F-BRW-018.

---

## 7. Commits

| Commit | Subject |
|---|---|
| `8529d51` | REC-07: a scanner you can actually choose |
| `5eedf9f` | REC-07: a capture service that carries nothing but capture |
| `68bb60e` | REC-07: a device workspace that reports what it measured |
| `7b45a16` | REC-07 section 10: the two runtime journeys, and what they could not reach |
| `c8e863b` | REC-07: the matrix and the register, counted without flattering the batch |

---

## 8. Recommendation

**NO-GO for release.** Seven of eleven assigned findings are unresolved by
the register's own counting, every one of them for want of a device that
exists in the world rather than for want of work, and no acquisition channel
has been exercised against real hardware.

**CONDITIONAL GO for supervised pilot**, unchanged from REC-06 and extended
on the same terms: the document pipeline, the vault, the verification
workflow and the existing autofill surfaces carry their REC-06 status, and
the two new acquisition channels join the pilot as *supervised* — usable
with an operator watching, not as verified capability. The conditions are
the items in deliverable 08 and the owner's checklist in deliverable 09.

The honest summary of this batch is that it turned two channels that could
not have worked into two channels that should work, and proved everything
about them that can be proved without a scanner and a phone.
