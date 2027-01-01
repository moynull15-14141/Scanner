"""REC-04 section 4: universal intake, C01.

The mobile intake route was the C01 remaining-work item. Checking it in
REC-04 found that the page could never have worked: it posted to
``/api/v1/mobile/upload/<token>`` with the token in the path and no header,
while the route was ``/api/v1/mobile/upload`` with the token in the
``x-scaner-pairing`` header. Every mobile capture answered 404, and because
the page never checked the response it reported
"Uploaded to review queue: undefined".

REC-07 moved transfers off the main backend entirely. The route these tests
pinned is gone, because the surface it lived on is the one section 6.1 says
must not be exposed to the office network, and because it buffered the
whole body before checking its size (F-MOB-005). Every assertion below is
the REC-04 assertion, re-aimed at the capture service: the contract it
pinned -- a transfer needs an approved pairing, pages arrive as their own
documents, nothing arrives verified, and the original bytes are kept
exactly -- has not changed, only the door.
"""
import hashlib
import io
import os
import pathlib
import uuid

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.mobile import capture_app, lan  # noqa: E402

PHONE_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")


def _png(colour=(255, 255, 255)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (120, 160), colour).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": "synthetic-test-password",
                "workspace_name": "Professional Workspace"})
        login = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        c.headers["x-csrf-token"] = login.json()["csrf_token"]
        yield c


@pytest.fixture(autouse=True)
def _isolation(monkeypatch):
    monkeypatch.setattr(lan, "base_url", lambda: "https://127.0.0.1:8443")
    capture_app._hits.clear()
    yield
    capture_app._hits.clear()


@pytest.fixture
def phone():
    with TestClient(capture_app.build_capture_app()) as c:
        c.headers["user-agent"] = PHONE_UA
        yield c


@pytest.fixture
def approved(client, phone):
    """An approved pairing, approved the way a person has to approve it."""
    created = client.post("/api/v1/mobile/pairings").json()
    secret = created["capture_url"].split("#", 1)[1]
    phone.post("/api/pair/request", json={"code": secret})
    client.post(f"/api/v1/mobile/pairings/{created['id']}/approve")
    claim = phone.post("/api/pair/claim", json={"code": secret}).json()
    return {"id": created["id"], "request_secret": secret,
            "credential": claim["capture_credential"]}


def _send(phone, approved, page_no, data, batch, filename="page.png"):
    return phone.put(f"/api/batches/{batch}/pages/{page_no}", content=data,
                     headers={"x-scaner-capture": approved["credential"],
                              "content-type": "image/png",
                              "x-scaner-filename": filename})


def _batch(phone, approved, pages=1):
    response = phone.post("/api/batches", json={"pages": pages},
                          headers={"x-scaner-capture": approved["credential"]})
    assert response.status_code == 200, response.text
    return response.json()["batch_id"]


# ---------------------------------------------------------------------------
# The route the frontend must call
# ---------------------------------------------------------------------------

def test_the_old_upload_routes_do_not_exist_on_the_main_backend(client):
    """Pinning both defects so neither can come back quietly.

    The token-in-path route the page used never existed. The header route it
    should have used has now been removed on purpose: transfers do not
    belong on the surface that holds the rest of the application.
    """
    for path in ("/api/v1/mobile/upload",
                 "/api/v1/mobile/upload/some-token"):
        response = client.post(f"{path}?filename=page.png", content=_png())
        assert response.status_code in (404, 405), (
            f"{path} now answers {response.status_code}; the capture service "
            f"and this test need revisiting together")
        assert response.status_code != 200


def test_an_upload_with_an_approved_credential_is_accepted(client, phone,
                                                            approved):
    batch = _batch(phone, approved)
    response = _send(phone, approved, 1, _png(), batch)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document_id"]
    document = client.get(f"/api/v1/documents/{body['document_id']}").json()
    assert document["metadata"]["review_status"] == "pending"
    assert document["metadata"]["verified"] is False, \
        "a mobile capture must never arrive pre-verified"


def test_several_pages_each_arrive_as_their_own_document(client, phone,
                                                          approved):
    """The page sent only files[0]; section 4 asks for multi-page intake."""
    batch = _batch(phone, approved, pages=3)
    ids = []
    for index in range(3):
        response = _send(phone, approved, index + 1,
                         _png((index * 40, 120, 200)), batch,
                         filename=f"page{index}.png")
        assert response.status_code == 200, response.text
        ids.append(response.json()["document_id"])

    assert len(set(ids)) == 3, "pages collapsed into one document"

    view = client.get(f"/api/v1/mobile/incoming/{batch}").json()
    listed = [p["document_id"] for p in view["pages"]]
    for document_id in ids:
        assert document_id in listed, \
            "a received page is not listed against its transfer"
    # And in the order they were captured, which the old route could not
    # express at all.
    assert listed == ids


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------

def test_an_upload_without_a_credential_is_refused(client, phone, approved):
    batch = _batch(phone, approved)
    response = phone.put(f"/api/batches/{batch}/pages/1", content=_png(),
                         headers={"content-type": "image/png"})
    assert response.status_code == 401, response.status_code


