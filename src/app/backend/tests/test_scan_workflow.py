import io
import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402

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


def upload(client, name):
    r = client.post("/api/v1/documents", content=(FIXTURES / name).read_bytes(),
                    params={"filename": name, "title": name})
    assert r.status_code == 201, r.text
    return r.json()


def wait_job(client, job_id):
    for _ in range(80):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.25)
    raise AssertionError("timeout")


def corrected_version(client, doc):
    detection = client.post("/api/v1/scan/detect",
                            json={"document_id": doc["id"]}).json()
    r = client.post("/api/v1/scan/jobs", json={
        "document_id": doc["id"], "corners": detection["corners"], "enhance": True})
    job_id = r.json()["id"]
    assert wait_job(client, job_id)["status"] == "succeeded"
    saved = client.post(f"/api/v1/scan/jobs/{job_id}/save",
                        json={"storage_area": "persistent"}).json()
    return saved["version_id"]


def test_corrected_versions_in_export_and_a4(client):
    small = upload(client, "01_clean_small_a4.png")
    shadow = upload(client, "10_clean_shadow.png")
    v_small = corrected_version(client, small)
    v_shadow = corrected_version(client, shadow)
    # export explicitly uses corrected versions, provenance recorded
    r = client.post("/api/v1/scan/export-pdf", json={"items": [
        {"document_id": small["id"], "version_id": v_small},
        {"document_id": shadow["id"], "version_id": v_shadow}],
        "title": "Corrected export"})
    assert r.status_code == 201, r.text
    exported = r.json()
    assert exported["metadata"]["source_version_ids"] == [v_small, v_shadow]
    pdf = client.get(f"/api/v1/documents/{exported['id']}/download").content
    assert len(PdfReader(io.BytesIO(pdf)).pages) == 2
    # wrong version for document rejected
    r = client.post("/api/v1/scan/export-pdf", json={"items": [
        {"document_id": small["id"], "version_id": v_shadow}]})
    assert r.status_code == 404
    # A4 with full controls from corrected versions, save + PDF export
    r = client.post("/api/v1/scan/a4/jobs", json={
        "front_document_id": small["id"], "front_version_id": v_small,
        "back_document_id": shadow["id"], "back_version_id": v_shadow,
        "margin_mm": 10, "spacing_mm": 6, "scale_percent": 80,
        "placement": "center", "orientation": "landscape"})
    job_id = r.json()["id"]
    assert wait_job(client, job_id)["status"] == "succeeded"
    preview = client.get(f"/api/v1/scan/a4/jobs/{job_id}/preview")
    assert Image.open(io.BytesIO(preview.content)).size == (2338, 1653)
    r = client.post(f"/api/v1/scan/a4/jobs/{job_id}/export-pdf",
                    json={"storage_area": "persistent"})
    assert r.status_code == 201, r.text
    assert r.json()["metadata"]["front_version_id"] == v_small
    pdf = client.get(f"/api/v1/documents/{r.json()['id']}/download").content
    assert len(PdfReader(io.BytesIO(pdf)).pages) == 1
    # original integrity intact
    integrity = client.get(f"/api/v1/documents/{small['id']}/integrity").json()
    assert integrity["all_match"] is True
    assert integrity["versions"][0]["expected_sha256"] == \
        small["current_version"]["sha256"]


def test_independent_region_save(client):
    multi = upload(client, "07_multiple_documents.png")
    regions = [[[0.08, 0.18], [0.42, 0.18], [0.42, 0.72], [0.08, 0.72]],
               [[0.56, 0.24], [0.9, 0.24], [0.9, 0.78], [0.56, 0.78]]]
    r = client.post("/api/v1/scan/regions/jobs",
                    json={"document_id": multi["id"], "regions": regions})
    job_id = r.json()["id"]
    assert wait_job(client, job_id)["status"] == "succeeded"
    # save region 1 independently; region 2 remains previewable
    r = client.post(f"/api/v1/scan/regions/jobs/{job_id}/save/0",
                    json={"storage_area": "persistent"})
    assert r.status_code == 201
    assert client.get(
        f"/api/v1/scan/regions/jobs/{job_id}/preview/1").status_code == 200
    r = client.post(f"/api/v1/scan/regions/jobs/{job_id}/save/1",
                    json={"storage_area": "persistent"})
    assert r.status_code == 201
    saved = client.get(f"/api/v1/documents/{r.json()['document_id']}").json()
    assert saved["metadata"]["source_document_id"] == multi["id"]
    assert saved["metadata"]["region_index"] == 1
