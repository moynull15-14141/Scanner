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


def test_search_readiness_lifecycle(client):
    profile = client.post("/api/v1/profiles", json={
        "display_name": "ARIF CHOWDHURY",
        "fields": {"surname": "CHOWDHURY", "date_of_birth": "1990-01-15",
                   "phone": "01000000000"}}).json()
    pid = profile["id"]
    # search by name and identifier/contact
    assert client.get("/api/v1/profiles/search",
                      params={"q": "chowdhury"}).json()["profiles"]
    assert client.get("/api/v1/profiles/search",
                      params={"q": "0100000"}).json()["profiles"]
    # unverified manual fields are never reusable
    readiness = client.get(f"/api/v1/profiles/{pid}/readiness").json()
    assert readiness["reusable_count"] == 0
    # field verification requires justification, then becomes reusable
    surname = [f for f in profile["fields"]
               if f["field_key"] == "surname"][0]
    r = client.post(f"/api/v1/profiles/{pid}/fields/{surname['id']}/verify",
                    json={"justification": ""})
    assert r.status_code == 422
    r = client.post(f"/api/v1/profiles/{pid}/fields/{surname['id']}/verify",
                    json={"justification": "checked against source document"})
    assert r.status_code == 200
    readiness = client.get(f"/api/v1/profiles/{pid}/readiness").json()
    assert readiness["reusable_count"] == 1
    # controlled export of selected fields only
    exported = client.post(f"/api/v1/profiles/{pid}/export",
                           json={"field_ids": [surname["id"]]}).json()
    assert exported["fields"][0]["value"] == "CHOWDHURY"
    assert len(exported["fields"]) == 1
    # duplicate suggestion without auto-merge
    client.post("/api/v1/profiles", json={
        "display_name": "Arif Chowdhury",
        "fields": {"surname": "CHOWDHURY", "date_of_birth": "1990-01-15"}})
    suggestions = client.get("/api/v1/profiles/duplicates").json()["suggestions"]
    assert suggestions and suggestions[0]["action"] == \
        "review_only_no_auto_merge"
    assert len(client.get("/api/v1/profiles").json()["profiles"]) >= 2
