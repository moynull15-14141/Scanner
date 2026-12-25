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

FIXTURES = Path(__file__).resolve().parents[3] / "feasibility/fixtures/ocr-synthetic"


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


def run_ocr(client, doc, language):
    r = client.post("/api/v1/ocr/jobs", json={
        "document_id": doc["id"], "language": language})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    for _ in range(80):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.3)
    assert job["status"] == "succeeded", job
    with SessionLocal() as db:
        result_id = json.loads(db.get(Job, job_id).result_json)["ocr_result_id"]
        # job metadata must never contain OCR text
        assert "SYNTHETIC" not in db.get(Job, job_id).result_json
    return client.get(f"/api/v1/ocr/results/{result_id}").json()


def test_english_bangla_mixed_ocr(client):
    eng = run_ocr(client, upload(client, "01_eng_clean.png"), "eng")
    assert "SYNTHETIC" in eng["raw_text"].upper()
    assert eng["words"] and eng["words"][0]["confidence"] >= 0
    assert eng["engine_version"].lower().startswith("tesseract")
    ben = run_ocr(client, upload(client, "03_ben_clean.png"), "ben+eng")
    assert any("\u0980" <= ch <= "\u09ff" for ch in ben["raw_text"])
    mixed = run_ocr(client, upload(client, "05_mixed_clean.png"), "ben+eng")
    assert any("\u0980" <= ch <= "\u09ff" for ch in mixed["raw_text"])
    assert mixed["version_id"]
    # encrypted at rest: ciphertext file contains no plaintext text
    from scaner.core.config import settings
    enc_files = list(Path(settings.data_dir).glob("ocr/**/*.enc"))
    assert enc_files
    assert b"SYNTHETIC" not in enc_files[0].read_bytes()
    # corrected transcription separate, raw immutable, UTF-8 export
    corrected = mixed["raw_text"] + "\nসংশোধিত লাইন"
    r = client.put(f"/api/v1/ocr/results/{mixed['id']}/transcription",
                   json={"text": corrected})
    assert r.status_code == 200 and r.json()["has_corrected"] is True
    again = client.get(f"/api/v1/ocr/results/{mixed['id']}").json()
    assert again["raw_text"] == mixed["raw_text"]
    assert again["corrected_text"] == corrected
    exported = client.get(f"/api/v1/ocr/results/{mixed['id']}/export.txt")
    assert "সংশোধিত লাইন" in exported.text
    assert "charset=utf-8" in exported.headers["content-type"]


def test_ocr_failure_and_cancel_retry(client):
    doc = upload(client, "01_eng_clean.png")
    r = client.post("/api/v1/ocr/jobs", json={
        "document_id": doc["id"], "language": "fra"})
    assert r.status_code == 422
    r = client.post("/api/v1/ocr/jobs", json={
        "document_id": "missing", "language": "eng"})
    assert r.status_code == 404
    # cancel + retry a queued job
    with SessionLocal() as db:
        from scaner.db.models import User
        user = db.query(User).first()
        job = Job(workspace_id=user.workspace_id if hasattr(user, "workspace_id")
                  else db.query(Job).first().workspace_id,
                  type="ocr_extract", status="cancelled",
                  payload_json=json.dumps({"document_id": doc["id"],
                                           "version_id": "", "language": "eng"}),
                  created_by=user.id)
        db.add(job)
        db.commit()
        job_id = job.id
    r = client.post(f"/api/v1/jobs/{job_id}/retry")
    assert r.status_code == 202
    retry_id = r.json()["id"]
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{retry_id}").json()["status"] == "succeeded":
            break
        time.sleep(0.3)
    assert client.get(f"/api/v1/jobs/{retry_id}").json()["status"] == "succeeded"
    # source integrity unchanged
    integrity = client.get(f"/api/v1/documents/{doc['id']}/integrity").json()
    assert integrity["all_match"] is True
