import os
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


def test_case_package(client):
    profile = client.post("/api/v1/profiles", json={
        "display_name": "ARIF CHOWDHURY"}).json()
    doc = client.post(
        "/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "native.pdf", "title": "Synthetic doc"}).json()
    template = client.post("/api/v1/cases/templates", json={
        "name": "Generic application", "purpose": "general",
        "items": [{"item": "ID copy"}, {"item": "Form"}]}).json()
    assert template["version"] >= 1
    case = client.post("/api/v1/cases", json={
        "title": "Synthetic case", "profile_id": profile["id"],
        "document_ids": [doc["id"]],
        "subjects": [{"profile_id": profile["id"], "role": "primary"}],
        "priority": "high", "assignee": "Admin", "due_date": "2027-01-15",
        "checklist": [{"item": "ID copy", "state": "reviewed", "done": True},
                      {"item": "Form", "state": "missing"}],
        "notes": [{"text": "note"}]}).json()
    assert case["progress_percent"] == 50
    assert len(case["missing"]) == 1
    # wrong subject blocked
    r = client.post(f"/api/v1/cases/{case['id']}/package", json={
        "items": [{"document_id": doc["id"], "profile_id": "someone-else"}],
        "format": "zip", "confirmed": True})
    assert r.status_code == 422
    # preview then confirmed ZIP package stored encrypted
    items = [{"document_id": doc["id"], "profile_id": profile["id"]}]
    preview = client.post(f"/api/v1/cases/{case['id']}/package",
                          json={"items": items, "format": "zip"}).json()
    assert preview["preview"] is True
    assert preview["manifest"][0]["order"] == 1
    assert len(preview["manifest"][0]["sha256"]) == 64
    done = client.post(f"/api/v1/cases/{case['id']}/package", json={
        "items": items, "format": "zip", "confirmed": True}).json()
    assert done["document_id"]
    docs = client.get("/api/v1/documents").json()["documents"]
    package = next(d for d in docs if d["id"] == done["document_id"])
    assert package["document_type"] == "case_package"
    # PDF package too
    done_pdf = client.post(f"/api/v1/cases/{case['id']}/package", json={
        "items": items, "format": "pdf", "confirmed": True}).json()
    assert done_pdf["document_id"]
    with TestClient(app) as anon:
        assert anon.get("/api/v1/cases").status_code in (401, 403)
