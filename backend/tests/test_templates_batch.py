import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402

FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"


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


def verified_profile(client):
    profile = client.post("/api/v1/profiles", json={
        "display_name": "ARIF CHOWDHURY"}).json()
    for key, value in [("full_name", "ARIF CHOWDHURY"),
                       ("expiry_date", "2020-01-01")]:
        client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
            "field_key": key, "value": value, "scope": "person"})
    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    for field in detail["fields"]:
        client.post(
            f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
            json={"justification": "synthetic"})
    return profile


def test_template_and_batch(client):
    profile = verified_profile(client)
    template = client.post("/api/v1/templates", json={
        "name": "Service letter",
        "body_en": "Dear {{full_name}}, reference {{secret_note}}.",
        "body_bn": "প্রিয় {{full_name}}"}).json()
    assert template["placeholders"] == ["full_name", "secret_note"]
    preview = client.post(f"/api/v1/templates/{template['id']}/render",
                          json={"profile_id": profile["id"]}).json()
    assert "ARIF CHOWDHURY" in preview["text"]
    assert preview["blocked_unverified"] == ["secret_note"]
    r = client.post(f"/api/v1/templates/{template['id']}/render", json={
        "profile_id": profile["id"], "confirmed": True})
    assert r.status_code == 422  # unverified never promoted
    done = client.post(f"/api/v1/templates/{template['id']}/render", json={
        "profile_id": profile["id"], "confirmed": True,
        "overrides": {"secret_note": "REF-1"}}).json()
    assert done["document_id"]
    # checklist evidence: expired expiry field derived, missing doc derived
    case = client.post("/api/v1/cases", json={
        "title": "Evidence case", "profile_id": profile["id"],
        "checklist": [
            {"item": "Expiry", "evidence_field": "expiry_date"},
            {"item": "Doc", "evidence_document_id": "missing-id"}]}).json()
    evidence = client.get(
        f"/api/v1/cases/{case['id']}/checklist-evidence").json()["checklist"]
    assert evidence[0]["derived_state"] == "expired"
    assert evidence[1]["derived_state"] == "missing"
    # batch recipe: one good image, one PDF (OCR job will fail on PDF)
    img = client.post(
        "/api/v1/documents",
        content=(FIX / "ocr-synthetic/01_eng_clean.png").read_bytes(),
        params={"filename": "eng.png", "title": "OCR doc"}).json()
    pdf = client.post(
        "/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "native.pdf", "title": "PDF doc"}).json()
    recipe = client.post("/api/v1/templates/recipes", json={
        "name": "Compress batch", "steps": [{"operation": "pdf_compress"}]}).json()
    batch = client.post("/api/v1/templates/batch", json={
        "recipe_id": recipe["id"], "document_ids": [img["id"], pdf["id"]],
        "idempotency_key": "batch-1"}).json()
    assert len(batch["job_ids"]) == 2
    replay = client.post("/api/v1/templates/batch", json={
        "recipe_id": recipe["id"], "document_ids": [img["id"]],
        "idempotency_key": "batch-1"}).json()
    assert replay["idempotent_replay"] is True
    statuses = []
    for job_id in batch["job_ids"]:
        for _ in range(80):
            status = client.get(f"/api/v1/jobs/{job_id}").json()["status"]
            if status in ("succeeded", "failed", "cancelled"):
                break
            time.sleep(0.3)
        statuses.append(status)
    assert "succeeded" in statuses  # partial results preserved
