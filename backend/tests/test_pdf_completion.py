import io
import json
import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from pypdf import PdfReader  # noqa: E402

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


def wait(client, job_id, confirm=True):
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] in (
                "succeeded", "failed"):
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        status, result, error = job.status, json.loads(
            job.result_json or "{}"), job.error_code
    if confirm and status == "succeeded" and result.get("pending"):
        assert client.get(
            f"/api/v1/pdf/jobs/{job_id}/pending-preview").status_code == 200
        result["document_id"] = client.post(
            f"/api/v1/pdf/jobs/{job_id}/confirm").json()["document_id"]
    return status, result, error


def ocr_of(client, document_id):
    job_id = client.post("/api/v1/ocr/jobs", json={
        "document_id": document_id, "language": "ben+eng"}).json()["id"]
    wait(client, job_id, confirm=False)
    with SessionLocal() as db:
        return json.loads(db.get(Job, job_id).result_json)["ocr_result_id"]


def test_completion(client):
    # pending: no derivative committed before confirmation
    eng = upload(client, PDF_FIX / "native_english.pdf")
    before = len(client.get("/api/v1/documents").json()["documents"])
    job_id = client.post("/api/v1/pdf/jobs", json={
        "operation": "compress",
        "sources": [{"document_id": eng["id"]}]}).json()["id"]
    status, result, _ = wait(client, job_id, confirm=False)
    assert status == "succeeded" and result["pending"] is True
    assert "document_id" not in result
    assert len(client.get("/api/v1/documents").json()["documents"]) == before
    assert client.post(f"/api/v1/pdf/jobs/{job_id}/confirm").status_code == 200

    # Bangla searchable extraction + mismatch rejection + native skip
    ben_img = upload(client, OCR_FIX / "03_ben_clean.png")
    ocr_id = ocr_of(client, ben_img["id"])
    status, img_pdf, error = wait(client, client.post("/api/v1/pdf/jobs", json={
        "operation": "image_to_pdf",
        "sources": [{"document_id": ben_img["id"]}]}).json()["id"])
    assert status == "succeeded", error
    status, searchable, error = wait(client, client.post(
        "/api/v1/pdf/jobs", json={
            "operation": "searchable", "ocr_result_id": ocr_id,
            "sources": [{"document_id": img_pdf["document_id"]}]})
        .json()["id"])
    assert status == "succeeded", error
    extracted = client.get(
        f"/api/v1/pdf/text/{searchable['document_id']}").json()["pages"][0]
    assert any("\u0980" <= ch <= "\u09ff" for ch in extracted), extracted
    # mismatched OCR (belongs to ben_img, applied to native english PDF)
    status, _, _ = wait(client, client.post("/api/v1/pdf/jobs", json={
        "operation": "searchable", "ocr_result_id": ocr_id,
        "sources": [{"document_id": eng["id"]}]}).json()["id"], confirm=False)
    assert status == "failed"

    # redaction: pixels destroyed, no original image object/metadata/text
    mixed = upload(client, OCR_FIX / "05_mixed_clean.png")
    status, redacted, error = wait(client, client.post("/api/v1/pdf/jobs", json={
        "operation": "redact",
        "regions": [{"x": 0, "y": 0, "width": 900, "height": 250},
                    {"x": 0, "y": 250, "width": 500, "height": 200}],
        "sources": [{"document_id": mixed["id"]}]}).json()["id"])
    assert status == "succeeded", error
    data = client.get(
        f"/api/v1/documents/{redacted['document_id']}/download").content
    reader = PdfReader(io.BytesIO(data))
    assert not (reader.metadata and reader.metadata.title)
    assert "Chowdhury" not in (reader.pages[0].extract_text() or "")
    images = reader.pages[0].images
    assert images
    img = Image.open(io.BytesIO(images[0].data)).convert("RGB")
    # top band of rebuilt raster is solid black where regions were applied
    top = img.crop((0, 0, img.width // 2, max(1, img.height // 20)))
    assert all(px == (0, 0, 0) for px in list(top.getdata())[::37])
