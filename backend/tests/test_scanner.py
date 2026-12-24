import os
os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")
import pytest
from fastapi.testclient import TestClient
from scaner.db.models import Base
from scaner.db.session import engine
from scaner.main import app

@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={"username":"admin","display_name":"Synthetic Admin","password":"synthetic-test-password","workspace_name":"Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={"username":"admin","password":"synthetic-test-password"})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c

def test_synthetic_scanner(client):
    devices = client.get("/api/v1/scanner/devices").json()["devices"]
    assert devices[0]["hardware_verified"] is False
    result = client.post("/api/v1/scanner/scan", json={"pages": 2, "dpi": 300})
    assert result.status_code == 201, result.text
    assert result.json()["pages"] == 2
    wia = client.post("/api/v1/scanner/scan", json={"device_id": "wia"})
    assert wia.status_code == 501
