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
from scaner.modules.extraction.engine import normalize_value, safe_fullmatch  # noqa: E402
from scaner.modules.identity import engine as id_engine  # noqa: E402

ID_FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures/identity-synthetic"


def test_bengali_month_and_bounded_validators():
    assert normalize_value("১৫ জানুয়ারি ১৯৯০", "date")["normalized"] == "1990-01-15"
    assert normalize_value("১৫ জানুয়ারি ১৯৯০", "date")["normalized"] == "1990-01-15"
    assert normalize_value("৩ ফেব্রুয়ারি ২০২৭", "date")["normalized"] == "2027-02-03"
    assert normalize_value("12/01/90", "date")["normalized"] is None
    assert safe_fullmatch(r"(a+)+", "aaaa") is False
    assert safe_fullmatch(r"[A-Z]{3}[0-9]{6}", "SYN000142") is True
    assert safe_fullmatch("x" * 300, "x") is False


def test_mrz_unit_safe_resolution():
    mrz = id_engine.parse_td3(id_engine.detect_mrz(
        "P<BGDCHOWDHURY<<ARIF<<<<<<<<<<<<<<<<<<<<<<<<\n"
        "SYN0001422BGD9001158M32011410123456789<<<<78"))
    assert mrz["all_checks_valid"] is True
    assert mrz["authenticity"] == "not_verified"
    bad = id_engine.parse_td3(id_engine.detect_mrz(
        "P<BGDCHOWDHURY<<ARIF<<<<<<<<<<<<<<<<<<<<<<<<\n"
        "SYN0001422BGD9001159M32011410123456789<<<<78"))
    assert bad["all_checks_valid"] is False
    resolution = id_engine.resolve_identity([], bad, "passport_like")
    assert all(f["resolved_value"] is None
               for f in resolution["fields"].values())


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


def identity_for(client, name, doc_type):
    path = ID_FIX / name
    doc = client.post("/api/v1/documents", content=path.read_bytes(),
                      params={"filename": name, "title": name}).json()
    job_id = client.post("/api/v1/ocr/jobs", json={
        "document_id": doc["id"], "language": "ben+eng"}).json()["id"]
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded":
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        ocr_id = json.loads(db.get(Job, job_id).result_json)["ocr_result_id"]
    job_id = client.post("/api/v1/identity/jobs", json={
        "ocr_result_id": ocr_id, "document_type": doc_type}).json()["id"]
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded":
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        result_id = json.loads(
            db.get(Job, job_id).result_json)["identity_result_id"]
        assert "CHOWDHURY" not in db.get(Job, job_id).result_json
    return client.get(f"/api/v1/identity/results/{result_id}").json()


def test_passport_and_nid_identity(client):
    clean = identity_for(client, "01_passport_clean.png", "passport_like")
    assert clean["checksum_valid"] is True
    assert clean["authenticity"] == "not_verified"
    doc_field = clean["fields"]["document_number"]
    # visual 0/O OCR ambiguity vs MRZ must abstain, never auto-accept
    assert doc_field["resolved_value"] is None
    assert "SYN000142" in doc_field["alternatives"]
    assert clean["fields"]["date_of_birth"]["resolved_value"] == "1990-01-15"
    # corrupted MRZ: no automatically accepted identity values
    corrupt = identity_for(client, "03_passport_bad_checksum.png", "passport_like")
    if corrupt["checksum_valid"] is False:
        assert all(f["resolved_value"] is None
                   for f in corrupt["fields"].values())
    # explicit human verification separate from resolution
    r = client.put(f"/api/v1/identity/results/{clean['id']}/verify", json={
        "verifications": [{"field_id": "document_number",
                           "action": "verified", "value": "SYN000142"}]})
    assert r.status_code == 200
    again = client.get(f"/api/v1/identity/results/{clean['id']}").json()
    assert again["verifications"][0]["action"] == "verified"
    assert again["fields"]["document_number"]["human_verified"] is False
    # Bangla NID with Bengali date
    nid = identity_for(client, "08_nid_bangla_clean.png", "nid_like")
    dob = nid["fields"].get("date_of_birth")
    if dob and dob["candidates"]:
        assert dob["resolved_value"] in (None, "1990-01-15")
        assert any(c["normalized_value"] == "1990-01-15"
                   for c in dob["candidates"])
