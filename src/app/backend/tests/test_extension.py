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


def _verified_profile(client):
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
    return profile


def test_extension_requires_a_token(client):
    """F-SEC-001: the endpoint used to fail OPEN.

    ``_check_bearer`` returned immediately when no Authorization header was
    present, so the scope check never ran and this cookie-authenticated
    session drove the endpoint with no token at all. This test asserted that
    behaviour and so protected the defect.
    """
    profile = _verified_profile(client)
    body = {"profile_id": profile["id"], "origin": "http://127.0.0.1:8899",
            "tab_id": 7, "fingerprint": "full_name:text",
            "mappings": [{"target": "full_name", "source_key": "full_name"}]}

    # No token at all.
    r = client.post("/api/v1/forms/extension/preview", json=body)
    assert r.status_code == 401, r.text
    assert r.json()["code"] == "forms.token_required"

    # Malformed header.
    r = client.post("/api/v1/forms/extension/preview", json=body,
                    headers={"authorization": "Token abc"})
    assert r.status_code == 401

    # Unknown token.
    r = client.post("/api/v1/forms/extension/preview", json=body,
                    headers={"authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401
    assert r.json()["code"] == "integration.token_invalid"


def test_extension_flow(client):
    profile = _verified_profile(client)
    issued = client.post("/api/v1/forms/extension/token").json()
    auth = {"authorization": f"Bearer {issued['token']}"}

    body = {"profile_id": profile["id"], "origin": "http://127.0.0.1:8899",
            "tab_id": 7, "fingerprint": "full_name:text|dob:date",
            "mappings": [
                {"target": "full_name", "source_key": "full_name"},
                {"target": "date_of_birth", "source_key": "date_of_birth"},
                {"target": "notes", "source_key": "secret_note"},
                {"target": "password", "source_key": "full_name"}]}
    preview = client.post("/api/v1/forms/extension/preview",
                          json=body, headers=auth).json()
    assert preview["proposed"]["full_name"] == "ARIF CHOWDHURY"
    assert any(b["target"] == "notes" for b in preview["blocked"])
    assert any(b["target"] == "password" for b in preview["blocked"])
    assert "password" not in preview["proposed"]

    confirm_base = {"origin": body["origin"], "tab_id": 7,
                    "fingerprint": body["fingerprint"],
                    "profile_id": profile["id"]}

    # A changed binding is refused.
    r = client.post("/api/v1/forms/extension/confirm", headers=auth, json={
        **confirm_base, "nonce": preview["nonce"], "binding": "stale"})
    assert r.status_code == 409

    # Fresh preview, correct confirm, then replay must fail.
    preview = client.post("/api/v1/forms/extension/preview",
                          json=body, headers=auth).json()
    confirmed = client.post("/api/v1/forms/extension/confirm", headers=auth,
                            json={**confirm_base, "nonce": preview["nonce"],
                                  "binding": preview["binding"]})
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["approved_fields"]["date_of_birth"] == "1990-01-15"
    assert confirmed.json()["automatic_submission"] is False

    r = client.post("/api/v1/forms/extension/confirm", headers=auth,
                    json={**confirm_base, "nonce": preview["nonce"],
                          "binding": preview["binding"]})
    assert r.status_code == 409  # single-use


def test_extension_token_revocation_is_immediate(client):
    """F-SEC-004: tokens are rows, so revocation is real and auditable."""
    profile = _verified_profile(client)
    issued = client.post("/api/v1/forms/extension/token").json()
    auth = {"authorization": f"Bearer {issued['token']}"}
    body = {"profile_id": profile["id"], "origin": "http://127.0.0.1:8899",
            "tab_id": 1, "fingerprint": "f",
            "mappings": [{"target": "full_name", "source_key": "full_name"}]}

    assert client.post("/api/v1/forms/extension/preview", json=body,
                       headers=auth).status_code == 200

    assert client.post("/api/v1/forms/extension/token/revoke"
                       ).json()["revoked"] >= 1

    r = client.post("/api/v1/forms/extension/preview", json=body, headers=auth)
    assert r.status_code == 401
    assert r.json()["code"] == "integration.token_revoked"
