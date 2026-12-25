import os
import time

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.core.crypto import decrypt_bytes, encrypt_bytes  # noqa: E402
from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def test_health_and_unauthorized(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    assert client.get("/api/v1/system/info").status_code == 401
    assert client.post("/api/v1/jobs", json={}).status_code == 401


def test_setup_login_job_lock_logout(client):
    assert client.get("/api/v1/auth/setup-status").json()["needs_setup"] is True
    r = client.post("/api/v1/auth/setup", json={
        "username": "admin", "display_name": "Synthetic Admin",
        "password": "synthetic-test-password",
        "workspace_name": "Professional Workspace"})
    assert r.status_code == 201, r.text
    # second setup rejected; wrong password rejected
    assert client.post("/api/v1/auth/setup", json={
        "username": "x", "display_name": "x",
        "password": "synthetic-test-password"}).status_code == 409
    assert client.post("/api/v1/auth/login", json={
        "username": "admin", "password": "wrong-password"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={
        "username": "admin", "password": "synthetic-test-password"})
    assert r.status_code == 200, r.text
    csrf = r.json()["csrf_token"]
    assert r.json()["role"] == "admin"
    assert client.get("/api/v1/auth/me").json()["user"]["username"] == "admin"
    info = client.get("/api/v1/system/info").json()
    assert info["encryption"]["production_plaintext_fallback"] is False
    # CSRF required for mutations
    assert client.post("/api/v1/jobs", json={}).status_code == 403
    r = client.post("/api/v1/jobs", json={"type": "demo_progress"},
                    headers={"x-csrf-token": csrf, "idempotency-key": "demo-1"})
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    # idempotent replay returns same job
    r2 = client.post("/api/v1/jobs", json={"type": "demo_progress"},
                     headers={"x-csrf-token": csrf, "idempotency-key": "demo-1"})
    assert r2.json()["id"] == job_id
    for _ in range(40):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] == "succeeded":
            break
        time.sleep(0.25)
    assert job["status"] == "succeeded" and job["progress"] == 100
    # lock blocks protected actions; unlock restores
    assert client.post("/api/v1/auth/lock",
                       headers={"x-csrf-token": csrf}).status_code == 200
    assert client.get("/api/v1/system/info").status_code == 423
    assert client.post("/api/v1/auth/unlock",
                       json={"password": "synthetic-test-password"},
                       headers={"x-csrf-token": csrf}).status_code == 200
    assert client.get("/api/v1/system/info").status_code == 200
    assert client.post("/api/v1/auth/logout",
                       headers={"x-csrf-token": csrf}).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_field_encryption_roundtrip():
    master = os.urandom(32)
    payload = encrypt_bytes(master, b"synthetic-value")
    assert b"synthetic-value" not in str(payload).encode()
    assert decrypt_bytes(master, payload) == b"synthetic-value"
