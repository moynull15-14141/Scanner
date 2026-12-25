"""REC-04 section 3: core workflow integrity.

Covers the three API findings carried into this batch and the lifecycle rules
the brief names:

* F-API-001 -- a job's result identifiers are reachable from the job itself.
* F-API-002 -- a version-specific download returns that version or errors,
  and never silently substitutes the latest.
* F-API-003 -- a single mapping template can be fetched by id.
* document and profile lifecycle changes revoke affected eligibility.
"""
import hashlib
import json
import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402

FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"
IMAGE = FIX / "identity-synthetic/01_passport_clean.png"
PDF = FIX / "pdf-synthetic/native_english.pdf"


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


@pytest.fixture(scope="module")
def imported(client):
    """A document with a known original and one derivative version."""
    payload = IMAGE.read_bytes()
    doc = client.post("/api/v1/documents", content=payload,
                      params={"filename": "passport.png",
                              "title": "Version subject"}).json()
    versions = client.get(f"/api/v1/documents/{doc['id']}/versions").json()
    original = versions["versions"][0]

    # A second version, so "the current one" and "the original" differ and
    # substitution is actually detectable.
    derivative_bytes = payload + b"\x00synthetic-derivative"
    added = client.post(
        f"/api/v1/documents/{doc['id']}/versions",
        content=derivative_bytes,
        params={"filename": "passport-corrected.png",
                "operation": "scan_correction"})
    assert added.status_code in (200, 201), added.text
    return {"doc": doc, "original": original,
            "original_bytes": payload,
            "derivative": added.json(),
            "derivative_bytes": derivative_bytes}


# ---------------------------------------------------------------------------
# F-API-002
# ---------------------------------------------------------------------------

def test_download_without_a_version_serves_the_current_one(client, imported):
    r = client.get(f"/api/v1/documents/{imported['doc']['id']}/download")
    assert r.status_code == 200
    assert r.content == imported["derivative_bytes"]
    assert r.headers["x-scaner-version-id"] == imported["derivative"]["id"]


def test_download_honours_an_explicit_version_id(client, imported):
    """REC-03: download ignored version_id and served the latest silently.

    That is how the strengthened REC-03 workflow script first produced a false
    immutability failure -- it asked for the original and was handed the
    derivative with no error.
    """
    r = client.get(f"/api/v1/documents/{imported['doc']['id']}/download",
                   params={"version_id": imported["original"]["id"]})
    assert r.status_code == 200, r.text
    assert r.content == imported["original_bytes"], \
        "the download silently substituted a different version"
    assert r.headers["x-scaner-version-id"] == imported["original"]["id"]
    assert r.headers["x-scaner-sha256"] == \
        hashlib.sha256(imported["original_bytes"]).hexdigest()


