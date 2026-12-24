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
from scaner.modules.extraction import engine as ex  # noqa: E402

OCR_FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures/ocr-synthetic"
ID_FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures/identity-synthetic"


def test_engine_rules():
    assert ex.classify("Passport\nNationality: X\nSurname: Y")["document_type"] \
        == "passport_like"
    assert ex.classify("National ID Card\nFather: A\nMother: B")["document_type"] \
        == "nid_like"
    assert ex.classify("lorem ipsum dolor sit amet")["document_type"] == "unknown"
    # Bengali digits + leading zeros preserved for identifiers
    norm = ex.normalize_value("০০১২৩", "identifier")
    assert norm["normalized"] == "00123"
    # ambiguous two-digit year never guessed
    amb = ex.normalize_value("12/01/90", "date")
    assert amb["normalized"] is None and amb["status"] == "ambiguous"
    assert ex.normalize_value("১২ January ২০২৭", "date")["normalized"] \
        == "2027-01-12"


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


def ocr_then_extract(client, path, language="ben+eng", override=""):
    r = client.post("/api/v1/documents", content=path.read_bytes(),
                    params={"filename": path.name, "title": path.name})
    doc = r.json()
    r = client.post("/api/v1/ocr/jobs", json={
        "document_id": doc["id"], "language": language})
    job_id = r.json()["id"]
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded":
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        ocr_id = json.loads(db.get(Job, job_id).result_json)["ocr_result_id"]
    r = client.post("/api/v1/extraction/jobs", json={
        "ocr_result_id": ocr_id, "document_type": override})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded":
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        result_id = json.loads(
            db.get(Job, job_id).result_json)["extraction_result_id"]
        assert "Chowdhury" not in db.get(Job, job_id).result_json
    return client.get(f"/api/v1/extraction/results/{result_id}").json()


def test_classification_and_candidates(client):
    mixed = ocr_then_extract(client, OCR_FIX / "05_mixed_clean.png")
    assert mixed["document_type"] in ("generic", "unknown")
    fields = {c["field_id"]: c for c in mixed["candidates"]}
    assert "reference" in fields or "date" in fields
    for c in mixed["candidates"]:
        assert c["status"] == "candidate"
        assert c["source_region"]["width"] > 0
        assert c["source_tokens"]
    passport = ocr_then_extract(client, ID_FIX / "01_passport_clean.png")
    assert passport["document_type"] == "passport_like", passport["classification"]
    nid = ocr_then_extract(client, ID_FIX / "07_nid_english_clean.png")
    assert nid["document_type"] == "nid_like", nid["classification"]
    unknown = ocr_then_extract(
        client, OCR_FIX.parent / "synthetic/01_clean_small_a4.png",
        language="eng")
    assert unknown["document_type"] == "unknown"
    # manual override recorded
    forced = ocr_then_extract(client, OCR_FIX / "05_mixed_clean.png",
                              override="generic")
    assert forced["document_type"] == "generic" and forced["manual_override"]
    # decisions separate from evidence; encrypted at rest
    r = client.put(f"/api/v1/extraction/results/{mixed['id']}/decisions",
                   json={"decisions": [{"field_id": "reference",
                                         "action": "rejected", "value": ""}]})
    assert r.status_code == 200
    again = client.get(f"/api/v1/extraction/results/{mixed['id']}").json()
    assert again["decisions"][0]["action"] == "rejected"
    assert again["candidates"] == mixed["candidates"]
    from scaner.core.config import settings
    enc = list(Path(settings.data_dir).glob("ocr/**/extraction-*.enc"))
    assert enc and b"Chowdhury" not in enc[0].read_bytes()


def test_custom_schema(client):
    r = client.post("/api/v1/extraction/schemas", json={
        "name": "Office form", "fields": [
            {"id": "applicant", "label_en": "Applicant", "label_bn": "আবেদনকারী",
             "aliases": ["name"], "type": "text", "required": True},
            {"id": "ref_no", "label_en": "Reference", "label_bn": "রেফারেন্স",
             "aliases": ["reference"], "type": "identifier"}]})
    assert r.status_code == 201, r.text
    schemas = client.get("/api/v1/extraction/schemas").json()["schemas"]
    assert any(s.get("custom") for s in schemas)
    assert {s["id"] for s in schemas} >= {"passport_like", "nid_like", "generic"}
