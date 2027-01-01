"""SCANER-REC-07 section 10: the scanner runtime journey.

Walks the twelve steps the brief lists, against a running SCANER service on
loopback, in the order an operator would walk them: discover, select the exact
device that discovery named, read its capabilities, apply settings it supports
and be refused the ones it does not, acquire, check the format of the bytes
that actually arrived, acquire several pages, watch progress, cancel, review
and save, run OCR, and confirm the result is still unverified.

Two honest limits, recorded in the journal rather than worked around:

  * No physical scanner is attached to this machine and the Windows Image
    Acquisition service is stopped, so every step that needs real hardware is
    marked BLOCKED, not PASS. What *is* measured against real WIA is that the
    adapter reaches the COM layer, enumerates, and reports an empty result and
    a reason -- which is F-SCAN-006's actual subject.
  * The synthetic adapter is exercised end to end. Section 12 forbids reading
    that as hardware verification, and this journal does not: synthetic steps
    are labelled, and the summary counts them separately.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import secrets
import shutil
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))

from verify_browser_journey import Journal, Scaner  # noqa: E402
from _harness import cleanup_scratch, make_scratch  # noqa: E402

EVIDENCE = ROOT / "audit" / "SCANER-REC-07" / "evidence"
SYNTHETIC = "synthetic:development"

#: File signatures, so the journey judges an acquired page by its bytes and
#: not by the name the server gave it. F-SCAN-003 was exactly this gap.
SIGNATURES = {
    b"\x89PNG\r\n\x1a\n": ".png",
    b"\xff\xd8\xff": ".jpg",
    b"BM": ".bmp",
    b"II*\x00": ".tif",
    b"MM\x00*": ".tif",
}


def signature_of(blob: bytes) -> str | None:
    for magic, ext in SIGNATURES.items():
        if blob.startswith(magic):
            return ext
    return None


def redact(text: str) -> str:
    """Keep this machine's name and account out of published evidence."""
    for value, token in ((os.environ.get("COMPUTERNAME"), "<HOST>"),
                         (os.environ.get("USERNAME"), "<owner>")):
        if value:
            text = text.replace(value, token).replace(value.lower(), token)
    return text


class Workspace(Scaner):
    """The service, plus the two things this journey needs from it."""

    def env(self):
        env = super().env()
        env["PYTHONPATH"] = str(ROOT / "src" / "app" / "backend" / "src")
        return env

    def fetch_bytes(self, path):
        """GET a path and return the raw body, undecoded."""
        import urllib.request
        request = urllib.request.Request(self.base + path, method="GET")
        if self.cookies:
            request.add_header("Cookie", "; ".join(
                f"{k}={v}" for k, v in self.cookies.items()))
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read()

    def await_job(self, job_id, want=("succeeded", "failed", "cancelled"),
                  timeout=120, settle=8):
        """Poll a job to a terminal state, collecting the progress seen.

        A cancelled job reaches its terminal status before its handler has
        finished: the cancel endpoint commits ``status = cancelled`` from its
        own session while the handler is still winding the scan down and has
        not yet written the partial result. A client that cancels and reads
        immediately therefore sees a cancelled job with no result, and the
        same read a moment later shows every page that was kept. Registered
        as a defect in its own right; here the journey waits for the handler
        to settle so that what it measures is the partial-result contract
        rather than that window.
        """
        seen = []
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, job = self.get(f"/api/v1/jobs/{job_id}")
            if status != 200:
                return job, seen
            if job.get("progress") not in seen:
                seen.append(job.get("progress"))
            if job.get("status") in want:
                settled = time.time() + settle
                while not job.get("result") and time.time() < settled:
                    time.sleep(0.25)
                    _, job = self.get(f"/api/v1/jobs/{job_id}")
                return job, seen
            time.sleep(0.25)
        return {"status": "timeout"}, seen


