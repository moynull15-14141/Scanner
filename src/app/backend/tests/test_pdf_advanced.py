import json
import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base, Job  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402

PDF_FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures/pdf-synthetic"
OCR_FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures/ocr-synthetic"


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


def upload(client, path):
    return client.post("/api/v1/documents", content=path.read_bytes(),
                       params={"filename": path.name,
                               "title": path.name}).json()


def wait(client, job_id):
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] in (
                "succeeded", "failed"):
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        status, result, error, payload = job.status, json.loads(
            job.result_json or "{}"), job.error_code, job.payload_json
    if status == "succeeded" and result.get("pending"):
        preview = client.get(f"/api/v1/pdf/jobs/{job_id}/pending-preview")
        assert preview.status_code == 200 and preview.content
        confirmed = client.post(f"/api/v1/pdf/jobs/{job_id}/confirm")
        result["document_id"] = confirmed.json()["document_id"]
        result["pending"] = False
    return status, result, error, payload


def run_pdf(client, body):
    return wait(client, client.post("/api/v1/pdf/jobs", json=body).json()["id"])


def test_advanced_pdf(client):
    eng = upload(client, PDF_FIX / "native_english.pdf")
    info = client.get(f"/api/v1/pdf/inspect/{eng['id']}").json()
    assert info["pages"][0]["content_kind"] in ("native_text", "mixed")
    text = client.get(f"/api/v1/pdf/text/{eng['id']}").json()
    assert text["pages"][0].strip()
    # compression with sizes
    status, result, error, _ = run_pdf(client, {
        "operation": "compress", "sources": [{"document_id": eng["id"]}]})
    assert status == "succeeded", error
    assert result["before_bytes"] > 0 and result["after_bytes"] > 0
    # password protect -> unlock with authorized password; wrong rejected
    protected = client.post("/api/v1/pdf/protect", json={
        "document_id": eng["id"], "password": "synthetic-pdf-pass"}).json()
    assert client.get(
        f"/api/v1/pdf/inspect/{protected['document_id']}").json()["protected"]
    r = client.post("/api/v1/pdf/unlock", json={
        "document_id": protected["document_id"], "password": "wrong"})
    assert r.status_code == 403
    unlocked = client.post("/api/v1/pdf/unlock", json={
        "document_id": protected["document_id"],
        "password": "synthetic-pdf-pass"})
    assert unlocked.status_code == 200, unlocked.text
    # searchable PDF from OCR result over image PDF
    img = upload(client, OCR_FIX / "05_mixed_clean.png")
    job_id = client.post("/api/v1/ocr/jobs", json={
        "document_id": img["id"], "language": "ben+eng"}).json()["id"]
    wait(client, job_id)
    with SessionLocal() as db:
        ocr_id = json.loads(db.get(Job, job_id).result_json)["ocr_result_id"]
    status, img_pdf, error, _ = run_pdf(client, {
        "operation": "image_to_pdf", "sources": [{"document_id": img["id"]}]})
    assert status == "succeeded", error
    status, searchable, error, payload = run_pdf(client, {
        "operation": "searchable", "ocr_result_id": ocr_id,
        "sources": [{"document_id": img_pdf["document_id"]}]})
    assert status == "succeeded", error
    extracted = client.get(
        f"/api/v1/pdf/text/{searchable['document_id']}").json()["pages"][0]
    assert "SCN-2027-00142" in extracted
    # genuine redaction: rebuilt raster PDF has no hidden text
    status, redacted, error, _ = run_pdf(client, {
        "operation": "redact",
        "regions": [{"x": 0, "y": 0, "width": 800, "height": 300}],
        "sources": [{"document_id": img["id"]}]})
    assert status == "succeeded", error
    redacted_text = client.get(
        f"/api/v1/pdf/text/{redacted['document_id']}").json()["pages"][0]
    assert "SCN" not in redacted_text and "Chowdhury" not in redacted_text
    data = client.get(
        f"/api/v1/documents/{redacted['document_id']}/download").content
    assert b"Chowdhury" not in data
    # conversion image -> jpeg
    status, converted, error, _ = run_pdf(client, {
        "operation": "convert_image", "format": "jpeg",
        "sources": [{"document_id": img["id"]}]})
    assert status == "succeeded", error
    data = client.get(
        f"/api/v1/documents/{converted['document_id']}/download").content
    assert data[:2] == b"\xff\xd8"
    # passwords never in job payloads
    assert "synthetic-pdf-pass" not in payload
