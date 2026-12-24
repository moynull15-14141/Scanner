import json
import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base, Job, ProfileField  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402

ID_FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures/identity-synthetic"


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


def wait_job(client, job_id):
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded":
            return
        time.sleep(0.3)
    raise AssertionError("job did not succeed")


def identity_result(client, name, doc_type, verify):
    path = ID_FIX / name
    doc = client.post("/api/v1/documents", content=path.read_bytes(),
                      params={"filename": name, "title": name}).json()
    job_id = client.post("/api/v1/ocr/jobs", json={
        "document_id": doc["id"], "language": "ben+eng"}).json()["id"]
    wait_job(client, job_id)
    with SessionLocal() as db:
        ocr_id = json.loads(db.get(Job, job_id).result_json)["ocr_result_id"]
    job_id = client.post("/api/v1/identity/jobs", json={
        "ocr_result_id": ocr_id, "document_type": doc_type}).json()["id"]
    wait_job(client, job_id)
    with SessionLocal() as db:
        result_id = json.loads(
            db.get(Job, job_id).result_json)["identity_result_id"]
    if verify:
        client.put(f"/api/v1/identity/results/{result_id}/verify",
                   json={"verifications": verify})
    return doc, result_id


def test_profile_lifecycle(client):
    # unverified candidates cannot create a profile
    _, unverified_id = identity_result(
        client, "01_passport_clean.png", "passport_like", None)
    r = client.post("/api/v1/profiles/from-identity",
                    json={"identity_result_id": unverified_id})
    assert r.status_code == 422

    verify = [
        {"field_id": "surname", "action": "verified", "value": "CHOWDHURY"},
        {"field_id": "given_names", "action": "verified", "value": "ARIF"},
        {"field_id": "date_of_birth", "action": "verified",
         "value": "1990-01-15"},
        {"field_id": "document_number", "action": "verified",
         "value": "SYN000142"},
        {"field_id": "expiry_date", "action": "verified",
         "value": "2032-01-14"},
    ]
    doc, result_id = identity_result(
        client, "01_passport_clean.png", "passport_like", verify)
    # document_number was conflicting (0/O): justification required
    r = client.post("/api/v1/profiles/from-identity",
                    json={"identity_result_id": result_id})
    assert r.status_code == 422
    r = client.post("/api/v1/profiles/from-identity", json={
        "identity_result_id": result_id,
        "justifications": {k: "reviewer confirmed against source document"
                           for k in ("document_number", "given_names",
                                     "surname", "expiry_date")}})
    assert r.status_code == 201, r.text
    profile = r.json()
    fields = {f["field_key"]: f for f in profile["fields"]}
    assert fields["surname"]["human_verified"] is True
    assert fields["surname"]["autofill_eligible"] is True
    assert fields["document_number"]["scope"] == "document"
    assert fields["document_number"]["link_id"]
    # values encrypted at rest
    with SessionLocal() as db:
        stored = db.query(ProfileField).all()
        assert all("CHOWDHURY" not in f.value_encrypted for f in stored)

    # attach NID (Bangla) as second document
    nid_doc, nid_result = identity_result(
        client, "08_nid_bangla_clean.png", "nid_like",
        [{"field_id": "full_name", "action": "verified",
          "value": "আরিফ চৌধুরী"},
         {"field_id": "date_of_birth", "action": "verified",
          "value": "1990-01-15"}])
    r = client.post(f"/api/v1/profiles/{profile['id']}/documents", json={
        "document_id": nid_doc["id"], "document_type": "nid_like",
        "role": "front", "identity_result_id": nid_result})
    assert r.status_code == 201, r.text
    assert len(r.json()["documents"]) == 2

    # second passport (renewal) with different expiry: document-instance field
    doc2, result2 = identity_result(
        client, "02_passport_degraded.png", "passport_like",
        [{"field_id": "document_number", "action": "verified",
          "value": "SYN000999"},
         {"field_id": "expiry_date", "action": "verified",
          "value": "2037-01-14"}])
    r = client.post(f"/api/v1/profiles/{profile['id']}/documents", json={
        "document_id": doc2["id"], "document_type": "passport_like",
        "identity_result_id": result2,
        "justifications": {"document_number": "renewed passport reviewed",
                           "expiry_date": "renewed passport reviewed"}})
    assert r.status_code == 201, r.text
    expiries = [f["value"] for f in r.json()["fields"]
                if f["field_key"] == "expiry_date"]
    assert set(expiries) == {"2032-01-14", "2037-01-14"}

    # manual custom field: unverified, never autofill-eligible
    r = client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
        "field_key": "preferred_airline", "value": "Synthetic Air"})
    assert r.status_code == 201
    custom = [f for f in r.json()["fields"]
              if f["field_key"] == "preferred_airline"][0]
    assert custom["human_verified"] is False
    assert custom["autofill_eligible"] is False
    # silent overwrite blocked
    r = client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
        "field_key": "preferred_airline", "value": "Other Air"})
    assert r.status_code == 409

    # unrelated subject cannot be linked silently
    other_doc, other_result = identity_result(
        client, "07_nid_english_clean.png", "nid_like",
        [{"field_id": "date_of_birth", "action": "verified",
          "value": "1985-05-05"}])
    r = client.post(f"/api/v1/profiles/{profile['id']}/documents", json={
        "document_id": other_doc["id"], "document_type": "nid_like",
        "identity_result_id": other_result})
    assert r.status_code == 409
