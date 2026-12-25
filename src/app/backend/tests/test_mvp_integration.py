import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base, Job  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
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


def wait(client, job_id):
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] in (
                "succeeded", "failed"):
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        return job.status, json.loads(job.result_json or "{}")


def test_end_to_end(client):
    # import -> OCR -> identity -> profile -> case -> PDF fill -> extension
    passport = client.post(
        "/api/v1/documents",
        content=(FIX / "identity-synthetic/01_passport_clean.png").read_bytes(),
        params={"filename": "passport.png", "title": "Synthetic passport"}
    ).json()
    job_id = client.post("/api/v1/ocr/jobs", json={
        "document_id": passport["id"], "language": "ben+eng"}).json()["id"]
    status, result = wait(client, job_id)
    assert status == "succeeded"
    job_id = client.post("/api/v1/identity/jobs", json={
        "document_type": "passport_like",
        "ocr_result_id": result["ocr_result_id"]}).json()["id"]
    status, result = wait(client, job_id)
    assert status == "succeeded"
    identity = client.get(
        f"/api/v1/identity/results/{result['identity_result_id']}").json()
    verifications = []
    for key, field in identity["fields"].items():
        value = field.get("resolved_value") or field.get("resolved") or (
            field["alternatives"][0] if field.get("alternatives") else None)
        if value:
            verifications.append({"field_id": key, "action": "verified",
                                  "value": str(value)})
    client.put(
        f"/api/v1/identity/results/{result['identity_result_id']}/verify",
        json={"verifications": verifications})
    profile = client.post("/api/v1/profiles/from-identity", json={
        "identity_result_id": result["identity_result_id"],
        "justifications": {v["field_id"]: "synthetic e2e" for v in verifications}})
    assert profile.status_code in (200, 201), profile.text
    profile = profile.json()
    # case grouping + checklist
    case = client.post("/api/v1/cases", json={
        "title": "Synthetic case", "profile_id": profile["id"],
        "document_ids": [passport["id"]],
        "checklist": [{"item": "passport", "done": True},
                      {"item": "form", "done": False}]})
    assert case.status_code == 201, case.text
    assert client.get("/api/v1/cases").json()["cases"]
    # scoped extension token issue/revoke
    token = client.post("/api/v1/forms/extension/token").json()
    # Scopes are now the shared autofill scopes used by every integration
    # client, not an extension-private namespace.
    assert set(token["scope"].split(",")) == {
        "autofill:confirm", "autofill:discover", "autofill:preview"}
    assert token["token_id"]
    assert client.post(
        "/api/v1/forms/extension/token/revoke").json()["revoked"] >= 1
    # unauthorized request blocked
    with TestClient(app) as anon:
        assert anon.get("/api/v1/cases").status_code in (401, 403)


def test_native_host_protocol():
    host = Path(__file__).resolve().parents[2] / \
        "extension/native-host/scaner_host.py"
    message = json.dumps({"action": "unknown"}).encode()
    proc = subprocess.run(
        [sys.executable, str(host)],
        input=struct.pack("=I", len(message)) + message,
        capture_output=True, timeout=20)
    length = struct.unpack("=I", proc.stdout[:4])[0]
    response = json.loads(proc.stdout[4:4 + length])
    assert response["error"] in ("not_authenticated",)
