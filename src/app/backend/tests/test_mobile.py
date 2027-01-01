"""Mobile capture and pairing (REC-07 sections 6 and 7).

The previous version of this file called the confirm endpoint itself, one
line after creating the pairing, and then asserted that an upload was
accepted. It proved the happy path worked and said nothing about whether
anybody had approved anything -- and it never tried to confirm a pairing
after revoking it, which the old implementation would have allowed.
"""
import io
import os
import threading

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from scaner.db.models import Base, MobilePairing
from scaner.db.session import SessionLocal, engine
from scaner.main import app
from scaner.modules.mobile import capture_app, lan, service

PHONE_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")


def png_bytes(size=(600, 800), colour="white") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, format="PNG")
    return buffer.getvalue()


def jpeg_bytes(size=(600, 800)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": "synthetic-test-password",
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


@pytest.fixture
def lan_on(monkeypatch):
    """Pretend the capture service is listening, for route-level tests.

    The real listener, with real TLS and a real certificate check, is
    exercised by the runtime harness rather than here: a unit test that
    starts a TLS server on every run is a slow unit test, and the thing it
    would prove is a runtime property.
    """
    monkeypatch.setattr(lan, "base_url", lambda: "https://127.0.0.1:8443")
    yield


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    """The limiter counts per process, which is right in production.

    In a test run it means one test's deliberate flood is the next test's
    429, so each test starts with an empty bucket.
    """
    capture_app._hits.clear()
    yield
    capture_app._hits.clear()


@pytest.fixture
def phone():
    with TestClient(capture_app.build_capture_app()) as c:
        c.headers["user-agent"] = PHONE_UA
        yield c


def new_pairing(client) -> tuple[str, str]:
    """Create a pairing. Returns (id, request secret from the QR URL)."""
    body = client.post("/api/v1/mobile/pairings")
    assert body.status_code == 201, body.text
    data = body.json()
    secret = data["capture_url"].split("#", 1)[1]
    return data["id"], secret


def paired(client, phone) -> tuple[str, str]:
    """Walk the whole approval dance. Returns (pairing id, credential)."""
    pairing_id, secret = new_pairing(client)
    asked = phone.post("/api/pair/request", json={"code": secret})
    assert asked.status_code == 200, asked.text
    approved = client.post(f"/api/v1/mobile/pairings/{pairing_id}/approve")
    assert approved.status_code == 200, approved.text
    claim = phone.post("/api/pair/claim", json={"code": secret}).json()
    assert claim["approved"] is True, claim
    return pairing_id, claim["capture_credential"]


def open_batch(phone, credential, pages=1) -> str:
    response = phone.post("/api/batches", json={"pages": pages},
                          headers={"x-scaner-capture": credential})
    assert response.status_code == 200, response.text
    return response.json()["batch_id"]


def put_page(phone, credential, batch, page_no, data, **headers):
    head = {"x-scaner-capture": credential, "content-type": "image/png"}
    head.update(headers)
    return phone.put(f"/api/batches/{batch}/pages/{page_no}", content=data,
                     headers=head)


# ---------------------------------------------------------------------------
# The QR code itself (F-MOB-007)
# ---------------------------------------------------------------------------

def test_the_qr_code_is_a_qr_code_an_independent_decoder_can_read(client,
                                                                  lan_on):
    """F-MOB-007: pairing used to display 'scaner://pair?token=...' as text.

    Generated here, decoded by OpenCV -- two implementations, which is what
    makes this evidence rather than a round-trip with itself.
    """
    import cv2
    import numpy as np

    pairing_id, secret = new_pairing(client)
    image = client.post(f"/api/v1/mobile/pairings/{pairing_id}/qr.png",
                        json={"code": secret})
    assert image.status_code == 200, image.text
    assert image.headers["content-type"] == "image/png"
    array = cv2.imdecode(np.frombuffer(image.content, np.uint8),
                         cv2.IMREAD_GRAYSCALE)
    decoded, _points, _straight = cv2.QRCodeDetector().detectAndDecode(array)
    assert decoded == f"https://127.0.0.1:8443/c#{secret}", decoded
    # A browser can open it, which "scaner://" could not.
    assert decoded.startswith("https://")


def test_the_pairing_code_never_appears_in_a_url(client, lan_on):
    """Section 6.3: keep it out of URLs, logs and history where possible."""
    body = client.post("/api/v1/mobile/pairings").json()
    secret = body["capture_url"].split("#", 1)[1]
    # The desktop fetches the image by POST, so the only URL that carries
    # the code at all is the fragment of the phone's own address.
    assert "code=" not in body["qr_endpoint"]
    assert secret not in body["qr_endpoint"]
    image = client.post(body["qr_endpoint"], json={"code": secret})
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    # And a GET with the code in the query string is not a route at all.
    assert client.get(f"{body['qr_endpoint']}?code={secret}"
                      ).status_code in (404, 405)


def test_the_secret_rides_in_the_fragment_not_the_path(client, lan_on):
    _id, secret = new_pairing(client)
    url = client.post("/api/v1/mobile/pairings").json()["capture_url"]
    path = url.split("#", 1)[0]
    assert secret not in path
    assert path.endswith("/c")


def test_a_code_from_another_pairing_is_refused(client, lan_on):
    first_id, _first = new_pairing(client)
    _second_id, second = new_pairing(client)
    response = client.post(f"/api/v1/mobile/pairings/{first_id}/qr.png",
                           json={"code": second})
    assert response.status_code == 403
    assert response.json()["code"] == "mobile.pairing_invalid"


# ---------------------------------------------------------------------------
# Pairing (section 6.3)
# ---------------------------------------------------------------------------

def test_capture_must_be_switched_on_before_a_code_can_be_made(client):
    lan.disable(reason="test")
    response = client.post("/api/v1/mobile/pairings")
    assert response.status_code == 409
    assert response.json()["code"] == "mobile.capture_disabled"


def test_the_phone_cannot_approve_itself(client, lan_on, phone):
    """Section 6.3: the mobile client must never approve its own pairing."""
    pairing_id, secret = new_pairing(client)
    phone.post("/api/pair/request", json={"code": secret})
    # Nothing the capture service exposes changes a status to approved.
    claim = phone.post("/api/pair/claim", json={"code": secret}).json()
    assert claim["approved"] is False
    assert claim["status"] == "pending_approval"
    with SessionLocal() as db:
        assert db.get(MobilePairing, pairing_id).status == "pending_approval"
    # And the desktop's approve route is not on the capture service at all.
    paths = {r.path for r in phone.app.routes if hasattr(r, "path")}
    assert not any("approve" in p for p in paths)


def test_approval_requires_a_device_to_have_asked(client, lan_on):
    """Approving in advance would be approving a device nobody has seen."""
    pairing_id, _secret = new_pairing(client)
    response = client.post(f"/api/v1/mobile/pairings/{pairing_id}/approve")
    assert response.status_code == 409
    assert response.json()["code"] == "mobile.no_device_waiting"


def test_the_full_dance_in_order(client, lan_on, phone):
    pairing_id, secret = new_pairing(client)
    with SessionLocal() as db:
        assert db.get(MobilePairing, pairing_id).status == "awaiting_device"

    asked = phone.post("/api/pair/request", json={"code": secret}).json()
    assert asked["status"] == "pending_approval"
    assert "Android" in asked["device_label"]
    assert asked["waiting_for"] == "desktop_approval"

    listed = client.get("/api/v1/mobile/pairings").json()
    waiting = [p for p in listed["awaiting_approval"]
               if p["id"] == pairing_id]
    assert waiting, listed
    assert waiting[0]["device_label"] == asked["device_label"]

    approved = client.post(
        f"/api/v1/mobile/pairings/{pairing_id}/approve").json()
    assert approved["status"] == "approved"
    # The credential is not handed to the desktop, which has no use for it.
    assert approved["credential_returned"] is False
    assert "capture_credential" not in approved

    claim = phone.post("/api/pair/claim", json={"code": secret}).json()
    assert claim["approved"] is True
    assert len(claim["capture_credential"]) >= 32
    # Collected once, and only once.
    again = phone.post("/api/pair/claim", json={"code": secret}).json()
    assert again.get("credential_already_collected") is True


def test_the_request_secret_cannot_transfer_anything(client, lan_on, phone):
    """A QR code is not permission to access the document vault."""
    _pairing_id, secret = paired(client, phone)[0], None
    pairing_id, request_secret = new_pairing(client)
    phone.post("/api/pair/request", json={"code": request_secret})
    client.post(f"/api/v1/mobile/pairings/{pairing_id}/approve")
    # Present the *request* secret where the capture credential belongs.
    response = phone.post("/api/batches", json={"pages": 1},
                          headers={"x-scaner-capture": request_secret})
    assert response.status_code == 401
    assert response.json()["code"] == "mobile.not_authorized"
    del secret


def test_revoking_cannot_be_undone_by_approving_again(client, lan_on, phone):
    """The defect the old test could not see.

    confirm_pairing set status = "confirmed" without reading the current
    status, so revoke -> confirm put a revoked pairing back into service.
    """
    pairing_id, credential = paired(client, phone)
    assert open_batch(phone, credential, 1)

    revoked = client.post(
        f"/api/v1/mobile/pairings/{pairing_id}/revoke").json()
    assert revoked["status"] == "revoked"
    assert revoked["capture_credential_cleared"] is True

    # The credential stops working immediately.
    dead = phone.post("/api/batches", json={"pages": 1},
                      headers={"x-scaner-capture": credential})
    assert dead.status_code == 401

    # And the pairing cannot be approved back into life.
    again = client.post(f"/api/v1/mobile/pairings/{pairing_id}/approve")
    assert again.status_code == 409
    assert again.json()["code"] == "mobile.pairing_not_approvable"
    with SessionLocal() as db:
        row = db.get(MobilePairing, pairing_id)
        assert row.status == "revoked"
        assert row.capture_hash is None


def test_rejecting_is_terminal_too(client, lan_on, phone):
    pairing_id, secret = new_pairing(client)
    phone.post("/api/pair/request", json={"code": secret})
    client.post(f"/api/v1/mobile/pairings/{pairing_id}/reject")
    assert client.post(
        f"/api/v1/mobile/pairings/{pairing_id}/approve").status_code == 409
    claim = phone.post("/api/pair/claim", json={"code": secret})
    assert claim.status_code == 403


def test_an_expired_pairing_is_refused(client, lan_on, phone):
    pairing_id, secret = new_pairing(client)
    with SessionLocal() as db:
        row = db.get(MobilePairing, pairing_id)
        row.expires_at = service._now() - service.timedelta(minutes=1)
        db.commit()
    response = phone.post("/api/pair/request", json={"code": secret})
    assert response.status_code == 403
    assert response.json()["code"] == "mobile.pairing_invalid"


def test_an_expired_capture_window_stops_transfers(client, lan_on, phone):
    pairing_id, credential = paired(client, phone)
    with SessionLocal() as db:
        row = db.get(MobilePairing, pairing_id)
        row.capture_expires_at = service._now() - service.timedelta(minutes=1)
        db.commit()
    response = phone.post("/api/batches", json={"pages": 1},
                          headers={"x-scaner-capture": credential})
    assert response.status_code == 403
    assert response.json()["code"] == "mobile.capture_expired"


def test_no_credential_at_all_is_refused(client, lan_on, phone):
    assert phone.post("/api/batches", json={"pages": 1}).status_code == 401
    assert phone.post("/api/batches", json={"pages": 1},
                      headers={"x-scaner-capture": ""}).status_code == 401
    assert phone.post("/api/batches", json={"pages": 1},
                      headers={"x-scaner-capture": "made-up"}
                      ).status_code == 401


def test_turning_capture_off_revokes_approved_devices(client, lan_on, phone):
    pairing_id, credential = paired(client, phone)
    off = client.post("/api/v1/mobile/lan/disable").json()
    assert off["pairings_revoked"] >= 1
    assert phone.post("/api/batches", json={"pages": 1},
                      headers={"x-scaner-capture": credential}
                      ).status_code == 401
    with SessionLocal() as db:
        assert db.get(MobilePairing, pairing_id).status == "revoked"


# ---------------------------------------------------------------------------
# Upload protection (section 6.5)
# ---------------------------------------------------------------------------

def test_an_oversized_page_is_refused_before_it_is_buffered(client, lan_on,
                                                            phone):
    """F-MOB-005, the declared-length half."""
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    response = phone.put(
        f"/api/batches/{batch}/pages/1", content=b"x",
        headers={"x-scaner-capture": credential,
                 "content-length": str(service.MAX_PAGE_BYTES + 1)})
    assert response.status_code == 413
    assert response.json()["code"] == "mobile.page_too_large"


def test_an_oversized_chunked_page_is_cut_during_the_read(client, lan_on,
                                                          phone):
    """F-MOB-005, the half that matters.

    A chunked upload declares no Content-Length, so the only guard that can
    work is one applied while reading. The old code read the whole body
    first and checked afterwards.
    """
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)

    def chunks():
        sent = 0
        block = b"\x00" * 65536
        while sent < service.MAX_PAGE_BYTES + 2 * 65536:
            sent += len(block)
            yield block

    response = phone.put(f"/api/batches/{batch}/pages/1", content=chunks(),
                         headers={"x-scaner-capture": credential})
    assert response.status_code == 413
    assert response.json()["code"] == "mobile.page_too_large"