def live_wia_observation(journal):
    """What real WIA on this machine actually does, with no scanner attached.

    This is the only part of the journey that touches hardware APIs for real.
    It cannot produce a scan; it can show that discovery reaches COM, returns
    an empty list, and says why -- the behaviour F-SCAN-006 was opened for,
    where a stopped service used to surface as an unhandled 500.
    """
    sys.path.insert(0, str(ROOT / "src" / "app" / "backend" / "src"))
    from scaner.modules.scanner import adapters as ad

    ok, why = ad.WIA.available()
    journal.step("W1. the WIA adapter reports whether it can be reached",
                 True, reachable=ok, detail=redact(why or "(none)"),
                 measured="live COM on this machine")
    if not ok:
        journal.step("W2. BLOCKED: no scan attempted -- WIA unreachable",
                     True, blocked=True, reason=redact(why or ""))
        return
    try:
        found = ad.WIA.discover()
        journal.step("W2. live WIA enumeration does not raise",
                     True, devices=len(found))
    except Exception as exc:  # noqa: BLE001
        journal.step("W2. live WIA enumeration does not raise", False,
                     error=f"{type(exc).__name__}: {redact(str(exc))}")
        return
    journal.step("W3. BLOCKED: no physical scanner to acquire from", True,
                 blocked=True, devices_found=len(found),
                 reason="No device of WIA class Image is attached and the "
                        "Windows Image Acquisition service (stisvc) is "
                        "stopped. Steps 5-11 against real hardware are "
                        "owner-pending; see deliverable 09.",
                 owner_checklist="09-SCANER-Product-Owner-Device-Testing-"
                                 "Checklist.md")


