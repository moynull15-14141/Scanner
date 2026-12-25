import os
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
            c.post("/api/v1/auth/setup", json={"username":"admin","display_name":"Synthetic Admin","password":"synthetic-test-password","workspace_name":"Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={"username":"admin","password":"synthetic-test-password"})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c

def test_carryover(client):
    profile = client.post("/api/v1/profiles", json={"display_name":"ARIF"}).json()
    body = {"profile_id": profile["id"], "mappings": [], "origin": "http://127.0.0.1",
            "tab_id": 1, "fingerprint": "x", "mapping_version": 1}
    bad = client.post("/api/v1/forms/extension/preview", json=body,
                      headers={"authorization": "Bearer invalid-token"})
    assert bad.status_code == 401, bad.text
    token = client.post("/api/v1/forms/extension/token").json()["token"]
    good = client.post("/api/v1/forms/extension/preview", json=body,
                       headers={"authorization": f"Bearer {token}"})
    assert good.status_code == 200, good.text
    client.post("/api/v1/forms/extension/token/revoke")
    revoked = client.post("/api/v1/forms/extension/preview", json=body,
                          headers={"authorization": f"Bearer {token}"})
    assert revoked.status_code == 401
    # view-only share cannot download
    doc = client.post("/api/v1/documents",
        content=(FIX/"pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename":"n.pdf","title":"doc"}).json()
    share = client.post("/api/v1/admin/shares", json={
        "document_id": doc["id"], "confirmed": True, "scope": "view"}).json()
    with TestClient(app) as anon:
        assert anon.get(f"/api/v1/admin/shares/download/{share['token']}").status_code == 403
        assert anon.get(f"/api/v1/admin/shares/access/{share['token']}").status_code == 200
    # backup archive + isolated verify (F-DATA-001/003/005, F-DATA-007)
    import tempfile
    outside = Path(tempfile.mkdtemp(prefix="scaner-backup-test-"))
    archive = outside / "carryover.zip"
    created = client.post("/api/v1/admin/backup/archive", json={
        "destination": str(archive),
        "passphrase": "synthetic-recovery-passphrase"})
    assert created.status_code == 200, created.text
    created = created.json()
    assert created["database_included"] is True
    assert archive.exists()

    verify = client.post("/api/v1/admin/backup/verify", json={
        "archive": str(archive),
        "passphrase": "synthetic-recovery-passphrase"}).json()
    # F-DATA-007: this returned verified=false for every entry on Windows
    # because storage keys held backslashes while zip names used slashes.
    assert verify["verified"] is True, verify["problems"]
    # Completeness is reported separately from integrity, so a partial
    # backup can never be described simply as "verified".
    assert "complete" in verify
    assert verify["manifest_authenticated"] is True
    assert verify["database_cross_checked"] is True
    assert verify["entries_hashed"] == verify["entries"]
    assert verify["primary_workspace_modified"] is False
    # collection review
    collection = client.post("/api/v1/admin/collections", json={"title":"req"}).json()
    with TestClient(app) as anon:
        anon.post(f"/api/v1/admin/collections/upload/{collection['token']}",
                  content=(FIX/"ocr-synthetic/01_eng_clean.png").read_bytes(),
                  params={"filename":"in.png"})
    review = client.post(f"/api/v1/admin/collections/{collection['id']}/review").json()
    assert review["status"] == "accepted" and review["verified"] is False

def test_overlay_and_batch_limit(client):
    profile = client.post("/api/v1/profiles", json={"display_name": "OVERLAY"}).json()
    client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
        "field_key": "full_name", "value": "ARIF CHOWDHURY", "scope": "person"})
    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    for f in detail["fields"]:
        client.post(f"/api/v1/profiles/{profile['id']}/fields/{f['id']}/verify",
                    json={"justification": "synthetic"})
    doc = client.post("/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "flat.pdf", "title": "flat"}).json()
    body = {"document_id": doc["id"], "profile_id": profile["id"],
            "fields": [{"source_key": "full_name", "x": 100, "y": 700, "page": 0}]}
    preview = client.post("/api/v1/forms/overlay", json=body).json()
    assert preview["proposed"]["full_name"] == "ARIF CHOWDHURY"
    done = client.post("/api/v1/forms/overlay",
                       json={**body, "confirmed": True}).json()
    assert done["document_id"]
    recipe = client.post("/api/v1/templates/recipes", json={
        "name": "limit", "steps": [{"operation": "pdf_compress"}]}).json()
    too_many = client.post("/api/v1/templates/batch", json={
        "recipe_id": recipe["id"], "document_ids": ["x"] * 21})
    assert too_many.status_code == 422
