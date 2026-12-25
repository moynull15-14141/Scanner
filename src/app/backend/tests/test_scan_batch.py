import io
import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from scaner.db.models import Base, Document, Job  # noqa: E402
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
    raise AssertionError("job timeout")


def test_batch_regions_a4_export_preset(client):
    a = upload(client, "01_clean_small_a4.png")
    b = upload(client, "10_clean_shadow.png")
    r = client.post("/api/v1/scan/batch/jobs", json={"items": [
        {"document_id": a["id"], "enhance": True},
        {"document_id": b["id"], "grayscale": True}]})
    assert r.status_code == 202 and len(r.json()["jobs"]) == 2
    for j in r.json()["jobs"]:
        assert wait_job(client, j["id"])["status"] == "succeeded"
    # multiple regions from one page
    multi = upload(client, "07_multiple_documents.png")
    regions = [[[0.05, 0.05], [0.45, 0.05], [0.45, 0.5], [0.05, 0.5]],
               [[0.55, 0.5], [0.95, 0.5], [0.95, 0.95], [0.55, 0.95]]]
    r = client.post("/api/v1/scan/regions/jobs",
                    json={"document_id": multi["id"], "regions": regions})
    assert r.status_code == 202
    job_id = r.json()["id"]
    assert wait_job(client, job_id)["status"] == "succeeded"
    assert client.get(f"/api/v1/scan/regions/jobs/{job_id}/preview/0").status_code == 200
    r = client.post(f"/api/v1/scan/regions/jobs/{job_id}/save",
                    json={"storage_area": "persistent"})
    assert r.status_code == 201 and len(r.json()["document_ids"]) == 2
    # front/back A4 layout dimensions
    r = client.post("/api/v1/scan/a4/jobs", json={
        "front_document_id": a["id"], "back_document_id": b["id"],
        "margin_mm": 12})
    job_id = r.json()["id"]
    assert wait_job(client, job_id)["status"] == "succeeded"
    preview = client.get(f"/api/v1/scan/a4/jobs/{job_id}/preview")
    img = Image.open(io.BytesIO(preview.content))
    assert img.size == (1653, 2338)  # A4 @200dpi
    # multi-page PDF export preserves order/count
    r = client.post("/api/v1/scan/export-pdf",
                    json={"document_ids": [a["id"], b["id"], multi["id"]],
                          "title": "Batch export"})
    assert r.status_code == 201, r.text
    exported = r.json()
    assert exported["metadata"]["source_document_ids"] == \
        [a["id"], b["id"], multi["id"]]
    pdf = client.get(f"/api/v1/documents/{exported['id']}/download").content
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 3
    assert abs(float(reader.pages[0].mediabox.width) - 595.28) < 2
    # presets shared in workspace
    r = client.post("/api/v1/scan/presets", json={
        "name": "ID card", "settings": {"enhance": True, "brightness": 5}})
    assert r.status_code == 201
    names = [p["name"] for p in client.get("/api/v1/scan/presets").json()["presets"]]
    assert "ID card" in names
    # original integrity unchanged
    integrity = client.get(f"/api/v1/documents/{a['id']}/integrity").json()
    assert integrity["all_match"] is True


def test_pending_expiry_supersede_and_source_gone(client):
    doc = upload(client, "02_rotated_18deg.png")
    r = client.post("/api/v1/scan/jobs", json={"document_id": doc["id"]})
    first = r.json()["id"]
    assert wait_job(client, first)["status"] == "succeeded"
    # new job for same document supersedes abandoned pending result
    r = client.post("/api/v1/scan/jobs", json={"document_id": doc["id"]})
    second = r.json()["id"]
    assert client.get(f"/api/v1/scan/jobs/{first}/preview").status_code == 409
    assert wait_job(client, second)["status"] == "succeeded"
    # expire pending -> preview 410 and file removed
    with SessionLocal() as db:
        job = db.get(Job, second)
        result = json.loads(job.result_json)
        result["expires_at"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        job.result_json = json.dumps(result)
        db.commit()
    assert client.get(f"/api/v1/scan/jobs/{second}/preview").status_code == 410
    # deleted source cannot expose pending preview
    r = client.post("/api/v1/scan/jobs", json={"document_id": doc["id"]})
    third = r.json()["id"]
    assert wait_job(client, third)["status"] == "succeeded"
    with SessionLocal() as db:
        stored = db.get(Document, doc["id"])
        stored.status = "deleted"
        db.commit()
    assert client.get(f"/api/v1/scan/jobs/{third}/preview").status_code == 410
    assert client.post(f"/api/v1/scan/jobs/{third}/save",
                       json={"storage_area": "persistent"}).status_code in (409, 410)


def test_compose_and_pdf_units():
    front = (FIXTURES / "01_clean_small_a4.png").read_bytes()
    composed = processing.compose_a4(front, front, margin_mm=10,
                                     orientation="landscape")
    assert Image.open(io.BytesIO(composed)).size == (2338, 1653)
    pdf = processing.images_to_a4_pdf([front, front])
    assert len(PdfReader(io.BytesIO(pdf)).pages) == 2
