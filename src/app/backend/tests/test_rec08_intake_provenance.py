"""Imports record where they came from (REC-08 section 9, F-INT-001).

F-INT-001 was registered in REC-07 as "desktop clipboard image import
missing". Reading the code showed the premise was wrong: ScanStudio had a
paste handler and it did import images. What it did not do was record
anything about the import, or show the operator what was about to be saved.

The upload endpoint took a ``metadata_json`` query parameter and wrote it
into the row unchanged, so the desktop importer sent no provenance at all
and anything that could reach the endpoint could author any provenance it
liked. These tests assert both halves of the fix: the server records the
facts it knows, and refuses the ones a caller must not assert.
"""
import io
import json
import os

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402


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


def synthetic_png() -> bytes:
    page = Image.new("RGB", (400, 140), "white")
    ImageDraw.Draw(page).text(
        (10, 60), "SYNTHETIC PAGE -- NOT A REAL DOCUMENT", fill="black")
    buffer = io.BytesIO()
    page.save(buffer, format="PNG")
    return buffer.getvalue()


def upload(client, metadata: dict | str | None = None, **params):
    query = {"filename": "clipboard-20270101.png", "title": "pasted",
             "storage_area": "temporary"}
    query.update(params)
    if metadata is not None:
        query["metadata_json"] = (metadata if isinstance(metadata, str)
                                  else json.dumps(metadata))
    return client.post("/api/v1/documents", content=synthetic_png(),
                       params=query)


def test_a_clipboard_import_records_its_source(client):
    created = upload(client, {"source": "clipboard",
                              "original_filename": "clipboard-20270101.png",
                              "byte_size": "2048"})
    assert created.status_code == 201, created.text
    meta = created.json()["metadata"]
    assert meta["source"] == "clipboard"
    assert meta["original_filename"] == "clipboard-20270101.png"
    # The server's own facts, which the caller did not supply.
    assert meta["acquired_by"]
    assert meta["acquired_at"]
    # An import is a capture, never a verification (section 10).
    assert meta["review_status"] == "pending"


@pytest.mark.parametrize("source", ["file_picker", "drag_drop", "clipboard"])
def test_every_desktop_import_path_has_a_source(client, source):
    created = upload(client, {"source": source})
    assert created.status_code == 201, created.text
    assert created.json()["metadata"]["source"] == source


def test_an_import_with_no_metadata_is_still_attributed(client):
    """A caller that sends nothing is still recorded, as "api"."""
    created = upload(client)
    assert created.status_code == 201, created.text
    meta = created.json()["metadata"]
    assert meta["source"] == "api"
    assert meta["review_status"] == "pending"


def test_a_caller_cannot_claim_it_was_scanned(client):
    """"scanner" does not reach this endpoint, so claiming it here is false."""
    refused = upload(client, {"source": "scanner"})
    assert refused.status_code == 422
    assert refused.json()["code"] == "document.invalid_acquisition_source"

    refused = upload(client, {"source": "mobile_capture"})
    assert refused.status_code == 422


def test_a_caller_cannot_declare_its_own_import_reviewed(client):
    for key in ("review_status", "verified", "acquired_by", "acquired_at",
                "hardware"):
        refused = upload(client, {"source": "clipboard", key: "whatever"})
        assert refused.status_code == 422, key
        assert refused.json()["code"] == "document.reserved_metadata_key", key


def test_malformed_metadata_is_refused_rather_than_stored(client):
    assert upload(client, "not json").status_code == 422
    assert upload(client, "[1,2,3]").status_code == 422
    assert upload(client, {"source": "clipboard",
                           "note": "x" * 600}).status_code == 422
    assert upload(client, {f"k{i}": str(i) for i in range(30)}
                  ).status_code == 422


def test_the_original_bytes_are_preserved_byte_for_byte(client):
    """Section 9: "preserve the original imported bytes"."""
    import hashlib

    data = synthetic_png()
    created = client.post("/api/v1/documents", content=data, params={
        "filename": "clipboard-preserve.png", "title": "pasted",
        "storage_area": "temporary",
        "metadata_json": json.dumps({"source": "clipboard"})})
    assert created.status_code == 201, created.text
    version = created.json()["current_version"]
    assert version["operation"] == "original"
    assert version["sha256"] == hashlib.sha256(data).hexdigest()
    assert version["size_bytes"] == len(data)

    served = client.get(f"/api/v1/documents/{created.json()['id']}/preview")
    assert served.status_code == 200
    assert served.content == data