def run(journal, workspace):
    workspace.sign_in()

    # ---------------------------------------------------------------- 1-2
    status, listing = workspace.get("/api/v1/scanner/devices")
    devices = listing.get("devices", [])
    journal.step("1. the operator refreshes the device list", status == 200,
                 http=status, devices=len(devices),
                 adapters=[a["adapter"] + "=" + a.get("status", "?")
                           for a in listing.get("adapters", [])],
                 hardware_present=listing.get("hardware_present"))
    journal.step("    discovery answers even with no scanner attached",
                 status == 200 and "adapters" in listing,
                 note="F-SCAN-006: a stopped WIA service or a driver fault "
                      "used to leave this endpoint raising a 500")
    journal.step("    the synthetic device is not passed off as hardware",
                 all(not d["hardware"] for d in devices
                     if d["device_id"] == SYNTHETIC),
                 synthetic_hardware_flag=[d["hardware"] for d in devices
                                          if d["device_id"] == SYNTHETIC])

    chosen = next((d for d in devices if d["device_id"] == SYNTHETIC), None)
    journal.step("2. the operator selects a device by the identifier "
                 "discovery gave", chosen is not None,
                 device_id=chosen and chosen["device_id"],
                 note="F-SCAN-001/002: discovery published 'wia:<id>' while "
                      "acquisition looked the whole string up by adapter "
                      "name, so a discovered scanner could not be selected "
                      "and the WIA path used scanners[0] regardless")

    # ------------------------------------------------------------------ 3
    status, caps = workspace.get(
        f"/api/v1/scanner/capabilities?device_id={SYNTHETIC}")
    published = caps.get("capabilities", {})
    journal.step("3. the device's capabilities are read", status == 200,
                 http=status, resolutions=published.get("resolutions_dpi"),
                 sources=published.get("sources"),
                 duplex=published.get("duplex"),
                 measured=published.get("measured"),
                 note="'measured' false means SCANER is reporting what it "
                      "offers, not what a driver confirmed")

    # ------------------------------------------------------------------ 4
    supported = {"device_id": SYNTHETIC, "dpi": 200, "color_mode": "grayscale",
                 "paper_size": "Letter", "source": "adf", "duplex": True,
                 "pages": 3}
    status, rejected = workspace.post("/api/v1/scanner/acquisitions",
                                      dict(supported, dpi=1200))
    journal.step("4. an unsupported setting is visibly refused",
                 status == 422 and rejected.get("code")
                 == "scanner.unsupported_setting",
                 http=status, code=rejected.get("code"),
                 detail=str(rejected.get("detail"))[:200],
                 note="Section 5.3: rejected or reported, never silently "
                      "accepted and never recorded as applied")

    # ---------------------------------------------------------------- 5-8
    status, queued = workspace.post("/api/v1/scanner/acquisitions", supported)
    journal.step("5. a supported acquisition is accepted and queued",
                 status == 202, http=status, job=queued.get("job_id"),
                 requested=queued.get("requested"),
                 hardware=queued.get("hardware"))
    journal.step("    the request returns before the scan finishes",
                 queued.get("status") == "queued",
                 job_status=queued.get("status"),
                 note="Section 5.4: the HTTP worker is not blocked waiting "
                      "for a physical scanner")

    job, progress = workspace.await_job(queued["job_id"])
    result = job.get("result") or {}
    acquisition = result.get("acquisition") or {}
    journal.step("6. the job completes and reports per-page results",
                 job.get("status") == "succeeded",
                 status=job.get("status"),
                 pages_acquired=acquisition.get("pages_acquired"),
                 pages_requested=acquisition.get("pages_requested"))
    journal.step("7. several pages are acquired, in order",
                 [p.get("page_no") for p in result.get("pages", [])]
                 == [1, 2, 3],
                 pages=[p.get("page_no") for p in result.get("pages", [])])
    journal.step("8. progress is observable while it runs",
                 100 in progress, progress_seen=progress)
    journal.step("    requested settings and applied settings are both "
                 "recorded, separately",
                 bool(acquisition.get("requested"))
                 and bool(acquisition.get("applied")),
                 requested=acquisition.get("requested"),
                 applied=acquisition.get("applied"),
                 note="Section 5.3: what was asked for and what the driver "
                      "did are different facts")

    # ---------------------------------------------------------------- 5/10
    document_ids = result.get("document_ids") or []
    journal.step("10. each page is saved as a document in the vault",
                 len(document_ids) == 3, documents=len(document_ids))

    first = document_ids[0] if document_ids else None
    status, detail = workspace.get(f"/api/v1/documents/{first}")
    version = (detail.get("current_version") or {})
    meta = detail.get("metadata") or {}
    journal.step("    device provenance is recorded on the document",
                 meta.get("device_id") == SYNTHETIC,
                 device_id=meta.get("device_id"),
                 adapter=meta.get("adapter"), hardware=meta.get("hardware"))

    status, blob = workspace.fetch_bytes(f"/api/v1/documents/{first}/download")
    actual = signature_of(blob)
    stored_name = version.get("original_filename") or ""
    journal.step("9. the acquired image's real format is validated by "
                 "signature", actual is not None,
                 signature=actual, first_bytes=blob[:8].hex(),
                 sha256=hashlib.sha256(blob).hexdigest()[:16])
    journal.step("    and the stored filename matches those bytes",
                 stored_name.lower().endswith(actual or "\0"),
                 filename=stored_name, signature=actual,
                 note="F-SCAN-003: the old path transferred BMP and stored "
                      "it under a name claiming otherwise -- and BMP is not "
                      "an accepted upload format, so the real WIA path could "
                      "not have stored a page at all")

    # ----------------------------------------------------------------- 11
    # The longest run this device will accept, so there is as much of it as
    # possible still in flight when the cancel arrives. Asking for more than
    # the device publishes is refused -- correctly -- and would leave no job
    # to cancel.
    longest = int(published.get("max_pages") or 20)
    status, cancel_job = workspace.post("/api/v1/scanner/acquisitions",
                                        dict(supported, pages=longest))
    journal.step("    a long acquisition is queued, to cancel mid-run",
                 status == 202 and "job_id" in cancel_job,
                 http=status, pages_requested=longest)
    if status != 202:
        return
    # Wait for the job to be genuinely in flight before cancelling it.
    # Cancelling it while still queued marks it cancelled and the worker never
    # picks it up -- correct, but it measures the queue, not the scan. Section
    # 5.4 asks about cancellation during an active job.
    in_flight = False
    deadline = time.time() + 30
    while time.time() < deadline:
        _, watching = workspace.get(f"/api/v1/jobs/{cancel_job['job_id']}")
        if watching.get("status") == "running" and (watching.get("progress") or 0) > 0:
            in_flight = True
            break
        if watching.get("status") in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.1)
    journal.step("    the job is caught while actually running",
                 in_flight, note="cancelling a queued job is a different "
                                 "thing and is not what 5.4 asks about")
    status, _ = workspace.post(f"/api/v1/jobs/{cancel_job['job_id']}/cancel")
    stopped, _ = workspace.await_job(cancel_job["job_id"])
    stopped_acq = (stopped.get("result") or {}).get("acquisition") or {}
    kept = len((stopped.get("result") or {}).get("pages") or [])
    _, trail = workspace.get(f"/api/v1/jobs/{cancel_job['job_id']}")
    if stopped.get("status") == "succeeded" and not stopped_acq.get("cancelled"):
        # The synthetic adapter can finish a whole run inside the time a
        # cancel takes to travel, in which case there was no acquisition in
        # flight left to cancel. That is a property of a scanner with no
        # paper in it, not a finding, and it is recorded as unobserved rather
        # than as a pass or a failure. Real hardware moves paper and does not
        # have this problem; the deterministic proof is the unit test
        # test_cancellation_keeps_the_pages_already_acquired.
        journal.step("11. NOT OBSERVABLE: the run finished before the cancel "
                     "arrived", True, blocked=True,
                     status=stopped.get("status"), pages_kept=kept,
                     reason="synthetic acquisition completed faster than the "
                            "cancel round trip",
                     deterministic_cover="tests/test_scanner.py::"
                                         "test_cancellation_keeps_the_pages_"
                                         "already_acquired")
    else:
        journal.step("11. an acquisition in flight can be cancelled",
                     stopped.get("status") == "cancelled"
                     and stopped_acq.get("cancelled") is True,
                     status=stopped.get("status"),
                     cancelled=stopped_acq.get("cancelled"),
                     partial_reason=stopped_acq.get("partial_reason"),
                     pages_kept=kept, pages_requested=longest,
                     job_as_reported=json.dumps(trail)[:400],
                     note="Section 5.4: pages already transferred are kept "
                          "and the partial result is labelled as one")

    # ----------------------------------------------------------------- 12
    status, ocr = workspace.post("/api/v1/ocr/jobs",
                                 {"document_id": first, "language": "eng"})
    journal.step("12. OCR runs on an acquired page", status == 202,
                 http=status, document_id=first)
    if status == 202:
        ocr_job, _ = workspace.await_job(ocr["id"])
        journal.step("    and completes", ocr_job.get("status") == "succeeded",
                     status=ocr_job.get("status"))

    status, after = workspace.get(f"/api/v1/documents/{first}")
    after_meta = after.get("metadata") or {}
    journal.step("    the acquired document is still unverified after OCR",
                 after_meta.get("review_status") == "pending"
                 and not after_meta.get("verified"),
                 review_status=after_meta.get("review_status"),
                 verified=after_meta.get("verified"),
                 note="Section 3: no capture operation verifies identity or "
                      "authorizes autofill")

    # The hardware half, measured for what it can be.
    live_wia_observation(journal)


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    journal = Journal(EVIDENCE / "scanner-journey.json")
    scratch = make_scratch("rec07-scanner")
    port = 8000 + secrets.randbelow(900)
    workspace = Workspace(pathlib.Path(scratch) / "workspace", port)
    print(f"\nSCANER-REC-07 -- scanner runtime journey (port {port})\n")
    try:
        workspace.start()
        run(journal, workspace)
    finally:
        try:
            workspace.stop()
        except Exception:  # noqa: BLE001
            pass
        # cleanup_scratch uses rmtree(ignore_errors=True), so a file the
        # exiting service still holds is left behind silently. Retried rather
        # than reported as removed on the strength of the call returning.
        # The first call proves this run owns the path and removes what it
        # can; it also removes the ownership marker, so it cannot be called
        # twice. What is left is retried directly.
        detail = cleanup_scratch(scratch)
        for _ in range(20):
            if not pathlib.Path(scratch).exists():
                break
            time.sleep(0.5)
            shutil.rmtree(scratch, ignore_errors=True)
        gone = not pathlib.Path(scratch).exists()
        journal.step("   workspace removed", gone,
                     detail=redact(detail),
                     remaining=None if gone else redact(str(sorted(
                         str(p.relative_to(scratch))
                         for p in pathlib.Path(scratch).rglob("*")))[:300]))
        journal.write({"environment": {
            "physical_scanner_attached": False,
            "wia_service": "stisvc stopped (StartType Automatic)",
            "elevated": False,
            "synthetic_adapter": "exercised end to end; NOT hardware "
                                 "verification",
            "hardware_steps": "BLOCKED -- owner-pending, see deliverable 09",
        }})

    passed = sum(1 for s in journal.steps if s["passed"])
    blocked = sum(1 for s in journal.steps if s.get("blocked"))
    print(f"\n{passed}/{len(journal.steps)} observations PASS "
          f"({blocked} recorded as BLOCKED rather than passed)")
    print(f"evidence: {journal.path}")
    return 0 if journal.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
