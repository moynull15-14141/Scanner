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


def test_admin_settings_sharing_collection(client):
    user = client.post("/api/v1/admin/users", json={
        "username": "operator1", "display_name": "Synthetic Operator",
        "password": "synthetic-operator-password", "role": "operator"})
    assert user.status_code == 201, user.text
    users = client.get("/api/v1/admin/users").json()["users"]
    assert any(u["username"] == "operator1" for u in users)
    updated = client.patch(f"/api/v1/admin/users/{user.json()['id']}",
                           json={"status": "deactivated"}).json()
    assert updated["status"] == "deactivated"
    settings = client.put("/api/v1/admin/settings", json={
        "language": "bn", "retention_days": 180,
        "ocr_language": "ben+eng", "session_minutes": 240}).json()
    assert settings["settings"]["language"] == "bn"
    doc = client.post(
        "/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "native.pdf", "title": "Share doc"}).json()
    preview = client.post("/api/v1/admin/shares",
                          json={"document_id": doc["id"]}).json()
    assert preview["preview"] is True
    share = client.post("/api/v1/admin/shares", json={
        "document_id": doc["id"], "confirmed": True}).json()
    with TestClient(app) as anon:
        access = anon.get(f"/api/v1/admin/shares/access/{share['token']}")
        assert access.status_code == 200
        assert access.json()["scope"] == "view"
    client.post(f"/api/v1/admin/shares/{share['share_id']}/revoke")
    with TestClient(app) as anon:
        assert anon.get(
            f"/api/v1/admin/shares/access/{share['token']}"
        ).status_code == 403
    collection = client.post("/api/v1/admin/collections", json={
        "title": "Synthetic request"}).json()
    with TestClient(app) as anon:
        upload = anon.post(
            f"/api/v1/admin/collections/upload/{collection['token']}",
            content=(FIX / "ocr-synthetic/01_eng_clean.png").read_bytes(),
            params={"filename": "incoming.png"})
        assert upload.status_code == 200, upload.text
        assert upload.json()["verified"] is False
    # Select this test's own collection by id. Taking queue[0] made the
    # assertion depend on module execution order: another module's reviewed
    # collection could sort first and the status would be its, not ours.
    queue = client.get("/api/v1/admin/collections").json()["collections"]
    mine = next((c for c in queue if c["id"] == collection["id"]), None)
    assert mine is not None, "the collection just created is not in the queue"
    assert mine["status"] == "received_pending_review"
    # blanket checklist completion without evidence rejected
    case = client.post("/api/v1/cases", json={
        "title": "Guard case",
        "checklist": [{"item": "Form", "state": "missing"}]}).json()
    r = client.patch(f"/api/v1/cases/{case['id']}", json={
        "title": "Guard case",
        "checklist": [{"item": "Form", "state": "reviewed", "done": True}]})
    assert r.status_code == 422
