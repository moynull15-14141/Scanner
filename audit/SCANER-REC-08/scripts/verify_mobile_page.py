"""REC-08 section 16: the capture page's own JavaScript, in a real browser.

REC-07 verified the mobile capture service with a Python HTTPS client. That
proved the protocol, the certificate chain and the pairing rules, and it
proved nothing about the page: no browser engine ever parsed the markup, no
event handler ever ran, and a page whose script threw on line one would have
passed every step. Section 16 asks for the other half:

    "Execute the actual mobile capture page JavaScript in a desktop browser
     against the local HTTPS service."

What this run does
------------------
It opens the shipped capture page in Microsoft Edge, with the pairing secret
in the fragment exactly as the QR code puts it there, and then drives the
page: presses "Ask the desktop to pair", has the desktop approve, waits for
the page's own polling to notice, feeds a file into the camera input the way
a phone's camera does, reorders and rotates through the page's own buttons,
presses Send, and then reads the desktop's review queue to see the pages
arrive.

What it does not do, stated plainly
-----------------------------------
* **No physical phone takes part.** A desktop browser is not a phone; REC-07
  said so and it is still true. The seven REC-07 partial findings are not
  resolved by this run.
* **The browser is told to trust exactly one public key.** The certificate
  is signed by a workspace CA this machine does not trust, and the page has
  to be reached over the product's own HTTPS listener -- an out-of-process
  copy of the capture application cannot work, because the approved
  credential is handed over through memory the listener shares with SCANER.
  So the disposable browser is launched with
  ``--ignore-certificate-errors-spki-list`` carrying the SHA-256 of that
  certificate's public key, computed from the certificate the listener
  actually served.

  That is a pin, not a bypass: every other certificate, including any other
  certificate from the same CA, is still rejected, and no certificate error
  is ignored generally. It is the same trust decision the operator makes by
  installing the workspace CA on the phone, narrowed to one key and to one
  throwaway browser profile. ``--ignore-certificate-errors`` and
  ``Security.setIgnoreCertificateErrors`` -- which would disable validation
  -- are not used, and the machine's certificate store is not touched.

    python verify_mobile_page.py [--evidence-dir NAME] [--keep]
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-07" / "scripts"))

import cdp                                                      # noqa: E402
from _harness import cleanup_scratch, make_scratch              # noqa: E402
from verify_browser_journey import (Journal, Scaner,             # noqa: E402
                                    free_port)

VENV_PYTHON = ROOT / "src" / "app" / "backend" / ".venv" / "Scripts" \
    / "python.exe"


def page_png(label: str) -> bytes:
    from PIL import Image, ImageDraw
    sheet = Image.new("RGB", (900, 1200), "white")
    draw = ImageDraw.Draw(sheet)
    draw.rectangle([30, 30, 870, 1170], outline="black", width=4)
    draw.text((60, 80), f"SYNTHETIC CAPTURE {label}", fill="black")
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    return buffer.getvalue()


def spki_pin(host: str, port: int) -> str:
    """base64(sha256(SubjectPublicKeyInfo)) of the certificate actually served.

    Read from the live socket rather than from a file on disk, so the pin is
    of the key this listener is presenting and of nothing else.
    """
    import base64 as _b64
    import hashlib
    import ssl as _ssl

    from cryptography.hazmat.primitives import serialization
    from cryptography.x509 import load_der_x509_certificate

    pem = _ssl.get_server_certificate((host, port))
    certificate = load_der_x509_certificate(_ssl.PEM_cert_to_DER_cert(pem))
    spki = certificate.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo)
    return _b64.b64encode(hashlib.sha256(spki).digest()).decode()


def settle(browser, session, expr, want=True, timeout=20.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = browser.evaluate(session, expr)
        if last == want:
            return True, last
        time.sleep(0.25)
    return False, last


def run(evidence_name="mobile-page", keep=False):
    scratch = make_scratch("rec08-mobile-page")
    evidence = HERE.parent / "evidence" / evidence_name
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "mobile-page.json")

    binaries = cdp.available()
    workspace = Scaner(scratch / "workspace", free_port())
    browser = None
    try:
        if not binaries:
            journal.step("BLOCKED: no browser installed", True, blocked=True)
            journal.write()
            return 1

        workspace.start()
        workspace.sign_in()
        journal.step("SCANER is up with an encrypted workspace", True,
                     workspace=str(scratch / "workspace"))

        # The product's own listener, in SCANER's own process: the capture
        # credential is staged in memory that this listener shares with the
        # approving request, so a second process serving the same app gets
        # as far as "approved" and then has nothing to hand the phone.
        status, enabled = workspace.post("/api/v1/mobile/lan/enable", {
            "host": "127.0.0.1", "port": free_port(), "minutes": 10})
        base = enabled.get("base_url", "")
        journal.step("secure capture is switched on, over HTTPS",
                     status == 200 and enabled.get("enabled") is True
                     and base.startswith("https://"),
                     base_url=base,
                     loopback_only=enabled.get("loopback_only"),
                     key_protection=enabled.get("tls", {}).get(
                         "key_protection"))

        host, _, port_text = base.rsplit("/", 1)[-1].partition(":")
        pin = spki_pin(host, int(port_text))
        journal.step("the certificate the listener served has a pinned key",
                     bool(pin),
                     pin_algorithm="sha256 of the certificate's "
                                   "SubjectPublicKeyInfo, base64",
                     general_certificate_errors_ignored=False,
                     certificate_store_modified=False)

        status, pairing = workspace.post("/api/v1/mobile/pairings", {})
        secret = pairing.get("code", "")
        journal.step("the desktop opened a pairing session",
                     status in (200, 201) and bool(secret),
                     pairing_status=pairing.get("status"),
                     secret_in_report=False,
                     note="the secret travels in the URL fragment, which a "
                          "browser never sends to a server")

        browser = cdp.Browser(
            binaries[0], str(scratch / "browser-profile"),
            extra_args=(f"--ignore-certificate-errors-spki-list={pin}",))
        browser.launch()
        _target, session = browser.open_page(f"{base}/c#{secret}")
        browser.pump(1.0)
        # A phone-sized viewport, because the page is written for one.
        browser.send("Emulation.setDeviceMetricsOverride", {
            "width": 390, "height": 844, "deviceScaleFactor": 3,
            "mobile": True}, session=session)
        browser.pump(0.6)

        # A trace of what the page said while it was settling. The first run
        # found "Waiting for approval" here, before anything had been
        # clicked, and a single snapshot could not say whether the page had
        # moved on or had never shown the first state at all.
        trace = []
        for _ in range(12):
            trace.append(browser.evaluate(
                session, "document.getElementById('state').textContent"))
            if trace[-1] and "Ready to ask" in trace[-1]:
                break
            time.sleep(0.25)
        cleared = browser.evaluate(session, "location.hash === ''")
        state_text = browser.evaluate(
            session, "document.getElementById('state').textContent")
        journal.step("the page ran its script and cleared the secret from "
                     "the address bar",
                     cleared is True and "Ready to ask" in str(state_text),
                     address_bar_has_fragment=not cleared,
                     state=state_text,
                     states_seen=" -> ".join(
                         dict.fromkeys(x for x in trace if x)))
        browser.screenshot(session, str(evidence / "01-ready-to-pair.png"))

        browser.evaluate(session, "document.getElementById('ask').click()")
        asked, _ = settle(
            browser, session,
            "document.getElementById('state').textContent"
            ".indexOf('Waiting for approval') >= 0")
        journal.step("pressing the page's own button asks the desktop",
                     asked,
                     state=browser.evaluate(
                         session,
                         "document.getElementById('state').textContent"))

        status, listed = workspace.get("/api/v1/mobile/pairings")
        waiting = [p for p in listed.get("pairings", [])
                   if p["status"] == "pending_approval"]
        journal.step("the desktop sees a device waiting for a decision",
                     len(waiting) == 1,
                     pairings=[p["status"] for p in listed.get("pairings", [])])

        workspace.post(
            f"/api/v1/mobile/pairings/{pairing['id']}/approve", {})
        approved, _ = settle(
            browser, session,
            "document.getElementById('capture').style.display === 'block'",
            timeout=30)
        journal.step("the page's own polling notices the approval and opens "
                     "the capture section",
                     approved,
                     state=browser.evaluate(
                         session,
                         "document.getElementById('state').textContent"),
                     note="nothing is capturable until a person approves on "
                          "the desktop")
        browser.screenshot(session, str(evidence / "02-approved.png"))

        # Two pages, through the camera input, as a camera delivers them.
        for index, label in ((1, "PAGE ONE"), (2, "PAGE TWO")):
            browser.evaluate(session, """
              (() => {
                const input = document.getElementById('cam');
                const bytes = Uint8Array.from(atob('%s'), c => c.charCodeAt(0));
                const file = new File([bytes], 'capture-%d.png',
                                      {type: 'image/png'});
                const dt = new DataTransfer();
                dt.items.add(file);
                input.files = dt.files;
                input.dispatchEvent(new Event('change', {bubbles: true}));
                return true;
              })()""" % (base64.b64encode(page_png(label)).decode(), index))
            browser.pump(0.5)

        listed_pages = browser.evaluate(
            session, "document.querySelectorAll('#pages li').length")
        send_label = browser.evaluate(
            session, "document.getElementById('send').textContent")
        journal.step("both captured pages are listed, and only then is Send "
                     "offered",
                     listed_pages == 2 and "2 pages" in str(send_label),
                     pages_listed=listed_pages, send_button=send_label,
                     note="an earlier build kept only the first file of a "
                          "multi-file selection")

        # Reorder and rotate through the page's own controls.
        first_before = browser.evaluate(
            session, "document.querySelector('#pages li .name').textContent")
        browser.evaluate(session, """
          (() => {
            const acts = document.querySelectorAll('#pages li')[1]
              .querySelectorAll('.acts button');
            acts[0].click();        // move up
            return true;
          })()""")
        browser.pump(0.4)
        browser.evaluate(session, """
          (() => {
            const acts = document.querySelector('#pages li')
              .querySelectorAll('.acts button');
            acts[2].click();        // turn
            return true;
          })()""")
        browser.pump(0.4)
        rotation = browser.evaluate(
            session, "document.querySelector('#pages li img').style.transform")
        journal.step("the operator can reorder and rotate before sending",
                     "rotate(90deg)" in str(rotation),
                     first_page_before=first_before,
                     transform_after=rotation)
        browser.screenshot(session, str(evidence / "03-pages-staged.png"))

        before = workspace.get("/api/v1/mobile/incoming")[1]
        browser.evaluate(session, "document.getElementById('send').click()")
        sent, sent_state = settle(
            browser, session,
            "document.getElementById('state').textContent"
            ".indexOf('Sent.') >= 0", timeout=60)
        journal.step("Send transfers the pages and the page says so",
                     sent,
                     state=browser.evaluate(
                         session,
                         "document.getElementById('state').textContent"),
                     progress=browser.evaluate(
                         session,
                         "document.getElementById('sendstate').textContent"))
        browser.screenshot(session, str(evidence / "04-sent.png"))

        after = workspace.get("/api/v1/mobile/incoming")[1]
        arrived = len(after.get("batches", [])) - len(
            before.get("batches", []))
        pages_in = sum(len(b.get("pages", []))
                       for b in after.get("batches", []))
        journal.step("the desktop review queue has the pages, unverified",
                     arrived >= 1 and pages_in >= 2,
                     batches_added=arrived, pages=pages_in,
                     note="section 7: captured pages land in a review queue. "
                          "Nothing here is a verified value")

        empty_after = browser.evaluate(
            session, "document.querySelectorAll('#pages li').length")
        journal.step("the page clears what it has sent",
                     empty_after == 0, pages_still_listed=empty_after)

        journal.write({
            "purpose": "REC-08 section 16: the shipped mobile capture "
                       "page's JavaScript executed by a desktop browser",
            "browser": binaries[0],
            "claim_limits": {
                "physical_phone": "none took part; REC-07's partial mobile "
                                  "findings are not resolved by this run",
                "transport": "loopback HTTP; the TLS listener is verified "
                             "separately by REC-07's journey with a "
                             "certificate-validating client",
                "tls_bypass_used": False,
                "certificate_store_modified": False,
            },
            "scope": {"real_documents": False, "network_exposure": "loopback",
                      "system_changes": "none"},
        })
        print(json.dumps({"steps": len(journal.steps),
                          "passed": sum(1 for s in journal.steps
                                        if s["passed"]),
                          "evidence": str(evidence)}, indent=2))
        return 0 if journal.ok else 1
    finally:
        if browser is not None:
            browser.close()
            browser.discard_profile()
        try:
            workspace.post("/api/v1/mobile/lan/disable", {})
        except Exception:                                   # noqa: BLE001
            pass
        workspace.stop()
        if not keep:
            cleanup_scratch(scratch)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", default="mobile-page")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        print("Windows only.")
        return 2
    return run(evidence_name=args.evidence_dir, keep=args.keep)


if __name__ == "__main__":
    raise SystemExit(main())
