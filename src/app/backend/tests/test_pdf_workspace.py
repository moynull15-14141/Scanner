import io
import json
import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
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


def run_pdf(client, body):
    job_id = client.post("/api/v1/pdf/jobs", json=body).json()["id"]
    for _ in range(80):
        status = client.get(f"/api/v1/jobs/{job_id}").json()["status"]
        if status in ("succeeded", "failed"):
            break
        time.sleep(0.3)
    result = {}
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        status, result, error = job.status, json.loads(
            job.result_json or "{}"), job.error_code
    if status == "succeeded" and result.get("pending"):
        preview = client.get(f"/api/v1/pdf/jobs/{job_id}/pending-preview")
        assert preview.status_code == 200 and preview.content
        confirmed = client.post(f"/api/v1/pdf/jobs/{job_id}/confirm")
        result["document_id"] = confirmed.json()["document_id"]
        result["pending"] = False
    return status, result, error


def download(client, document_id):
    return client.get(f"/api/v1/documents/{document_id}/download").content


def test_pdf_operations(client):
    eng = upload(client, PDF_FIX / "native_english.pdf")
    ben = upload(client, PDF_FIX / "native_bangla.pdf")
    info = client.get(f"/api/v1/pdf/inspect/{eng['id']}").json()
    assert info["page_count"] >= 1 and info["protected"] is False
    # merge
    status, result, error = run_pdf(client, {
        "operation": "merge", "title": "Merged",
        "sources": [{"document_id": eng["id"]}, {"document_id": ben["id"]}]})
    assert status == "succeeded", error
    merged = PdfReader(io.BytesIO(download(client, result["document_id"])))
    assert len(merged.pages) == info["page_count"] + \
        client.get(f"/api/v1/pdf/inspect/{ben['id']}").json()["page_count"]
    # extract first page + rotate
    status, result, error = run_pdf(client, {
        "operation": "rotate", "title": "Rotated",
        "sources": [{"document_id": eng["id"], "pages": [0]}]})
    assert status == "succeeded", error
    rotated = PdfReader(io.BytesIO(download(client, result["document_id"])))
    assert int(rotated.pages[0].get("/Rotate", 0)) == 90
    # image to PDF A4 dimensions
    img = upload(client, OCR_FIX / "01_eng_clean.png")
    status, result, error = run_pdf(client, {
        "operation": "image_to_pdf", "title": "Image PDF",
        "sources": [{"document_id": img["id"]}]})
    assert status == "succeeded", error
    out = client.get(f"/api/v1/pdf/inspect/{result['document_id']}").json()
    assert abs(out["pages"][0]["width_pt"] - 595.27) < 2
    # source integrity: original still downloadable and unchanged page count
    assert client.get(f"/api/v1/pdf/inspect/{eng['id']}").json()[
        "page_count"] == info["page_count"]
    # output encrypted at rest
    from scaner.core.config import settings
    enc = list(Path(settings.data_dir).rglob("*.enc"))
    assert enc and all(b"%PDF" not in p.read_bytes()[:8] for p in enc)


def test_readiness_revoked_when_source_inaccessible(client):
    profile = client.post("/api/v1/profiles", json={
        "display_name": "Synthetic Person"}).json()
    doc = upload(client, OCR_FIX / "01_eng_clean.png")
    detail = client.post(f"/api/v1/profiles/{profile['id']}/documents", json={
        "document_id": doc["id"], "document_type": "passport_like"}).json()
    link = detail["documents"][0]
    client.post(f"/api/v1/profiles/{profile['id']}/documents/"
                f"{link['id']}/select-current")
    client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
        "field_key": "document_number", "value": "SYN000142",
        "scope": "document", "link_id": link["id"]})
    field = [f for f in client.get(f"/api/v1/profiles/{profile['id']}")
             .json()["fields"] if f["field_key"] == "document_number"][0]
    client.post(f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
                json={"justification": "checked"})
    readiness = client.get(f"/api/v1/profiles/{profile['id']}/readiness").json()
    assert readiness["reusable_count"] == 1
    # delete source evidence -> eligibility revoked
    r = client.delete(f"/api/v1/documents/{doc['id']}")
    assert r.status_code in (200, 204), r.text
    readiness = client.get(f"/api/v1/profiles/{profile['id']}/readiness").json()
    assert readiness["reusable_count"] == 0
    assert "source_evidence_inaccessible" in \
        readiness["fields"][0]["reasons"]
