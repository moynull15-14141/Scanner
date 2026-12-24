import io
import os
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402

PDF_FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures/pdf-synthetic"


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


def test_form_fill(client):
    profile = client.post("/api/v1/profiles", json={
        "display_name": "ARIF CHOWDHURY"}).json()
    for key, value in [("full_name", "ARIF CHOWDHURY"),
                       ("date_of_birth", "1990-01-15"),
                       ("service_choice", "Travel Support"),
                       ("consent_given", "yes"),
                       ("unverified_note", "should not fill")]:
        client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
            "field_key": key, "value": value, "scope": "person"})
    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    for field in detail["fields"]:
        if field["field_key"] != "unverified_note":
            client.post(
                f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
                json={"justification": "synthetic check"})
    form = client.post("/api/v1/documents",
                       content=(PDF_FIX / "acroform_synthetic.pdf").read_bytes(),
                       params={"filename": "acroform.pdf",
                               "title": "Synthetic form"}).json()
    discovered = client.get(f"/api/v1/forms/discover/{form['id']}").json()
    assert {f["name"] for f in discovered["fields"]} >= {
        "full_name", "date_of_birth", "service", "consent"}
    template = client.post("/api/v1/forms/templates", json={
        "name": "Synthetic service form",
        "mappings": [
            {"target": "full_name", "source_key": "full_name"},
            {"target": "date_of_birth", "source_key": "date_of_birth",
             "transform": "date_dmy"},
            {"target": "service", "source_key": "service_choice",
             "transform": "option"},
            {"target": "consent", "source_key": "consent_given",
             "transform": "checkbox"},
            {"target": "notes", "source_key": "unverified_note"},
        ]}).json()
    body = {"profile_id": profile["id"], "template_id": template["id"],
            "document_id": form["id"]}
    preview = client.post("/api/v1/forms/preview", json=body).json()
    assert preview["proposed"]["full_name"] == "ARIF CHOWDHURY"
    assert preview["proposed"]["date_of_birth"] == "15/01/1990"
    assert preview["proposed"]["service"] == "Travel Support"
    assert any(b["target"] == "notes" for b in preview["blocked"])
    # stale binding rejected
    r = client.post("/api/v1/forms/confirm",
                    json={**body, "binding": "stale"})
    assert r.status_code == 409
    confirmed = client.post("/api/v1/forms/confirm",
                            json={**body, "binding": preview["binding"]})
    assert confirmed.status_code == 200, confirmed.text
    data = client.get(
        f"/api/v1/documents/{confirmed.json()['document_id']}/download").content
    fields = PdfReader(io.BytesIO(data)).get_fields()
    assert fields["full_name"]["/V"] == "ARIF CHOWDHURY"
    assert fields["date_of_birth"]["/V"] == "15/01/1990"
    assert "should not fill" not in data.decode("latin-1")
    # blocked field mapping refused
    r = client.post("/api/v1/forms/templates", json={
        "name": "bad", "mappings": [
            {"target": "password", "source_key": "full_name"}]})
    assert r.status_code == 422
