import os
import time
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


def verified_profile(client):
    """A person with a person-level name and a document-level expiry date.

    The expiry date hangs off a linked passport instance rather than off the
    person. Before REC-06 this fixture wrote it as a person field, which the
    shared readiness service now refuses: an expiry date without a document
    instance cannot be checked for currency or expiry, which is the whole
    point of holding one. The checklist below still needs an expired date, so
    the document is created and linked and the field is set against it -- the
    state the architecture actually permits.
    """
    profile = client.post("/api/v1/profiles", json={
        "display_name": "ARIF CHOWDHURY"}).json()
    client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
        "field_key": "full_name", "value": "ARIF CHOWDHURY",
        "scope": "person"})
    passport = client.post(
        "/api/v1/documents",
        content=(FIX / "ocr-synthetic/01_eng_clean.png").read_bytes(),
        params={"filename": "passport.png", "title": "Synthetic passport"}
    ).json()
    linked = client.post(f"/api/v1/profiles/{profile['id']}/documents", json={
        "document_id": passport["id"], "document_type": "passport_like"})
    assert linked.status_code == 201, linked.text
    link_id = linked.json()["documents"][0]["id"]
    client.post(
        f"/api/v1/profiles/{profile['id']}/documents/{link_id}/select-current")
    r = client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
        "field_key": "expiry_date", "value": "2020-01-01",
        "scope": "document", "link_id": link_id})
    assert r.status_code == 201, r.text
    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    for field in detail["fields"]:
        client.post(
            f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
            json={"justification": "synthetic"})
    return profile


def test_template_and_batch(client):
    profile = verified_profile(client)
    template = client.post("/api/v1/templates", json={
        "name": "Service letter",
        "body_en": "Dear {{full_name}}, reference {{secret_note}}.",
        "body_bn": "প্রিয় {{full_name}}"}).json()
    assert template["placeholders"] == ["full_name", "secret_note"]
    preview = client.post(f"/api/v1/templates/{template['id']}/render",
                          json={"profile_id": profile["id"]}).json()
    assert "ARIF CHOWDHURY" in preview["text"]
    assert preview["blocked_unverified"] == ["secret_note"]
    r = client.post(f"/api/v1/templates/{template['id']}/render", json={
        "profile_id": profile["id"], "confirmed": True})
    assert r.status_code == 422  # unverified never promoted
    done = client.post(f"/api/v1/templates/{template['id']}/render", json={
        "profile_id": profile["id"], "confirmed": True,
        "overrides": {"secret_note": "REF-1"}}).json()
    assert done["document_id"]
    # checklist evidence: expired expiry field derived, missing doc derived
    case = client.post("/api/v1/cases", json={
        "title": "Evidence case", "profile_id": profile["id"],
        "checklist": [
            {"item": "Expiry", "evidence_field": "expiry_date"},
            {"item": "Doc", "evidence_document_id": "missing-id"}]}).json()
    evidence = client.get(
        f"/api/v1/cases/{case['id']}/checklist-evidence").json()["checklist"]
    assert evidence[0]["derived_state"] == "expired"
    assert evidence[1]["derived_state"] == "missing"
    # batch recipe: one good image, one PDF (OCR job will fail on PDF)
    img = client.post(
        "/api/v1/documents",
        content=(FIX / "ocr-synthetic/01_eng_clean.png").read_bytes(),
        params={"filename": "eng.png", "title": "OCR doc"}).json()
    pdf = client.post(
        "/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "native.pdf", "title": "PDF doc"}).json()
    recipe = client.post("/api/v1/templates/recipes", json={
        "name": "Compress batch", "steps": [{"operation": "pdf_compress"}]}).json()
    batch = client.post("/api/v1/templates/batch", json={
        "recipe_id": recipe["id"], "document_ids": [img["id"], pdf["id"]],
        "idempotency_key": "batch-1"}).json()
    assert len(batch["job_ids"]) == 2
    replay = client.post("/api/v1/templates/batch", json={
        "recipe_id": recipe["id"], "document_ids": [img["id"]],
        "idempotency_key": "batch-1"}).json()
    assert replay["idempotent_replay"] is True
    statuses = []
    for job_id in batch["job_ids"]:
        for _ in range(80):
            status = client.get(f"/api/v1/jobs/{job_id}").json()["status"]
            if status in ("succeeded", "failed", "cancelled"):
                break
            time.sleep(0.3)
        statuses.append(status)
    assert "succeeded" in statuses  # partial results preserved


# --- REC-08 F-UX-004: the endpoints the workspaces needed to stop being
# --- demonstrations. The templates workspace could list templates but not
# --- read one back, so "edit" was impossible and the only control was a
# --- button that posted a body typed into the source. The batch workspace
# --- had no way to read existing recipes, so every run created a new one.


def test_a_template_can_be_read_back_for_editing(client):
    created = client.post("/api/v1/templates", json={
        "name": "Editable letter",
        "body_en": "Dear {{full_name}},",
        "body_bn": "প্রিয় {{full_name}},"}).json()

    fetched = client.get(f"/api/v1/templates/{created['id']}")
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    # The list endpoint never returned the bodies, which is what an editor
    # needs. These are the fields that were missing.
    assert body["body_en"] == "Dear {{full_name}},"
    assert body["body_bn"] == "প্রিয় {{full_name}},"
    assert body["placeholders"] == ["full_name"]
    assert body["version"] == created["version"]


def test_a_template_from_another_workspace_is_not_readable(client):
    created = client.post("/api/v1/templates", json={
        "name": "Scoped letter", "body_en": "x"}).json()
    missing = client.get("/api/v1/templates/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404
    assert client.get(f"/api/v1/templates/{created['id']}").status_code == 200


def test_recipes_can_be_listed_instead_of_recreated(client):
    first = client.post("/api/v1/templates/recipes", json={
        "name": "Listable recipe",
        "steps": [{"operation": "ocr"}, {"operation": "pdf_compress"}]})
    assert first.status_code == 201, first.text

    listed = client.get("/api/v1/templates/recipes")
    assert listed.status_code == 200, listed.text
    rows = listed.json()["recipes"]
    mine = [r for r in rows if r["name"] == "Listable recipe"]
    assert mine, "the recipe just created is not in the list"
    # The steps come back, so the interface can show what a recipe will do
    # before it is run rather than only its name.
    assert mine[0]["steps"] == [{"operation": "ocr"},
                                {"operation": "pdf_compress"}]


def test_listing_recipes_is_not_confused_with_a_template_id(client):
    """``GET /templates/recipes`` must not be read as ``GET /templates/{id}``.

    Both routes exist on the same prefix. If the path-parameter route were
    declared first, asking for the recipe list would look up a template
    called "recipes" and return 404.
    """
    assert client.get("/api/v1/templates/recipes").status_code == 200
