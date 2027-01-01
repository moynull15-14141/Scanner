# SCANER — Scanner Integration Architecture and Compatibility Guide

Written for the engineer who has to add a scanner backend, debug a device
that will not appear, or decide whether a particular scanner is worth
supporting.

---

## 1. The shape of it

```
frontend DeviceWorkspace
        │  GET  /api/v1/scanner/devices
        │  GET  /api/v1/scanner/capabilities?device_id=…
        │  POST /api/v1/scanner/acquisitions        -> 202 { job_id }
        │  GET  /api/v1/jobs/{id}/events            (SSE, existing channel)
        │  POST /api/v1/jobs/{id}/cancel            (existing endpoint)
        ▼
scanner/router.py ──► adapter_for(device_id) ──► adapters.py
        │                                          ├── SyntheticAdapter
        │                                          ├── WiaAdapter
        │                                          └── TwainAdapter
        │
        └─ run_acquisition_job(db, job)  (jobs worker thread)
                 └─ emit(page) per page ──► documents.service.create_document
```

Nothing here is a second pipeline. A page becomes a document through the
same `create_document` every other intake channel uses, with the same
validation, the same encryption and the same immutability. There is no
scanner-specific storage, no scanner-specific OCR and no scanner-specific
eligibility engine.

---

## 2. The adapter interface

An adapter is an object with five things. There is no base class to inherit;
duck typing across three adapters was cheaper than a hierarchy.

| Member | Contract |
|---|---|
| `name` | `"synthetic"`, `"wia"`, `"twain"` — the prefix of every identifier it owns |
| `available() -> (bool, str)` | Can this adapter be reached at all, and if not, why in one sentence an operator can read |
| `discover() -> [Device]` | Every device, with a **stable** identifier |
| `capabilities(device_id) -> Capabilities` | What the device says it can do |
| `acquire(device_id, settings, emit, cancelled) -> Acquisition` | Run the job, calling `emit(page)` per page and checking `cancelled()` between pages |

### Identifiers are the whole contract

`"<adapter>:<device-specific-id>"`. The router splits on the first colon and
routes by the prefix. This is the one thing REC-01 through REC-06 got wrong:
discovery published `wia:{GUID}` and acquisition looked the *entire string*
up in a dictionary keyed by `"wia"`, so every selection was a 404 and the
WIA path silently used `scanners[0]` instead. If you add an adapter, the
identifier `discover()` hands out must be the identifier `acquire()` accepts,
and there must be no fallback when it does not match. `_resolve` raises
`scanner.device_not_found`; never substitute.

### Dataclasses

* `Device` — `device_id`, `name`, `hardware`, `adapter`, `status`, `port`
  (`usb` / `network` / `unknown`), `detail`.
* `Capabilities` — the resolutions, colour modes, paper sizes, sources,
  duplex and `max_pages` the device publishes, plus **`measured: bool`** and
  `notes`. `measured=False` means SCANER is reporting what it offers, not
  what a driver confirmed. A note is recorded every time a device fails to
  publish something.
* `Settings` — `dpi`, `color_mode`, `paper_size`, `source`, `duplex`,
  `pages`.
* `Page` — `page_no`, `data`, `mime_type`, `extension`, `device_format`,
  `width`, `height`. `summary()` returns everything about the page except
  the page; the bytes never enter a job result.
* `Acquisition` — `requested`, `applied`, `cancelled`, `partial_reason`.

### Statuses

One vocabulary, section 8's: `connected`, `available`, `busy`,
`unsupported`, `not_configured`, `permission_required`,
`environment_blocked`, `hardware_unverified`. The frontend renders these and
nothing else; it does not invent a health indicator.

---

## 3. Windows WIA

### COM apartments are per-thread

`WiaAdapter` keeps a `threading.local` and calls `pythoncom.CoInitialize()`
once per thread. Acquisition runs on the jobs worker thread, which never
initialised COM, so without this every real acquisition fails with
`CO_E_NOTINITIALIZED` (`0x800401F0`) — in a background job, with an unnamed
HRESULT. This was F-SCAN-009 and it was invisible to the unit tests because
they never reached COM.

If you add another thread that touches WIA, it needs the same treatment.

### Error mapping

`HRESULT_MAP` in `wia_constants.py` maps each known HRESULT to an HTTP
status, a `scanner.*` code and one operator-readable sentence.
`_com_error_to_api` reads the HRESULT from `args[0]` *and* from the nested
excepinfo tuple at `args[2][5]`, because pywin32 puts it in either depending
on where the failure happened, and normalises unsigned to signed. An
unmapped HRESULT becomes a named generic failure rather than a traceback.

### Properties

Never write a raw number. `wia_constants.py` names them:

| Constant | Id | Meaning |
|---|---|---|
| `IPS_CUR_INTENT` | 6146 | Image intent |
| `IPA_DATATYPE` | 4103 | Data type (this is the colour one) |
| `IPS_XRES` / `IPS_YRES` | 6147 / 6148 | Resolution |
| `DPS_DOCUMENT_HANDLING_CAPABILITIES` | 3086 | Feeder / flatbed / duplex bits |
| `DPS_DOCUMENT_HANDLING_STATUS` | 3087 | Paper present, feed ready |
| `DPS_PAGES` | 3096 | Page count |

Data types: `THRESHOLD=0`, `DITHER=1`, `GRAYSCALE=2`, `COLOR=3`. The old
code wrote `1` for colour — dithered one-bit — and wrote the data type to
property `6146` rather than `4103`. Both were F-SCAN-008.