def test_an_unknown_credential_is_refused(client, phone, approved):
    batch = _batch(phone, approved)
    response = phone.put(
        f"/api/batches/{batch}/pages/1", content=_png(),
        headers={"x-scaner-capture": uuid.uuid4().hex,
                 "content-type": "image/png"})
    assert response.status_code == 401, response.status_code


def test_an_unapproved_pairing_cannot_transfer(client, phone):
    """Desktop approval first: section 9's explicit-confirmation rule.

    Under the old model the phone held one secret that became usable the
    moment somebody called confirm. Now the request secret cannot transfer
    anything at any point, approved or not.
    """
    created = client.post("/api/v1/mobile/pairings").json()
    secret = created["capture_url"].split("#", 1)[1]
    phone.post("/api/pair/request", json={"code": secret})
    response = phone.post("/api/batches", json={"pages": 1},
                          headers={"x-scaner-capture": secret})
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "mobile.not_authorized"


def test_a_revoked_pairing_cannot_transfer(client, phone, approved):
    batch = _batch(phone, approved)
    assert _send(phone, approved, 1, _png(), batch).status_code == 200
    client.post(f"/api/v1/mobile/pairings/{approved['id']}/revoke")
    response = phone.post("/api/batches", json={"pages": 1},
                          headers={"x-scaner-capture": approved["credential"]})
    assert response.status_code == 401, response.text


# ---------------------------------------------------------------------------
# What arrives is not verified
# ---------------------------------------------------------------------------

def test_a_mobile_capture_lands_in_review_and_not_in_reuse(client, phone,
                                                            approved):
    """Nothing from a phone is autofill-eligible on arrival."""
    batch = _batch(phone, approved)
    document_id = _send(phone, approved, 1, _png(),
                        batch).json()["document_id"]

    document = client.get(f"/api/v1/documents/{document_id}").json()
    assert document["document_type"] == "incoming_unreviewed", document
    meta = document.get("metadata") or {}
    assert meta.get("review_status") == "pending", meta
    assert meta.get("source") == "mobile_capture", meta
    assert meta.get("verified") is False, meta
    assert "profile_id" not in meta, "a capture was attached to a profile"


def test_the_original_bytes_are_preserved_exactly(client, phone, approved):
    """Section 3: immutable originals, including ones that arrive from a
    phone."""
    data = _png((11, 22, 33))
    batch = _batch(phone, approved)
    document_id = _send(phone, approved, 1, data,
                        batch).json()["document_id"]

    versions = client.get(
        f"/api/v1/documents/{document_id}/versions").json()["versions"]
    assert len(versions) == 1
    assert versions[0]["sha256"] == hashlib.sha256(data).hexdigest(), \
        "the stored hash does not match the bytes the phone sent"

    download = client.get(
        f"/api/v1/documents/{document_id}/download"
        f"?version_id={versions[0]['id']}")
    assert download.status_code == 200
    assert download.content == data, \
        "the original did not come back byte-for-byte"


def test_accepting_a_transfer_still_does_not_verify_it(client, phone,
                                                        approved):
    batch = _batch(phone, approved)
    document_id = _send(phone, approved, 1, _png(),
                        batch).json()["document_id"]
    phone.post(f"/api/batches/{batch}/complete",
               headers={"x-scaner-capture": approved["credential"]})
    client.post(f"/api/v1/mobile/incoming/{batch}/accept", json={})
    meta = client.get(f"/api/v1/documents/{document_id}"
                      ).json()["metadata"]
    assert meta["review_status"] == "accepted"
    assert meta["verified"] is False
    assert "profile_id" not in meta


# ---------------------------------------------------------------------------
# The capture page does not approve itself
# ---------------------------------------------------------------------------

def test_the_capture_page_does_not_approve_its_own_pairing():
    """F-MOB-002, re-aimed.

    The React page called confirm one line after telling the operator to
    confirm on the desktop, so the backend's approval gate was decorative:
    it was satisfied by code, never by a person. The capture page now lives
    on the capture service, which has no approval route on it at all -- so
    the separation is structural rather than a matter of where a call sits.
    """
    import re

    page = capture_app._PAGE
    # Every path the page asks for, rather than every word it contains: the
    # page explains in prose that somebody approves on the computer, and a
    # test that scraped for the word "approve" would fail on the
    # explanation while passing on a real self-approval hidden in a
    # variable.
    called = set(re.findall(r'["\'](/api/[^"\'\s]*)', page))
    assert "/api/pair/request" in called, "the page cannot even ask"
    assert not any("approve" in path or "confirm" in path
                   for path in called), called
    served = {r.path for r in capture_app.build_capture_app().routes
              if hasattr(r, "path")}
    assert not any("approve" in path or "confirm" in path
                   for path in served), served
    # The paths it does use are all capture-service paths.
    assert {path.rstrip("/") for path in called} <= {
        "/api/pair/request", "/api/pair/claim", "/api/batches"}, called


def test_the_desktop_page_no_longer_carries_the_capture_flow():
    """The phone's page is served to the phone, not bundled into the app."""
    source = (pathlib.Path(__file__).resolve().parents[2]
              / "frontend" / "src" / "MobileCapture.tsx").read_text("utf-8")
    # Whatever the desktop panel does, it must not be uploading pages.
    assert "/api/v1/mobile/upload" not in source
    assert "x-scaner-pairing" not in source