def test_an_unknown_version_is_an_error_not_a_substitution(client, imported):
    r = client.get(f"/api/v1/documents/{imported['doc']['id']}/download",
                   params={"version_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404, r.text
    assert r.json()["code"] == "document.version_not_found"


def test_a_version_of_another_document_is_refused(client, imported):
    other = client.post("/api/v1/documents", content=PDF.read_bytes(),
                        params={"filename": "other.pdf",
                                "title": "Other"}).json()
    r = client.get(f"/api/v1/documents/{other['id']}/download",
                   params={"version_id": imported["original"]["id"]})
    assert r.status_code == 404
    assert r.json()["code"] == "document.version_not_found"
    # And the reverse, so the check is not one-directional.
    other_versions = client.get(
        f"/api/v1/documents/{other['id']}/versions").json()["versions"]
    r = client.get(f"/api/v1/documents/{imported['doc']['id']}/download",
                   params={"version_id": other_versions[0]["id"]})
    assert r.status_code == 404


def test_preview_and_download_agree_on_the_same_version(client, imported):
    """Two endpoints resolving versions differently was the defect itself."""
    for version in (imported["original"], imported["derivative"]):
        preview = client.get(
            f"/api/v1/documents/{imported['doc']['id']}/preview",
            params={"version_id": version["id"]})
        download = client.get(
            f"/api/v1/documents/{imported['doc']['id']}/download",
            params={"version_id": version["id"]})
        assert preview.status_code == 200
        assert download.status_code == 200
        assert preview.content == download.content


# ---------------------------------------------------------------------------
# F-API-001
# ---------------------------------------------------------------------------

def _wait(client, job_id, timeout=180):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.4)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s")


def test_an_ocr_job_publishes_its_result_identifier(client, imported):
    """REC-03 had to list every OCR result and filter on job_id, because the
    job serializer omitted result_json entirely."""
    created = client.post("/api/v1/ocr/jobs", json={
        "document_id": imported["doc"]["id"],
        "version_id": imported["original"]["id"],
        "languages": ["eng"]})
    assert created.status_code in (200, 202), created.text
    job = _wait(client, created.json()["id"])
    assert job["status"] == "succeeded", job

    assert "result" in job, "the job serializer still omits the result"
    result_id = job["result"].get("ocr_result_id")
    assert result_id, f"no ocr_result_id on the job: {job['result']}"

    # And it names a real artefact belonging to this document.
    detail = client.get(f"/api/v1/ocr/results/{result_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["document_id"] == imported["doc"]["id"]


def test_a_job_result_never_publishes_pending_output_secrets(client,
                                                             imported):
    """result_json also carries the storage key and unwrapping payload of an
    output awaiting confirmation. Publishing those would hand out the object
    before anyone confirmed it, so the view is an allow-list."""
    from scaner.modules.jobs.router import RESULT_PUBLIC_KEYS, job_result_view

    for forbidden in ("pending_storage_key", "pending_encryption_json"):
        assert forbidden not in RESULT_PUBLIC_KEYS

    class _Fake:
        result_json = json.dumps({
            "pending": True,
            "pending_storage_key": "vault/secret/object.enc",
            "pending_encryption_json": {"wrapped_key": "zzz"},
            "operation": "image_to_pdf",
            "ocr_result_id": "r-1"})

    view = job_result_view(_Fake())
    assert view == {"pending": True, "operation": "image_to_pdf",
                    "ocr_result_id": "r-1"}


def test_a_malformed_result_does_not_break_the_job_endpoint(client):
    from scaner.modules.jobs.router import job_result_view

    class _Broken:
        result_json = "not json at all"

    class _NotADict:
        result_json = "[1, 2, 3]"

    assert job_result_view(_Broken()) == {}
    assert job_result_view(_NotADict()) == {}


# ---------------------------------------------------------------------------
# F-API-003
# ---------------------------------------------------------------------------

def test_a_template_can_be_fetched_by_id(client):
    created = client.post("/api/v1/forms/templates", json={
        "name": "REC-04 template",
        "mappings": [{"target": "full_name", "source_key": "full_name"}]})
    assert created.status_code == 201, created.text
    template_id = created.json()["id"]

    r = client.get(f"/api/v1/forms/templates/{template_id}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == template_id
    assert body["name"] == "REC-04 template"
    assert body["mappings"] == [{"target": "full_name",
                                 "source_key": "full_name"}]

    # It must agree with the list view, or callers would see two truths.
    listed = next(t for t in client.get(
        "/api/v1/forms/templates").json()["templates"]
        if t["id"] == template_id)
    assert listed == body


def test_an_unknown_template_is_a_404(client):
    r = client.get("/api/v1/forms/templates/"
                   "00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404
    assert r.json()["code"] == "forms.template_not_found"


# ---------------------------------------------------------------------------
# Profile lifecycle revokes eligibility (REC-04 section 3)
# ---------------------------------------------------------------------------

def _verified_profile(client, name):
    profile = client.post("/api/v1/profiles",
                          json={"display_name": name}).json()
    client.post(f"/api/v1/profiles/{profile['id']}/fields",
                json={"field_key": "full_name", "value": name,
                      "scope": "person"})
    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    for field in detail["fields"]:
        client.post(
            f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
            json={"justification": "synthetic"})
    return profile


def test_archiving_a_profile_revokes_reuse_without_destroying_anything(
        client):
    """The readiness engine has always refused reuse from a non-active
    profile, but nothing could change that status, so the rule was
    unreachable through the API and therefore untested."""
    profile = _verified_profile(client, "LIFECYCLE SUBJECT")
    before = client.get(
        f"/api/v1/profiles/{profile['id']}/readiness").json()
    assert before["reusable_count"] >= 1, \
        "nothing was reusable to begin with, so revocation proves nothing"
    field_count = len(client.get(
        f"/api/v1/profiles/{profile['id']}").json()["fields"])

    archived = client.post(f"/api/v1/profiles/{profile['id']}/lifecycle",
                           json={"status": "archived"})
    assert archived.status_code == 200, archived.text
    body = archived.json()
    assert body["status"] == "archived"
    assert body["previous_status"] == "active"
    assert body["reusable_count"] == 0

    after = client.get(f"/api/v1/profiles/{profile['id']}/readiness").json()
    assert not any(f["eligible"] for f in after["fields"])
    assert all("profile_not_active" in f["reasons"] for f in after["fields"])

    # Revoked, not destroyed.
    survived = client.get(f"/api/v1/profiles/{profile['id']}").json()
    assert len(survived["fields"]) == field_count
    assert survived["fields"][0]["value"]

    # And reactivating restores eligibility without re-verifying anything.
    restored = client.post(f"/api/v1/profiles/{profile['id']}/lifecycle",
                           json={"status": "active"})
    assert restored.status_code == 200
    assert restored.json()["reusable_count"] == before["reusable_count"]


def test_profile_lifecycle_rejects_an_unknown_status(client):
    profile = _verified_profile(client, "BAD STATUS SUBJECT")
    r = client.post(f"/api/v1/profiles/{profile['id']}/lifecycle",
                    json={"status": "deleted"})
    assert r.status_code == 422
    assert r.json()["code"] == "profile.invalid_status"
    assert client.get(f"/api/v1/profiles/{profile['id']}"
                      ).json()["status"] == "active"


def test_profile_lifecycle_is_scoped_to_the_workspace(client):
    r = client.post("/api/v1/profiles/"
                    "00000000-0000-0000-0000-000000000000/lifecycle",
                    json={"status": "archived"})
    assert r.status_code == 404
