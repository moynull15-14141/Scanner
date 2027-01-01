"""The mobile capture journey against a real TLS listener (REC-07 s10).

What this proves, exactly:

* The capture service is a real HTTPS listener on a real socket. The client
  here validates its certificate against the workspace CA, with
  verification **on** -- and the run also shows that the same connection
  fails when the CA is not trusted, which is how you know the verification
  is doing something.
* The QR code is a real QR code: rendered by the API, decoded by OpenCV,
  and the URL that comes out is the URL the phone would open.
* Pairing, approval, transfer, review and revocation behave as section 6
  and section 7 require, over that connection.

What this does not prove, and is recorded as blocked rather than claimed:

* **No physical phone took part.** The client is a Python HTTPS client, not
  a mobile browser, and no camera was used. Section 10 forbids substituting
  an emulator for physical hardware evidence, so this is not phone
  evidence. Deliverable 09 is the checklist for the owner to do that part.
* The listener is bound to loopback. Binding to the LAN address is
  implemented and refused by this machine's firewall on a Public network
  profile, which needs an elevation this run does not take.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import pathlib
import ssl
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))
sys.path.insert(0, str(ROOT / "src" / "app" / "backend" / "src"))

from _harness import cleanup_scratch, make_scratch            # noqa: E402
from verify_browser_journey import Journal, Scaner             # noqa: E402

PHONE_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")
CAPTURE_PORT = 18443


class Workspace(Scaner):
    """SCANER with a stable key set and a one-minute capture window.

    The short window is so the expiry observation can wait for a real
    expiry rather than editing a timestamp in the database to simulate one.
    Sixty seconds of waiting buys an observation about the clock the
    product actually reads.
    """

    def env(self):
        if getattr(self, "_fixed_env", None) is None:
            env = super().env()
            env["SCANER_CAPTURE_TTL_MINUTES"] = "1"
            self._fixed_env = env
        return dict(self._fixed_env)

    def fetch_bytes(self, path, *, method="GET", body=None):
        """Fetch a binary body. The base class decodes everything as text."""
        payload = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=payload,
                                         method=method)
        if payload is not None:
            request.add_header("Content-Type", "application/json")
        if self.cookies:
            request.add_header("Cookie", "; ".join(
                f"{k}={v}" for k, v in self.cookies.items()))
        if self.csrf:
            request.add_header("x-csrf-token", self.csrf)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()


def page_bytes(label: str, *, size=(900, 1200), fmt="PNG") -> bytes:
    """A synthetic page. Never a real document, and it says so."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([(20, 20), (size[0] - 20, size[1] - 20)], outline="black",
                   width=3)
    draw.text((60, 60), "SYNTHETIC CAPTURE -- NOT A REAL DOCUMENT",
              fill="black")
    draw.text((60, 100), label, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


class Phone:
    """An HTTPS client that validates the certificate it is given.

    Not a phone. Named for the role it plays in the journey, and every
    observation it produces is labelled as client evidence rather than
    device evidence.
    """

    def __init__(self, base_url: str, ca_file: str):
        self.base = base_url.rstrip("/")
        self.ca_file = ca_file
        context = ssl.create_default_context(cafile=ca_file)
        # Stated rather than assumed: this is the default, and the point of
        # the run is that it is never turned off.
        context.check_hostname = True
        context.verify_mode = ssl.CERT_REQUIRED
        self.context = context
        self.credential: str | None = None

    def _open(self, request, *, context=None):
        return urllib.request.urlopen(request,
                                      context=context or self.context,
                                      timeout=20)

    def call(self, method, path, *, body=None, headers=None, raw=None):
        payload = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        request = urllib.request.Request(self.base + path, data=payload,
                                         method=method)
        request.add_header("user-agent", PHONE_UA)
        if raw is None and payload is not None:
            request.add_header("content-type", "application/json")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with self._open(request) as response:
                text = response.read().decode()
                return response.status, (json.loads(text) if text else {})
        except urllib.error.HTTPError as exc:
            text = exc.read().decode()
            try:
                return exc.code, json.loads(text)
            except ValueError:
                return exc.code, {"body": text[:200]}
        except (urllib.error.URLError, ConnectionResetError, OSError) as exc:
            # A server that refuses a body mid-upload stops reading it and
            # closes the connection, so the sender's next write fails. That
            # is the refusal arriving, not a missing one: the alternative --
            # draining the rest of an oversized body so a tidy 413 can be
            # written -- is the resource exhaustion the limit exists to
            # prevent. Recorded as its own status so the journey can tell
            # the two apart.
            return 499, {"code": "connection_closed_by_server",
                         "detail": type(
                             getattr(exc, "reason", exc)).__name__}

    def get_text(self, path):
        request = urllib.request.Request(self.base + path)
        request.add_header("user-agent", PHONE_UA)
        with self._open(request) as response:
            return response.status, response.read().decode()


def run(keep: bool = False) -> int:
    scratch = make_scratch("rec07-mobile")
    evidence = HERE.parent / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "mobile-journey.json")

    workspace = Workspace(scratch / "workspace", 18431)
    service = None
    try:
        # start() runs the migration itself, with the environment it just
        # fixed; calling migrate() first would run it without one.
        workspace.start()
        journal.step("1. SCANER starts with its workspace encrypted", True,
                     health=workspace.get("/api/v1/health")[1].get("status"))
        workspace.sign_in()

        # --- 1. enable secure LAN capture --------------------------------
        status, body = workspace.post("/api/v1/mobile/lan/enable", {
            "host": "127.0.0.1", "port": CAPTURE_PORT, "minutes": 5})
        journal.step("2. the operator switches on secure capture",
                     status == 200 and body.get("enabled") is True,
                     http=status, base_url=body.get("base_url"),
                     loopback_only=body.get("loopback_only"),
                     key_protection=body.get("tls", {}).get("key_protection"),
                     window_seconds=body.get("seconds_remaining"))
        service = body
        base_url = body["base_url"]

        journal.step("   it is HTTPS, not HTTP",
                     base_url.startswith("https://"), base_url=base_url)

        # The CA the operator would install on the phone.
        ca_path = scratch / "scaner-capture-ca.crt"
        status, ca_bytes = workspace.fetch_bytes(
            "/api/v1/mobile/ca-certificate")
        ca_path.write_bytes(ca_bytes)
        journal.step("   the CA certificate is served for the operator to "
                     "install",
                     status == 200
                     and ca_bytes.startswith(b"-----BEGIN CERTIFICATE-----"),
                     http=status, bytes=len(ca_bytes))
        journal.step("   and the CA private key is not served",
                     b"PRIVATE KEY" not in ca_bytes)

        phone = Phone(base_url, str(ca_path))

        # --- certificate verification is real ----------------------------
        untrusting = ssl.create_default_context()
        failed_without_ca = False
        reason = ""
        try:
            request = urllib.request.Request(base_url + "/api/health")
            urllib.request.urlopen(request, context=untrusting, timeout=10)
        except Exception as exc:                      # noqa: BLE001
            failed_without_ca = True
            reason = type(exc).__name__
        journal.step("   a client that does not trust the CA is refused",
                     failed_without_ca, refusal=reason,
                     why="proves the trusted run is verifying, not ignoring")

        status, health = phone.call("GET", "/api/health")
        journal.step("   a client that does trust the CA connects",
                     status == 200, http=status, service=health)

        # --- plaintext is not served -------------------------------------
        plaintext_refused = False
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{CAPTURE_PORT}/api/health", timeout=5)
        except Exception as exc:                      # noqa: BLE001
            plaintext_refused = True
            reason = type(exc).__name__
        journal.step("   plaintext HTTP is not served on the capture port",
                     plaintext_refused, refusal=reason)

        # --- 2. the QR code ----------------------------------------------
        status, pairing = workspace.post("/api/v1/mobile/pairings")
        journal.step("3. a pairing session is opened",
                     status == 201 and pairing.get("status")
                     == "awaiting_device",
                     http=status, pairing_status=pairing.get("status"),
                     expires_in_minutes=pairing.get("expires_in_minutes"))
        secret = pairing["capture_url"].split("#", 1)[1]

        status, png_bytes = workspace.fetch_bytes(
            f"/api/v1/mobile/pairings/{pairing['id']}/qr.png",
            method="POST", body={"code": secret})
        decoded = ""
        if png_bytes[:8] == b"\x89PNG\r\n\x1a\n":
            import cv2
            import numpy as np
            array = cv2.imdecode(np.frombuffer(png_bytes, np.uint8),
                                 cv2.IMREAD_GRAYSCALE)
            decoded, _points, _s = cv2.QRCodeDetector().detectAndDecode(array)
        journal.step("4. the QR code decodes, in an independent decoder",
                     decoded == pairing["capture_url"],
                     decoder="opencv QRCodeDetector",
                     decoded_matches_capture_url=decoded
                     == pairing["capture_url"],
                     scheme=decoded.split(":")[0] if decoded else "",
                     png_bytes=len(png_bytes))
        # The real code is decoded above and then left in memory. What gets
        # published is the same renderer's output over a stand-in payload of
        # the same length: it shows that the QR endpoint produces a readable
        # code without putting a working pairing secret -- even a dead one
        # from a deleted workspace -- into a public repository.
        stand_in = (decoded.split("#", 1)[0] + "#"
                    + "REDACTED-PAIRING-SECRET-NOT-A-REAL-CODE")
        from scaner.core import qr as qr_module
        (evidence / "pairing-qr.png").write_bytes(qr_module.to_png(stand_in))
        journal.step("   the published QR evidence carries no live secret",
                     secret not in stand_in, published_payload=stand_in)

        journal.step("   the secret is in the fragment, not the path",
                     secret not in decoded.split("#", 1)[0],
                     path=decoded.split("#", 1)[0])

        # --- 3. the capture page -----------------------------------------
        status, page = phone.get_text("/c")
        journal.step("5. the capture page loads over HTTPS",
                     status == 200 and "SCANER mobile capture" in page,
                     http=status, bytes=len(page),
                     reads_fragment="location.hash" in page,
                     clears_url="history.replaceState" in page)

        # --- 4. the device asks, 5. the operator approves -----------------
        status, asked = phone.call("POST", "/api/pair/request",
                                   body={"code": secret})
        journal.step("6. the device asks to pair",
                     status == 200
                     and asked.get("status") == "pending_approval",
                     http=status, device_label=asked.get("device_label"),
                     waiting_for=asked.get("waiting_for"))

        status, claimed = phone.call("POST", "/api/pair/claim",
                                     body={"code": secret})
        journal.step("   before approval the device gets no credential",
                     status == 200 and claimed.get("approved") is False
                     and "capture_credential" not in claimed,
                     http=status, approved=claimed.get("approved"))

        status, listed = workspace.get("/api/v1/mobile/pairings")
        waiting = [p for p in listed.get("awaiting_approval", [])
                   if p["id"] == pairing["id"]]
        journal.step("7. the desktop independently sees the request",
                     bool(waiting),
                     device_label=waiting[0]["device_label"] if waiting
                     else None,
                     requested_at=waiting[0]["requested_at"] if waiting
                     else None)

        status, approved = workspace.post(
            f"/api/v1/mobile/pairings/{pairing['id']}/approve")
        journal.step("8. the operator approves this device",
                     status == 200 and approved.get("status") == "approved"
                     and approved.get("credential_returned") is False,
                     http=status,
                     credential_in_desktop_response=approved.get(
                         "credential_returned"))

        status, claimed = phone.call("POST", "/api/pair/claim",
                                     body={"code": secret})
        phone.credential = claimed.get("capture_credential")
        journal.step("   the device collects its capture credential once",
                     status == 200 and bool(phone.credential),
                     http=status,
                     credential_length=len(phone.credential or ""))
        status, again = phone.call("POST", "/api/pair/claim",
                                   body={"code": secret})
        journal.step("   and cannot collect it twice",
                     again.get("credential_already_collected") is True,
                     second_claim=again)

        journal.step("   the QR secret alone cannot transfer a page",
                     phone.call("POST", "/api/batches",
                                body={"pages": 1},
                                headers={"x-scaner-capture": secret})[0]
                     == 401,
                     why="a QR code is not permission to access the vault")

        head = {"x-scaner-capture": phone.credential}

        # --- 6. capture several pages ------------------------------------
        status, batch = phone.call("POST", "/api/batches",
                                   body={"pages": 3}, headers=head)
        batch_id = batch.get("batch_id", "")
        journal.step("9. a three-page transfer is opened", status == 200,
                     http=status, declared_pages=batch.get("declared_pages"))

        sent = {}
        for page_no, label in ((1, "page one"), (2, "page two"),
                               (3, "page three")):
            data = page_bytes(label)
            status, result = phone.call(
                "PUT", f"/api/batches/{batch_id}/pages/{page_no}",
                raw=data, headers=dict(head, **{
                    "content-type": "image/png",
                    "x-scaner-filename": f"{label.replace(' ', '-')}.png"}))
            sent[page_no] = result.get("document_id")
            journal.step(f"   page {page_no} transfers", status == 200,
                         http=status, bytes=len(data),
                         document_id=result.get("document_id"))

        # --- 7. retake and reorder ---------------------------------------
        status, retake = phone.call(
            "PUT", f"/api/batches/{batch_id}/pages/2",
            raw=page_bytes("page two, retaken", size=(901, 1201)),
            headers=dict(head, **{"content-type": "image/png"}))
        journal.step("10. retaking page two replaces page two",
                     status == 200 and retake.get("replaced_count") == 1
                     and retake.get("document_id") != sent[2],
                     http=status, replaced_count=retake.get("replaced_count"),
                     new_document=retake.get("document_id") != sent[2])
        sent[2] = retake.get("document_id")

        status, order = phone.call("POST", f"/api/batches/{batch_id}/order",
                                   body={"order": [3, 1, 2]}, headers=head)
        journal.step("11. the operator reorders the pages", status == 200,
                     http=status, applied=order.get("order"))

        status, view = workspace.get(f"/api/v1/mobile/incoming/{batch_id}")
        ordered = [p["document_id"] for p in view.get("pages", [])]
        journal.step("    and the new order is what the desktop sees",
                     ordered == [sent[3], sent[1], sent[2]],
                     expected=[sent[3], sent[1], sent[2]], actual=ordered)

        # --- negative: a page outside the batch ---------------------------
        journal.step("    a page outside the declared range is refused",
                     phone.call("PUT",
                                f"/api/batches/{batch_id}/pages/9",
                                raw=page_bytes("nope"),
                                headers=dict(head, **{
                                    "content-type": "image/png"}))[0] == 422)

        # --- negative: oversized, declared and chunked --------------------
        status, _ = phone.call(
            "PUT", f"/api/batches/{batch_id}/pages/1", raw=b"x",
            headers=dict(head, **{"content-length": str(13 * 1024 * 1024)}))
        journal.step("    an oversized page is refused on its declared size",
                     status == 413, http=status)

        big = b"\x00" * (13 * 1024 * 1024)
        status, why = phone.call(
            "PUT", f"/api/batches/{batch_id}/pages/1", raw=big,
            headers=dict(head, **{"content-type": "image/png"}))
        journal.step("    and an oversized body is cut while being read",
                     status in (413, 499), http=status,
                     sent_bytes=len(big), outcome=why.get("code"),
                     note="413 when the server can still answer, connection "
                          "closed when it stopped reading first; both are "
                          "the limit being enforced during the read")

        # The page that survived all that is still page one.
        status, view = workspace.get(f"/api/v1/mobile/incoming/{batch_id}")
        journal.step("    and the batch is unharmed by the refusals",
                     len(view.get("pages", [])) == 3,
                     pages=len(view.get("pages", [])))

        status, _ = phone.call(
            "PUT", f"/api/batches/{batch_id}/pages/1",
            raw=b"GIF89a" + b"\x00" * 64,
            headers=dict(head, **{"content-type": "image/png"}))
        journal.step("    an unsupported format is refused by signature",
                     status in (415, 422), http=status)

        # --- 8. transfer --------------------------------------------------
        status, done = phone.call("POST",
                                  f"/api/batches/{batch_id}/complete",
                                  headers=head)
        journal.step("12. the transfer is completed",
                     status == 200 and done.get("status") == "complete",
                     http=status, message=done.get("message"))

        # --- 9. review on the desktop -------------------------------------
        status, queue = workspace.get("/api/v1/mobile/incoming")
        entry = next((b for b in queue.get("batches", [])
                      if b["batch_id"] == batch_id), {})
        journal.step("13. it appears in the desktop review queue",
                     bool(entry) and entry.get("received_pages") == 3,
                     received_pages=entry.get("received_pages"),
                     device=entry.get("provenance", {}).get("device_label"),
                     approved_at=entry.get("provenance", {}).get(
                         "approved_at"),
                     captured_at=entry.get("created_at"),
                     verified=entry.get("verified"))
        journal.step("    and it is not verified by arriving",
                     entry.get("verified") is False)

        # --- 10. accept into the vault ------------------------------------
        status, accepted = workspace.post(
            f"/api/v1/mobile/incoming/{batch_id}/accept",
            {"note": "synthetic pages, legible"})
        journal.step("14. the operator accepts it into the vault",
                     status == 200 and accepted.get("status") == "accepted",
                     http=status)

        first = accepted.get("pages", [{}])[0].get("document_id")
        status, document = workspace.get(f"/api/v1/documents/{first}")
        meta = document.get("metadata", {})
        journal.step("    the page is in the document pipeline",
                     document.get("document_type") == "scan"
                     and meta.get("review_status") == "accepted",
                     document_type=document.get("document_type"),
                     review_status=meta.get("review_status"))
        journal.step("    and is still unverified, and attached to nobody",
                     meta.get("verified") is False
                     and "profile_id" not in meta,
                     verified=meta.get("verified"),
                     attached_to_profile="profile_id" in meta)

        # The bytes survived the round trip intact.
        status, fetched = workspace.fetch_bytes(
            f"/api/v1/documents/{first}/download")
        expected = hashlib.sha256(page_bytes("page three")).hexdigest()
        actual = hashlib.sha256(fetched).hexdigest()
        journal.step("    the stored page is byte-identical to what was sent",
                     actual == expected,
                     sha256_matches=actual == expected)

        # --- 11. expiry ----------------------------------------------------
        status, second = workspace.post("/api/v1/mobile/pairings")
        second_secret = second["capture_url"].split("#", 1)[1]
        phone.call("POST", "/api/pair/request", body={"code": second_secret})
        workspace.post(f"/api/v1/mobile/pairings/{second['id']}/approve")
        status, claim2 = phone.call("POST", "/api/pair/claim",
                                    body={"code": second_secret})
        credential2 = claim2.get("capture_credential")
        status, before = phone.call("POST", "/api/batches",
                                    body={"pages": 1},
                                    headers={"x-scaner-capture": credential2})
        journal.step("15. the device works inside its capture window",
                     status == 200, http=status)
        # The window is one minute, by this workspace's configuration. Wait
        # for it rather than editing the timestamp: the observation is about
        # the clock the product reads.
        waited = 0.0
        deadline = time.time() + 95
        status = 200
        while time.time() < deadline:
            time.sleep(5)
            waited = round(time.time() - (deadline - 95), 1)
            status, _ = phone.call("POST", "/api/batches", body={"pages": 1},
                                   headers={"x-scaner-capture": credential2})
            if status != 200:
                break
        journal.step("    and stops when the window closes, on its own",
                     status == 403, http=status,
                     seconds_waited=waited,
                     window_minutes=1)

        # --- 12. revocation and unauthorized retry -------------------------
        status, third = workspace.post("/api/v1/mobile/pairings")
        third_secret = third["capture_url"].split("#", 1)[1]
        phone.call("POST", "/api/pair/request", body={"code": third_secret})
        workspace.post(f"/api/v1/mobile/pairings/{third['id']}/approve")
        status, claim3 = phone.call("POST", "/api/pair/claim",
                                    body={"code": third_secret})
        credential3 = claim3.get("capture_credential")
        status, open3 = phone.call("POST", "/api/batches", body={"pages": 1},
                                   headers={"x-scaner-capture": credential3})
        journal.step("16. a freshly approved device can transfer",
                     status == 200, http=status)

        status, revoked = workspace.post(
            f"/api/v1/mobile/pairings/{third['id']}/revoke")
        journal.step("17. the operator revokes the device",
                     status == 200 and revoked.get("status") == "revoked"
                     and revoked.get("capture_credential_cleared") is True,
                     http=status)

        status, _ = phone.call("POST", "/api/batches", body={"pages": 1},
                               headers={"x-scaner-capture": credential3})
        journal.step("    the revoked credential is refused",
                     status == 401, http=status)

        status, reapprove = workspace.post(
            f"/api/v1/mobile/pairings/{third['id']}/approve")
        journal.step("    and the pairing cannot be approved back into life",
                     status == 409, http=status,
                     code=reapprove.get("code"),
                     why="revoke then confirm used to restore a revoked "
                         "pairing")

        # --- the service turns itself off -----------------------------------
        status, off = workspace.post("/api/v1/mobile/lan/disable")
        journal.step("18. switching capture off stops the listener",
                     status == 200 and off.get("enabled") is False,
                     http=status, stopped_cleanly=off.get("stopped_cleanly"),
                     pairings_revoked=off.get("pairings_revoked"))
        service = None

        gone = False
        try:
            urllib.request.urlopen(
                urllib.request.Request(base_url + "/api/health"),
                context=phone.context, timeout=5)
        except Exception as exc:                      # noqa: BLE001
            gone = True
            reason = type(exc).__name__
        journal.step("    and nothing answers on that port any more", gone,
                     refusal=reason)

        status, state = workspace.get("/api/v1/mobile/lan")
        journal.step("    the reported state matches reality",
                     state.get("enabled") is False
                     and state.get("status") == "not_configured",
                     reported=state.get("status"))

    finally:
        if service is not None:
            try:
                workspace.post("/api/v1/mobile/lan/disable")
            except Exception:                          # noqa: BLE001
                pass
        workspace.stop()
        journal.step("   workspace removed", True,
                     detail=_redact(str(cleanup_scratch(scratch,
                                                        keep=keep))))

    journal.write({
        "environment": {
            "physical_phone": False,
            "client": "python urllib with ssl.CERT_REQUIRED",
            "binding": "127.0.0.1 (loopback)",
            "note": "No mobile device and no camera took part in this run. "
                    "Certificate verification, the listener and the QR "
                    "decode are real; the phone is not. See deliverable 09.",
        }})
    passed = sum(1 for s in journal.steps if s["passed"])
    print(f"\n{passed}/{len(journal.steps)} observations PASS")
    print(f"evidence: {journal.path}")
    return 0 if journal.ok else 1


def _redact(text: str) -> str:
    host = os.environ.get("COMPUTERNAME", "")
    user = os.environ.get("USERNAME", "")
    if host:
        text = text.replace(host, "<HOST>")
    if user:
        text = text.replace(user, "<owner>")
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true",
                        help="keep the scratch workspace for inspection")
    args = parser.parse_args()
    return run(keep=args.keep)


if __name__ == "__main__":
    raise SystemExit(main())
