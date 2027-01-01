"""Workspace settings are settings, not stored text (REC-08, F-UX-001).

Three things were true of the accepted baseline and are asserted false here:

* ``PUT /admin/settings`` took ``body: dict`` with no schema, so any key and
  any value was stored. ``retention_days: "soon"`` was accepted and then
  silently ignored by the retention engine.
* ``ocr_language`` was stored by the endpoint and read by nothing. Every OCR
  job used ``ben+eng`` whatever the workspace had configured.
* The settings endpoint and the retention engine parsed the stored JSON
  separately, so they could disagree about what a stored value meant.
"""
import os

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.admin.workspace_settings import (  # noqa: E402
    DEFAULTS, ENFORCED_BY, read_settings)

PASSWORD = "synthetic-test-password"


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": PASSWORD,
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": PASSWORD})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


def test_defaults_are_reported_with_their_enforcement_site(client):
    body = client.get("/api/v1/admin/settings").json()
    assert body["settings"] == DEFAULTS
    # Every documented setting names where the server acts on it. A setting
    # with no enforcement site would show as "not enforced" in the
    # interface rather than as a control that quietly does nothing.
    assert set(body["enforced_by"]) == set(DEFAULTS)
    assert body["enforced_by"] == ENFORCED_BY
    assert body["can_edit"] is True


def test_a_round_trip_persists_every_field(client):
    saved = client.put("/api/v1/admin/settings", json={
        "language": "bn", "retention_days": 30,
        "ocr_language": "ben", "session_minutes": 60})
    assert saved.status_code == 200
    assert saved.json()["settings"] == {
        "language": "bn", "retention_days": 30,
        "ocr_language": "ben", "session_minutes": 60}
    assert client.get("/api/v1/admin/settings").json()["settings"] == \
        saved.json()["settings"]


@pytest.mark.parametrize("payload,why", [
    ({"retention_days": "soon"}, "retention_days is not a number"),
    ({"retention_days": 0}, "retention_days below the minimum"),
    ({"retention_days": 40_000}, "retention_days above the maximum"),
    ({"session_minutes": 1}, "session_minutes below the minimum"),
    ({"session_minutes": 100_000}, "session_minutes above the maximum"),
    ({"language": "fr"}, "unsupported interface language"),
    ({"ocr_language": "deu"}, "unsupported OCR language"),
    ({"wallpaper": "blue"}, "a key no setting corresponds to"),
])
def test_invalid_settings_are_refused(client, payload, why):
    base = client.get("/api/v1/admin/settings").json()["settings"]
    r = client.put("/api/v1/admin/settings", json={**base, **payload})
    assert r.status_code == 422, why
    # And the refusal changed nothing.
    assert client.get("/api/v1/admin/settings").json()["settings"] == base


def test_ocr_jobs_use_the_configured_language(client):
    """The setting the interface offers is the one the job runs with."""
    base = client.get("/api/v1/admin/settings").json()["settings"]
    client.put("/api/v1/admin/settings", json={**base, "ocr_language": "eng"})

    import io

    from PIL import Image, ImageDraw

    page = Image.new("RGB", (420, 160), "white")
    ImageDraw.Draw(page).text((12, 70), "SYNTHETIC PAGE", fill="black")
    buffer = io.BytesIO()
    page.save(buffer, format="PNG")

    created = client.post("/api/v1/documents", content=buffer.getvalue(),
                          params={"filename": "synthetic.png",
                                  "title": "synthetic",
                                  "storage_area": "temporary"})
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    job = client.post("/api/v1/ocr/jobs", json={"document_id": document_id})
    assert job.status_code == 202, job.text
    assert job.json()["language"] == "eng"

    # An explicit request still wins: the setting is a default, not a cage.
    job = client.post("/api/v1/ocr/jobs", json={
        "document_id": document_id, "language": "ben+eng"})
    assert job.json()["language"] == "ben+eng"

    client.put("/api/v1/admin/settings", json=base)


def test_a_non_admin_cannot_write_settings(client):
    created = client.post("/api/v1/admin/users", json={
        "username": "clerk-settings", "display_name": "Clerk",
        "password": PASSWORD, "role": "operator"})
    assert created.status_code in (201, 409), created.text

    with TestClient(app) as other:
        r = other.post("/api/v1/auth/login", json={
            "username": "clerk-settings", "password": PASSWORD})
        assert r.status_code == 200, r.text
        other.headers["x-csrf-token"] = r.json()["csrf_token"]

        seen = other.get("/api/v1/admin/settings")
        assert seen.status_code == 200
        # The interface is told not to offer controls, and the server
        # refuses the write regardless of what the interface offers.
        assert seen.json()["can_edit"] is False
        refused = other.put("/api/v1/admin/settings",
                            json=seen.json()["settings"])
        assert refused.status_code == 403


def test_a_value_written_before_the_schema_falls_back_once(client):
    """A row edited outside the endpoint cannot make enforcement disagree.

    ``read_settings`` is the only parser, so a nonsense stored value reaches
    the retention engine, the session-length check and the settings page as
    the same documented default rather than as three different guesses.
    """
    import json

    from sqlalchemy import select

    from scaner.db.models import WorkspaceSettings
    from scaner.db.session import SessionLocal

    db = SessionLocal()
    try:
        row = db.scalar(select(WorkspaceSettings))
        assert row is not None, "the round-trip test above created a row"
        row.settings_json = json.dumps({
            "retention_days": "soon", "session_minutes": None,
            "ocr_language": "klingon", "language": 7, "stray": True})
        db.commit()
        effective = read_settings(db, row.workspace_id)
        assert effective == DEFAULTS
        assert "stray" not in effective
    finally:
        db.close()
