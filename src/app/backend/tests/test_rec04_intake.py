"""REC-04 section 4: universal intake, C01.

The mobile intake route was the C01 remaining-work item. Checking it found
that the page could never have worked: it posted to
``/api/v1/mobile/upload/<token>`` with the token in the path and no header,
while the route is ``/api/v1/mobile/upload`` with the token in the
``x-scaner-pairing`` header. Every mobile capture answered 404, and because
the page never checked the response it reported
"Uploaded to review queue: undefined".

These tests pin the contract the frontend has to meet, so the two cannot
drift apart again without a test failing.
"""
import pathlib
import io
import os
import uuid

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402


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


@pytest.fixture
def confirmed_pairing(client):
    row = client.post("/api/v1/mobile/pairings", json={}).json()
    client.post(f"/api/v1/mobile/pairings/{row['id']}/confirm")
    return row


# ---------------------------------------------------------------------------
# The route the frontend must call
# ---------------------------------------------------------------------------

def test_the_path_the_frontend_used_does_not_exist(client, confirmed_pairing):
    """Pinning the defect so it cannot come back quietly."""
    response = client.post(
        f"/api/v1/mobile/upload/{confirmed_pairing['token']}"
        f"?filename=page.png", content=_png())
    assert response.status_code in (404, 405), (
        f"a token-in-path upload route now answers {response.status_code}; "
        f"the frontend fix and this test need revisiting together")
    assert response.status_code != 200


def test_an_upload_with_the_header_is_accepted(client, confirmed_pairing):
    response = client.post(
        "/api/v1/mobile/upload?filename=page.png", content=_png(),
        headers={"x-scaner-pairing": confirmed_pairing["token"]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document_id"]
    assert body["review_status"] == "pending"
    assert body["verified"] is False, \
        "a mobile capture must never arrive pre-verified"


def test_several_pages_each_arrive_as_their_own_document(client,
                                                         confirmed_pairing):
    """The page sent only files[0]; §4 asks for multi-page intake."""
    token = confirmed_pairing["token"]
    ids = []
    for index in range(3):
        response = client.post(
            f"/api/v1/mobile/upload?filename=page{index}.png",
            content=_png((index * 40, 120, 200)),
            headers={"x-scaner-pairing": token})
        assert response.status_code == 200, response.text
        ids.append(response.json()["document_id"])

    assert len(set(ids)) == 3, "pages collapsed into one document"

    incoming = client.get("/api/v1/mobile/incoming").json()["pairings"]
    received = next(p for p in incoming
                    if p["id"] == confirmed_pairing["id"])["received"]
    for document_id in ids:
        assert document_id in received, \
            "a received page is not listed against its pairing"


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------

def test_an_upload_without_a_token_is_refused(client):
    response = client.post("/api/v1/mobile/upload?filename=page.png",
                           content=_png())
    assert response.status_code in (401, 403, 404), response.status_code
    assert response.status_code != 200


def test_an_unknown_token_is_refused(client):
    response = client.post(
        "/api/v1/mobile/upload?filename=page.png", content=_png(),
        headers={"x-scaner-pairing": uuid.uuid4().hex})
    assert response.status_code in (401, 403, 404), response.status_code


def test_an_unconfirmed_pairing_cannot_transfer(client):
    """Desktop confirmation first: §9's explicit-confirmation requirement."""
    row = client.post("/api/v1/mobile/pairings", json={}).json()
    response = client.post(
        "/api/v1/mobile/upload?filename=page.png", content=_png(),
        headers={"x-scaner-pairing": row["token"]})
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "mobile.not_confirmed"


def test_a_revoked_pairing_cannot_transfer(client):
    row = client.post("/api/v1/mobile/pairings", json={}).json()
    client.post(f"/api/v1/mobile/pairings/{row['id']}/confirm")
    client.post(f"/api/v1/mobile/pairings/{row['id']}/revoke")
    response = client.post(
        "/api/v1/mobile/upload?filename=page.png", content=_png(),
        headers={"x-scaner-pairing": row["token"]})
    assert response.status_code in (401, 403, 404), response.text
    assert response.status_code != 200


# ---------------------------------------------------------------------------
# What arrives is not verified
# ---------------------------------------------------------------------------

def test_a_mobile_capture_lands_in_review_and_not_in_reuse(client,
                                                           confirmed_pairing):
    """Nothing from a phone is autofill-eligible on arrival."""
    response = client.post(
        "/api/v1/mobile/upload?filename=page.png", content=_png(),
        headers={"x-scaner-pairing": confirmed_pairing["token"]})
    document_id = response.json()["document_id"]

    document = client.get(f"/api/v1/documents/{document_id}").json()
    assert document["document_type"] == "incoming_unreviewed", document
    meta = document.get("metadata") or {}
    assert meta.get("review_status") == "pending", meta
    assert meta.get("source") == "mobile_pairing", meta


def test_the_original_bytes_are_preserved_exactly(client, confirmed_pairing):
    """§3: immutable originals, including ones that arrive from a phone."""
    import hashlib

    data = _png((11, 22, 33))
    response = client.post(
        "/api/v1/mobile/upload?filename=page.png", content=data,
        headers={"x-scaner-pairing": confirmed_pairing["token"]})
    document_id = response.json()["document_id"]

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


def test_the_capture_page_does_not_approve_its_own_pairing():
    """F-MOB-002: pair() called confirm one line after telling the operator
    to confirm on the desktop, so the backend's approval gate was decorative
    -- it was satisfied by code, never by a person. The confirm call must
    sit in a handler a human triggers, not in the pairing creation path."""
    source = (pathlib.Path(__file__).resolve().parents[2]
              / "frontend" / "src" / "MobileCapture.tsx").read_text("utf-8")
    assert "confirm" in source, "the page should still be able to approve"
    # Isolate the pairing-creation function and require that it does not
    # confirm. Reading the whole file would pass as soon as any handler
    # contained the call, which is the bug.
    start = source.index("const pair = async")
    end = source.index("const approve = async")
    assert "confirm" not in source[start:end], \
        "pair() confirms the pairing itself; approval must be a human action"
    # And the approval must be reachable as its own control.
    assert "onClick={approve}" in source
