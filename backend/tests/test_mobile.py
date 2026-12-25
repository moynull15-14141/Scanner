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

def test_mobile_pairing(client):
    pairing = client.post("/api/v1/mobile/pairings").json()
    data = (FIX / "ocr-synthetic/01_eng_clean.png").read_bytes()
    with TestClient(app) as anon:
        blocked = anon.post("/api/v1/mobile/upload", content=data,
                            params={"filename": "cap.png"},
                            headers={"x-scaner-pairing": pairing["token"]})
        assert blocked.status_code == 403  # desktop confirmation required
    client.post(f"/api/v1/mobile/pairings/{pairing['id']}/confirm")
    with TestClient(app) as anon:
        upload = anon.post("/api/v1/mobile/upload", content=data,
                           params={"filename": "cap.png"},
                           headers={"x-scaner-pairing": pairing["token"]})
        assert upload.status_code == 200, upload.text
        assert upload.json()["verified"] is False
    client.post(f"/api/v1/mobile/pairings/{pairing['id']}/revoke")
    with TestClient(app) as anon:
        assert anon.post("/api/v1/mobile/upload", content=data,
                         params={"filename": "cap.png"},
                         headers={"x-scaner-pairing": pairing["token"]}).status_code == 403
