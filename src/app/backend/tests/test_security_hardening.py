import io
import os
import zipfile
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest
from fastapi.testclient import TestClient

from scaner.db.models import Base
from scaner.db.session import engine
from scaner.main import app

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


def test_security_hardening(client):
    # malicious ZIP traversal rejected
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../evil.txt", "x")
    r = client.post("/api/v1/documents", content=buffer.getvalue(),
                    params={"filename": "evil.zip", "title": "evil"})
    assert r.status_code == 422
    # share download exact version + revocation
    doc = client.post(
        "/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "native.pdf", "title": "Share doc"}).json()
    share = client.post("/api/v1/admin/shares", json={
        "document_id": doc["id"], "confirmed": True,
        "scope": "download"}).json()
    with TestClient(app) as anon:
        download = anon.get(f"/api/v1/admin/shares/download/{share['token']}")
        assert download.status_code == 200
        assert download.content.startswith(b"%PDF")
    client.post(f"/api/v1/admin/shares/{share['share_id']}/revoke")
    with TestClient(app) as anon:
        assert anon.get(
            f"/api/v1/admin/shares/download/{share['token']}"
        ).status_code == 403
    # --- retention (F-DATA-004) -------------------------------------
    # This previously asserted ``legal_hold_protected is True`` against a
    # hardcoded constant: the response said so whether or not any hold
    # existed, and no document was ever examined. The assertion could not
    # fail, so it proved nothing.
    from datetime import UTC, datetime, timedelta

    from scaner.db.models import Document
    from scaner.db.session import SessionLocal

    synthetic_pdf = (FIX / "pdf-synthetic/native_english.pdf").read_bytes()
    held_id = client.post(
        "/api/v1/documents", content=synthetic_pdf,
        params={"filename": "held.pdf", "title": "Held"}).json()["id"]
    doomed_id = client.post(
        "/api/v1/documents", content=synthetic_pdf,
        params={"filename": "doomed.pdf", "title": "Doomed"}).json()["id"]

    past = datetime.now(UTC) - timedelta(days=1)
    with SessionLocal() as db:
        held = db.get(Document, held_id)
        held.legal_hold = True
        held.retain_until = past
        doomed = db.get(Document, doomed_id)
        doomed.retain_until = past
        db.commit()

    # A dry run must report accurately and destroy nothing.
    preview = client.post("/api/v1/admin/retention/run",
                          json={"dry_run": True}).json()
    assert preview["dry_run"] is True
    assert preview["legal_hold_protected"] is True
    assert held_id in [p["document_id"] for p in preview["protected"]]
    assert doomed_id in [r["document_id"] for r in preview["removed"]]
    assert all(r["applied"] is False for r in preview["removed"])
    assert client.get(f"/api/v1/documents/{doomed_id}").status_code == 200, \
        "dry run must not remove anything"

    applied = client.post("/api/v1/admin/retention/run",
                          json={"dry_run": False}).json()
    assert applied["dry_run"] is False
    assert applied["documents_protected_by_legal_hold"] >= 1
    assert held_id in [p["document_id"] for p in applied["protected"]]
    assert doomed_id in [r["document_id"] for r in applied["removed"]]
    # The held document survives; the expired one does not.
    assert client.get(f"/api/v1/documents/{held_id}").status_code == 200
    assert client.get(f"/api/v1/documents/{doomed_id}").status_code == 404
    # Physical-erasure limits are stated rather than implied.
    assert any("not guaranteed" in limit.lower()
               for limit in applied["limitations"])

    backup = client.post("/api/v1/admin/backup").json()
    assert backup["documents"] >= 1
    assert len(backup["manifest_sha256"]) == 64
    # audit filtering, no sensitive values
    events = client.get("/api/v1/system/audit",
                        params={"action": "share.downloaded"}).json()
    assert events["events"]
    assert "ARIF" not in str(events)
    # deactivated user session revoked immediately
    user = client.post("/api/v1/admin/users", json={
        "username": "tempuser", "display_name": "Temp",
        "password": "synthetic-temp-password", "role": "viewer"}).json()
    with TestClient(app) as other:
        login = other.post("/api/v1/auth/login", json={
            "username": "tempuser", "password": "synthetic-temp-password"})
        assert login.status_code == 200
        client.patch(f"/api/v1/admin/users/{user['id']}",
                     json={"status": "deactivated"})
        assert other.get("/api/v1/auth/me").status_code in (401, 403)
