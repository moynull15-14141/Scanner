import os

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402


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


def test_extension_flow(client):
    profile = client.post("/api/v1/profiles", json={
        "display_name": "ARIF CHOWDHURY"}).json()
    for key, value in [("full_name", "ARIF CHOWDHURY"),
                       ("date_of_birth", "1990-01-15"),
                       ("secret_note", "unverified")]:
        client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
            "field_key": key, "value": value, "scope": "person"})
    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    for field in detail["fields"]:
        if field["field_key"] != "secret_note":
            client.post(
                f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
                json={"justification": "synthetic"})
    body = {"profile_id": profile["id"], "origin": "http://127.0.0.1:8899",
            "tab_id": 7, "fingerprint": "full_name:text|dob:date",
            "mappings": [
                {"target": "full_name", "source_key": "full_name"},
                {"target": "date_of_birth", "source_key": "date_of_birth"},
                {"target": "notes", "source_key": "secret_note"},
                {"target": "password", "source_key": "full_name"}]}
    preview = client.post("/api/v1/forms/extension/preview",
                          json=body).json()
    assert preview["proposed"]["full_name"] == "ARIF CHOWDHURY"
    assert any(b["target"] == "notes" for b in preview["blocked"])
    assert any(b["target"] == "password" for b in preview["blocked"])
    # wrong origin rejected and nonce consumed
    r = client.post("/api/v1/forms/extension/confirm", json={
        "nonce": preview["nonce"], "origin": "http://evil.example",
        "tab_id": 7, "fingerprint": body["fingerprint"]})
    assert r.status_code == 409
    # fresh preview, correct confirm, single-use
    preview = client.post("/api/v1/forms/extension/preview",
                          json=body).json()
    confirmed = client.post("/api/v1/forms/extension/confirm", json={
        "nonce": preview["nonce"], "origin": body["origin"],
        "tab_id": 7, "fingerprint": body["fingerprint"]})
    assert confirmed.status_code == 200
    assert confirmed.json()["approved_fields"]["date_of_birth"] == "1990-01-15"
    r = client.post("/api/v1/forms/extension/confirm", json={
        "nonce": preview["nonce"], "origin": body["origin"],
        "tab_id": 7, "fingerprint": body["fingerprint"]})
    assert r.status_code == 409  # single-use / stale