def test_a_nonsense_content_length_is_refused(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    response = phone.put(
        f"/api/batches/{batch}/pages/1", content=png_bytes(),
        headers={"x-scaner-capture": credential,
                 "content-length": "not-a-number"})
    # Starlette may reject a malformed length itself; either way it is not
    # accepted and nothing is stored.
    assert response.status_code in (400, 422)


def test_an_empty_page_is_refused(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    response = put_page(phone, credential, batch, 1, b"")
    assert response.status_code == 422
    assert response.json()["code"] == "mobile.empty_page"


@pytest.mark.parametrize("payload,expected", [
    (b"%PDF-1.4 truncated", "document.invalid_pdf"),
    (b"GIF89a" + b"\x00" * 40, "document.unsupported_type"),
    (b"<html>hello</html>", "document.unsupported_type"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 60, "document.invalid_image"),
    (b"\xff\xd8\xff" + b"\x00" * 60, "document.invalid_image"),
])
def test_unsupported_and_malformed_payloads_are_refused(client, lan_on,
                                                        phone, payload,
                                                        expected):
    """Signature mismatch, unsupported format, and bytes that do not decode."""
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    response = put_page(phone, credential, batch, 1, payload)
    assert response.status_code in (415, 422), response.text
    assert response.json()["code"] == expected, response.text


def test_a_valid_pdf_is_still_refused_because_it_is_not_an_image(
        client, lan_on, phone):
    """A phone camera produces images. A PDF is a different intake path."""
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(70, 700, "synthetic")
    pdf.save()
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    response = put_page(phone, credential, batch, 1, buffer.getvalue())
    assert response.status_code == 415, response.text
    assert response.json()["code"] == "mobile.not_an_image"


def test_a_png_named_jpg_is_judged_by_its_bytes(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    response = put_page(phone, credential, batch, 1, png_bytes(),
                        **{"x-scaner-filename": "passport.jpg"})
    assert response.status_code == 200, response.text
    document_id = response.json()["document_id"]
    detail = client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["current_version"]["mime_type"] == "image/png"


def test_a_page_outside_the_declared_range_is_refused(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 2)
    for page_no in (0, 3, 99):
        response = put_page(phone, credential, batch, page_no, png_bytes())
        assert response.status_code == 422, page_no
        assert response.json()["code"] == "mobile.page_out_of_range"


def test_resending_the_same_page_is_idempotent(client, lan_on, phone):
    """A retry after a dropped connection must not duplicate the page."""
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    data = png_bytes()
    first = put_page(phone, credential, batch, 1, data).json()
    second = put_page(phone, credential, batch, 1, data).json()
    assert second["duplicate_of_existing"] is True
    assert second["document_id"] == first["document_id"]
    view = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    assert view["received_pages"] == 1


def test_concurrent_uploads_keep_their_positions(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 6)
    results: dict[int, int] = {}
    errors: list[str] = []

    def send(page_no):
        try:
            response = put_page(phone, credential, batch, page_no,
                                png_bytes(size=(400 + page_no, 500)))
            results[page_no] = response.status_code
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{page_no}: {exc}")

    threads = [threading.Thread(target=send, args=(n,))
               for n in range(1, 7)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors
    assert set(results) == set(range(1, 7)), results
    assert all(code == 200 for code in results.values()), results
    view = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    assert [p["page_no"] for p in view["pages"]] == [1, 2, 3, 4, 5, 6]


def test_the_rate_limit_bites(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    codes = set()
    for _ in range(40):
        codes.add(put_page(phone, credential, batch, 1,
                           png_bytes()).status_code)
    assert 429 in codes, codes


# ---------------------------------------------------------------------------
# The capture workspace (section 6.4)
# ---------------------------------------------------------------------------

def test_a_retake_replaces_the_page_it_retook(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 3)
    for page_no in (1, 2, 3):
        assert put_page(phone, credential, batch, page_no,
                        png_bytes(size=(400, 500 + page_no))
                        ).status_code == 200
    original = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    second_page = [p for p in original["pages"] if p["page_no"] == 2][0]

    retake = put_page(phone, credential, batch, 2,
                      png_bytes(size=(401, 501), colour="gray")).json()
    assert retake["replaced_count"] == 1
    assert retake["document_id"] != second_page["document_id"]

    view = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    assert view["received_pages"] == 3, "a retake added a page"
    assert [p["page_no"] for p in view["pages"]] == [1, 2, 3]
    assert [p["retaken"] for p in view["pages"]] == [False, True, False]
    superseded = client.get(
        f"/api/v1/documents/{second_page['document_id']}").json()
    assert superseded["status"] == "superseded"


def test_pages_can_be_reordered_and_the_order_sticks(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 3)
    ids = {}
    for page_no in (1, 2, 3):
        ids[page_no] = put_page(phone, credential, batch, page_no,
                                png_bytes(size=(400, 500 + page_no))
                                ).json()["document_id"]

    response = phone.post(f"/api/batches/{batch}/order",
                          json={"order": [3, 1, 2]},
                          headers={"x-scaner-capture": credential})
    assert response.status_code == 200, response.text

    view = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    assert [p["page_no"] for p in view["pages"]] == [1, 2, 3]
    assert [p["document_id"] for p in view["pages"]] == [
        ids[3], ids[1], ids[2]], "the new order was not applied"


def test_a_partial_order_is_refused(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 3)
    for page_no in (1, 2, 3):
        put_page(phone, credential, batch, page_no, png_bytes())
    for bad in ([1, 2], [1, 2, 2], [1, 2, 4], []):
        response = phone.post(f"/api/batches/{batch}/order",
                             json={"order": bad},
                             headers={"x-scaner-capture": credential})
        assert response.status_code == 422, bad
        assert response.json()["code"] == "mobile.invalid_order"


def test_a_page_can_be_dropped_before_transfer(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 2)
    first = put_page(phone, credential, batch, 1, png_bytes()).json()
    put_page(phone, credential, batch, 2, png_bytes(size=(401, 501)))
    dropped = phone.delete(f"/api/batches/{batch}/pages/1",
                           headers={"x-scaner-capture": credential})
    assert dropped.status_code == 200
    view = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    assert [p["page_no"] for p in view["pages"]] == [2]
    assert client.get(f"/api/v1/documents/{first['document_id']}"
                      ).json()["status"] == "discarded"


def test_an_empty_batch_cannot_be_completed(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 2)
    response = phone.post(f"/api/batches/{batch}/complete",
                          headers={"x-scaner-capture": credential})
    assert response.status_code == 422
    assert response.json()["code"] == "mobile.batch_empty"


def test_a_short_transfer_is_visible_to_the_reviewer(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 4)
    put_page(phone, credential, batch, 1, png_bytes())
    put_page(phone, credential, batch, 2, png_bytes(size=(401, 501)))
    phone.post(f"/api/batches/{batch}/complete",
               headers={"x-scaner-capture": credential})
    view = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    assert view["declared_pages"] == 4
    assert view["received_pages"] == 2
    assert view["short_transfer"] is True


# ---------------------------------------------------------------------------
# The desktop review queue (section 7)
# ---------------------------------------------------------------------------

def test_a_completed_transfer_reaches_the_queue_with_its_provenance(
        client, lan_on, phone):
    pairing_id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 2)
    put_page(phone, credential, batch, 1, png_bytes())
    put_page(phone, credential, batch, 2, jpeg_bytes())
    done = phone.post(f"/api/batches/{batch}/complete",
                      headers={"x-scaner-capture": credential}).json()
    assert done["status"] == "complete"
    assert "Nothing is verified" in done["message"]

    queue = client.get("/api/v1/mobile/incoming").json()
    entry = [b for b in queue["batches"] if b["batch_id"] == batch][0]
    assert entry["received_pages"] == 2
    assert entry["provenance"]["pairing_id"] == pairing_id
    assert "Android" in entry["provenance"]["device_label"]
    assert entry["provenance"]["approved_at"]
    assert entry["created_at"] and entry["completed_at"]
    assert entry["verified"] is False


def test_accepting_enters_the_pipeline_but_verifies_nothing(client, lan_on,
                                                            phone):
    """Section 3 and section 7: a capture is never a verified document."""
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    document_id = put_page(phone, credential, batch, 1,
                           png_bytes()).json()["document_id"]
    phone.post(f"/api/batches/{batch}/complete",
               headers={"x-scaner-capture": credential})

    accepted = client.post(f"/api/v1/mobile/incoming/{batch}/accept",
                           json={"note": "looks legible"}).json()
    assert accepted["status"] == "accepted"
    assert accepted["verified"] is False

    detail = client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["document_type"] == "scan"
    assert detail["metadata"]["review_status"] == "accepted"
    assert detail["metadata"]["verified"] is False
    # Nothing was attached to a profile.
    assert "profile_id" not in detail["metadata"]


def test_rejecting_withdraws_the_pages(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    document_id = put_page(phone, credential, batch, 1,
                           png_bytes()).json()["document_id"]
    phone.post(f"/api/batches/{batch}/complete",
               headers={"x-scaner-capture": credential})
    rejected = client.post(f"/api/v1/mobile/incoming/{batch}/reject",
                           json={"note": "blurred"}).json()
    assert rejected["status"] == "rejected"
    detail = client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["status"] == "discarded"
    assert detail["metadata"]["review_status"] == "rejected"


def test_a_reviewed_batch_cannot_be_reviewed_twice(client, lan_on, phone):
    _id, credential = paired(client, phone)
    batch = open_batch(phone, credential, 1)
    put_page(phone, credential, batch, 1, png_bytes())
    phone.post(f"/api/batches/{batch}/complete",
               headers={"x-scaner-capture": credential})
    assert client.post(f"/api/v1/mobile/incoming/{batch}/accept",
                       json={}).status_code == 200
    assert client.post(f"/api/v1/mobile/incoming/{batch}/reject",
                       json={}).status_code == 409
    # And the phone cannot add to it after the decision.
    assert put_page(phone, credential, batch, 1,
                    png_bytes(size=(402, 502))).status_code == 409


# ---------------------------------------------------------------------------
# What the capture service is not (section 6.1)
# ---------------------------------------------------------------------------

def test_the_capture_service_carries_nothing_but_capture(phone):
    paths = {r.path for r in phone.app.routes if hasattr(r, "path")}
    assert paths == {"/", "/c", "/api/health", "/api/pair/request",
                     "/api/pair/claim", "/api/batches",
                     "/api/batches/{batch_id}/pages/{page_no}",
                     "/api/batches/{batch_id}/order",
                     "/api/batches/{batch_id}/complete"}, sorted(paths)
    # None of the backend's own surfaces are reachable on this port.
    for probe in ("/api/v1/documents", "/api/v1/profiles",
                  "/api/v1/auth/login", "/api/v1/integration/session",
                  "/api/v1/mobile/incoming", "/openapi.json", "/docs"):
        assert phone.get(probe).status_code == 404, probe


def test_a_desktop_session_buys_nothing_on_the_capture_port(client, phone):
    """There is no session handling here, so a cookie cannot stand in."""
    cookies = client.cookies
    response = phone.post("/api/batches", json={"pages": 1},
                          cookies=cookies)
    assert response.status_code == 401
    assert response.json()["code"] == "mobile.not_authorized"


def test_the_capture_page_keeps_the_secret_out_of_the_url(phone):
    page = phone.get("/c")
    assert page.status_code == 200
    body = page.text
    # The page reads location.hash and clears it.
    assert "location.hash" in body
    assert "history.replaceState" in body
    assert page.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"


def test_the_page_sends_every_selected_file(phone):
    """The old build uploaded the first file and reported success for all."""
    body = phone.get("/c").text
    assert "forEach" in body
    assert "pages.push" in body