### Transfer format

`FORMAT_PREFERENCE = (PNG, JPEG, TIFF, BMP)`. Choose the first the device
publishes. **BMP is a last resort and currently unstorable**: it is not in
`documents.service.MAGIC`, so `validate_upload` refuses it. A device that
publishes only BMP will acquire and then fail at storage with
`document.unsupported_type`. That is the honest behaviour; adding BMP to the
accepted signatures is a documents-module decision, not a scanner one, and
is not in this batch's scope.

The stored extension always comes from `identify_bytes(page.data)`, never
from the format that was requested.

### Device handling

Duplex requires the feeder; `check_settings` refuses `flatbed + duplex` with
422 `scanner.unsupported_setting` naming the setting. `max_pages` comes from
`DPS_PAGES` where published. A dry feeder is detected through
`DOCUMENT_HANDLING_STATUS` and reported as a partial result rather than an
error, with the pages already transferred kept.

---

## 4. Settings: requested versus applied

Section 5.3's requirement is that unsupported settings be visibly rejected
and never recorded as successfully applied. Two mechanisms:

1. **Before the job exists.** `POST /acquisitions` reads the device's
   capabilities and calls `check_settings`. Every rejection is listed in one
   422 `scanner.unsupported_setting`, so the operator sees all of them at
   once rather than one per attempt.
2. **After the driver has spoken.** The adapter writes each setting, then
   reads it back, and the job result carries `requested` and `applied` as
   two separate blocks. A driver that silently clamps 600 dpi to 300 shows up
   as a difference between them.

The frontend shows them side by side. The synthetic adapter's `applied`
block is marked `applied_by: "synthetic adapter (declared)"`, because a
self-declared applied value is not evidence of anything and should not look
like it is.

---

## 5. Multi-page and cancellation

`run_acquisition_job` commits **each page as it arrives**. A twenty-page
feeder run that fails on page nineteen leaves eighteen usable pages in the
vault, not nothing. Each page becomes its own document, titled
`Scanned page N`, filed under `scan-page-NNN.<ext>`, carrying device
provenance and `review_status: pending`.

Cancellation goes through the existing jobs API. The handler re-reads its own
status between pages (`db.refresh(job)`) and the adapter loop stops at the
next safe boundary. If a driver cannot interrupt an active page transfer,
that page completes and the remaining pages are abandoned — section 5.4's
"cancel remaining work at the earliest safe boundary", reported honestly
rather than claimed as an immediate stop.

Known limitation, registered as F-SCAN-010: a cancelled job reaches its
terminal status *before* its handler has written the partial result, because
the cancel endpoint commits from its own session. A client that cancels and
reads immediately sees a cancelled job with no result; the same read a moment
later shows every page that was kept.

---

## 6. TWAIN

**Status: unsupported. Not implemented, not fabricated.**

`TwainAdapter.available()` returns `(False, …)` and every call raises 501
`scanner.twain_not_implemented`. The frontend shows that sentence rather
than a greyed-out control with no explanation.

What would be needed, for whoever picks this up:

| Requirement | State on this machine |
|---|---|
| TWAIN data source manager | **Present** (`twaindsm.dll` / `twain_32.dll`) |
| A Python TWAIN binding | **Absent.** A new dependency, which needs approval |
| A TWAIN data source (a scanner) | **Absent** |
| 32/64-bit bitness match between the DSM and the source | Unknown until a source exists |

So the operating system is not the blocker. The blockers are an unapproved
dependency and the absence of any device to talk to. Until both are
resolved, the status stays unsupported. Do not report TWAIN compatibility
that has not been observed.

---

## 7. Compatibility: what is actually known

| Claim | Evidence |
|---|---|
| WIA COM is reachable on Windows 10 Pro 19045 | `evidence/environment.json`, live probe |
| `WIA.DeviceManager` and `WIA.CommonDialog` construct | same |
| Discovery with no device returns empty and says why | `evidence/scanner-journey.json` W1, W2; `test_real_wia_enumeration_is_reachable_and_never_raises` |
| An absent identifier is refused, not substituted | `test_an_unknown_device_is_refused_not_substituted`, plus two live probes |
| A discovered device can be selected and acquired from | `evidence/scanner-journey.json` steps 2, 5-10 — **synthetic adapter** |
| Acquisition from physical hardware | **Not observed.** No device attached |
| Two-device selection | **Not observed.** No devices attached |
| USB versus network classification | Implemented from the WIA port property; **not observed**, no device |
| TWAIN | **Not implemented** |

The synthetic adapter is exercised end to end and that is not hardware
verification. The whole point of keeping `hardware=false` on it, and of
writing `SYNTHETIC SCAN -- NOT A REAL DOCUMENT` across every page it
produces, is that no later reader can mistake one for the other.

---

## 8. Adding an adapter

1. Implement the five members. Give it a unique `name` and make every
   identifier it returns start with `"<name>:"`.
2. Register it in `ADAPTERS`. Discovery will ask it inside its own guard, so
   an exception from it becomes `environment_blocked` with a reason rather
   than a 500 for the whole endpoint.
3. Make `available()` honest. "Not configured" and "could not be reached"
   are different answers and the operator needs to be told which one they
   got.
4. Derive every page's extension from its bytes.
5. Check `cancelled()` between pages and keep what you have already emitted.
6. Write a test that takes an identifier out of `discover()` and hands it to
   `acquire()`. That is the test whose absence cost five batches.
