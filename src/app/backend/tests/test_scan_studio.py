import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base, Document  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.scan import processing  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[3] / "feasibility/fixtures/synthetic"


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


def upload(client, name, area="persistent"):
    data = (FIXTURES / name).read_bytes()
    r = client.post("/api/v1/documents", content=data, params={
        "filename": name, "title": name, "storage_area": area})
    assert r.status_code == 201, r.text
    return r.json(), data


def test_detection_pipeline_fixtures():
    clean = processing.analyze((FIXTURES / "01_clean_small_a4.png").read_bytes())
    assert clean["detected"] and clean["corners"] and not clean["ambiguous"]
    rotated = processing.analyze((FIXTURES / "02_rotated_18deg.png").read_bytes())
    assert rotated["detected"]
    multiple = processing.analyze(
        (FIXTURES / "07_multiple_documents.png").read_bytes())
    assert multiple["ambiguous"] or multiple["candidates"] >= 1
    invalid = processing.analyze(b"not an image")
    assert not invalid["detected"] and "invalid_image" in invalid["warnings"]


def test_scan_workflow_job_save_original_immutable(client):
    doc, original = upload(client, "03_perspective.png")
    r = client.post("/api/v1/scan/detect", json={"document_id": doc["id"]})
    assert r.status_code == 200, r.text
    detection = r.json()
    corners = detection["corners"] or [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]
    r = client.post("/api/v1/scan/jobs", json={
        "document_id": doc["id"], "corners": corners, "brightness": 10,
        "contrast": 10, "enhance": True})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    for _ in range(60):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.25)
    assert job["status"] == "succeeded", job
    preview = client.get(f"/api/v1/scan/jobs/{job_id}/preview")
    assert preview.status_code == 200
    assert preview.content[:8] == b"\x89PNG\r\n\x1a\n"
    # not saved until confirmation: still version 1
    before = client.get(f"/api/v1/documents/{doc['id']}").json()
    assert before["current_version"]["version_no"] == 1
    r = client.post(f"/api/v1/scan/jobs/{job_id}/save",
                    json={"storage_area": "persistent"})
    assert r.status_code == 201 and r.json()["version_no"] == 2
    integrity = client.get(f"/api/v1/documents/{doc['id']}/integrity").json()
    assert integrity["all_match"] is True and len(integrity["versions"]) == 2
    assert integrity["versions"][0]["expected_sha256"] == \
        doc["current_version"]["sha256"]


def test_scan_permissions_and_expired_temporary(client):
    with TestClient(app) as anon:
        assert anon.post("/api/v1/scan/detect",
                         json={"document_id": "x"}).status_code == 401
    doc, _ = upload(client, "01_clean_small_a4.png", area="temporary")
    with SessionLocal() as db:
        stored = db.get(Document, doc["id"])
        stored.expires_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()
    # direct access after expiry is rejected without listing first
    assert client.get(f"/api/v1/documents/{doc['id']}").status_code == 404
    assert client.get(f"/api/v1/documents/{doc['id']}/preview").status_code == 404
    assert client.post("/api/v1/scan/detect",
                       json={"document_id": doc["id"]}).status_code == 404
