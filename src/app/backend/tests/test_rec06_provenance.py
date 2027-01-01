"""REC-06 addendum: document provenance at the shared service boundary.

The observation that started this: a synthetic browser form received a
passport number, an issue date and an expiry date while the extension panel
correctly reported that the selected person had no linked documents. Both
halves were telling the truth. The values existed -- written through
``POST /profiles/{id}/fields`` with ``scope="person"`` -- and no document
instance existed, because none was ever needed.

That is the defect. ``_readiness`` reached its document checks only when the
stored ``scope`` said ``document``, and ``scope`` is supplied by the caller.
A document-level key stored as a person field therefore skipped currency,
expiry, lifecycle and evidence-accessibility checks entirely and became
reusable on verification alone.

Expected, per the approved architecture (C20 canonical keys, C21 no silent
merge, U09 "confirm ... current passport before disclosure"): a
document-specific value is reusable only when a current, active, unexpired,
accessible document instance of a permitted type stands behind it.

These tests pin that at the boundary every surface calls -- so the fix cannot
hold for the browser and miss the companion, which is how it happened.
"""
import os
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base, ProfileField  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402

PASSWORD = "synthetic-test-password"
FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"
IMAGE = FIX / "ocr-synthetic/01_eng_clean.png"

ALL_SCOPES = ["autofill:discover", "autofill:preview", "autofill:confirm"]


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": PASSWORD,
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": PASSWORD})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


# ----------------------------------------------------------------- helpers

def make_profile(client, name="Synthetic Subject"):
    return client.post("/api/v1/profiles",
                       json={"display_name": name, "fields": {}}).json()


def attach_document(client, profile_id, *, document_type="passport_like",
                    title="Synthetic passport", current=True):
    doc = client.post("/api/v1/documents", content=IMAGE.read_bytes(),
                      params={"filename": "doc.png", "title": title}).json()
    linked = client.post(f"/api/v1/profiles/{profile_id}/documents", json={
        "document_id": doc["id"], "document_type": document_type})
    assert linked.status_code == 201, linked.text
    link = [d for d in linked.json()["documents"]
            if d["document_id"] == doc["id"]][0]
    if current:
        client.post(f"/api/v1/profiles/{profile_id}/documents/"
                    f"{link['id']}/select-current")
    return doc, link["id"]


def set_field(client, profile_id, key, value, *, link_id="", scope="person",
              justification=""):
    return client.post(f"/api/v1/profiles/{profile_id}/fields", json={
        "field_key": key, "value": value, "scope": scope, "link_id": link_id,
        "justification": justification})


def verify_all(client, profile_id):
    detail = client.get(f"/api/v1/profiles/{profile_id}").json()
    for field in detail["fields"]:
        client.post(f"/api/v1/profiles/{profile_id}/fields/"
                    f"{field['id']}/verify",
                    json={"justification": "synthetic reviewer check"})
    return client.get(f"/api/v1/profiles/{profile_id}").json()


def readiness(client, profile_id):
    return client.get(f"/api/v1/profiles/{profile_id}/readiness").json()


def reasons_for(report, field_key):
    return [f["reasons"] for f in report["fields"]
            if f["field_key"] == field_key]


def mint(client):
    r = client.post("/api/v1/integration/token", json={
        "client": "browser_extension", "scopes": ALL_SCOPES,
        "label": "rec06 provenance"})
    assert r.status_code == 201, r.text
    return r.json()["token"]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def preview(client, token, profile_id, mappings, *, target_kind="browser_dom",
            context=None):
    return client.post("/api/v1/integration/autofill/preview",
                       headers=bearer(token),
                       json={"profile_id": profile_id, "mappings": mappings,
                             "target_kind": target_kind,
                             "context": context or {}})


# ----------------------------------------------- the reported observation

def test_a_document_field_cannot_be_stored_against_the_person(client):
    """The write that created the reported state is now refused outright.

    Refusing at the write rather than only at reuse matters: the operator is
    told which document instance to attach the value to, instead of the value
    sitting in the profile looking verified and turning out to be unusable
    the first time somebody tries to fill with it.
    """
    profile = make_profile(client, "No documents at all")
    for key in ("document_number", "issue_date", "expiry_date"):
        r = set_field(client, profile["id"], key, "SYN000142")
        assert r.status_code == 422, f"{key} was accepted at person scope"
        assert r.json()["code"] == \
            "profile.document_field_requires_instance"

    # And the person still holds nothing, so nothing can be proposed.
    assert readiness(client, profile["id"])["total_fields"] == 0


def test_a_person_field_is_still_accepted_at_person_scope(client):
    """The guard must not have swept up ordinary person-level fields."""
    profile = make_profile(client, "Person fields")
    for key, value in [("full_name", "ARIF CHOWDHURY"),
                       ("date_of_birth", "1990-01-15"),
                       ("nationality", "Bangladeshi"),
                       ("email", "synthetic@example.invalid")]:
        r = set_field(client, profile["id"], key, value)
        assert r.status_code == 201, f"{key}: {r.text}"


def test_an_unknown_custom_key_is_treated_as_person_level(client):
    """Approved custom verified fields must keep working.

    Fail-closed is right for an unknown *control*; it is wrong for an unknown
    *field key*, because inventing a document requirement for a custom field
    nobody declared would refuse values the operator legitimately holds.
    """
    profile = make_profile(client, "Custom fields")
    r = set_field(client, profile["id"], "employer_reference", "REF-1")
    assert r.status_code == 201, r.text
    verify_all(client, profile["id"])
    assert reasons_for(readiness(client, profile["id"]),
                       "employer_reference") == [[]]


def test_legacy_rows_written_before_the_guard_fail_closed(client):
    """The guard is new; the data it refuses may already be in a workspace.

    A row written by an older build -- or by a direct database edit -- still
    has to be refused at reuse, or the fix only protects workspaces that were
    always clean.
    """
    profile = make_profile(client, "Legacy row")
    set_field(client, profile["id"], "full_name", "ARIF CHOWDHURY")
    with SessionLocal() as db:
        db.add(ProfileField(
            profile_id=profile["id"], link_id=None, scope="person",
            field_key="document_number",
            value_encrypted=_encrypted("SYN000142"),
            status="verified", human_verified=True, autofill_eligible=True))
        db.commit()

    report = readiness(client, profile["id"])
    assert reasons_for(report, "document_number") == \
        [["document_field_without_document_instance"]]

    token = mint(client)
    got = preview(client, token, profile["id"],
                  [{"target": "passport_no", "source_key": "document_number"}])
    assert got.status_code == 200, got.text
    assert got.json()["proposed"] == {}, \
        "a document value with no document instance was proposed"
    assert got.json()["blocked"][0]["reason"] == "not_eligible"


def _encrypted(value: str) -> str:
    from scaner.modules.profiles.router import _enc
    return _enc(value)


# ------------------------------------------------- document instance rules

def test_a_document_field_on_a_current_instance_is_reusable(client):
    profile = make_profile(client, "One passport")
    _, link_id = attach_document(client, profile["id"])
    assert set_field(client, profile["id"], "document_number", "SYN000142",
                     link_id=link_id, scope="document").status_code == 201
    verify_all(client, profile["id"])
    assert reasons_for(readiness(client, profile["id"]),
                       "document_number") == [[]]


def test_a_document_field_is_refused_when_its_instance_is_not_current(client):
    profile = make_profile(client, "Not current")
    _, link_id = attach_document(client, profile["id"], current=False)
    set_field(client, profile["id"], "document_number", "SYN000143",
              link_id=link_id, scope="document")
    verify_all(client, profile["id"])
    assert reasons_for(readiness(client, profile["id"]),
                       "document_number") == \
        [["document_not_selected_current"]]


def test_a_superseded_instance_takes_its_fields_with_it(client):
    profile = make_profile(client, "Superseded")
    _, link_id = attach_document(client, profile["id"])
    set_field(client, profile["id"], "document_number", "SYN000144",
              link_id=link_id, scope="document")
    verify_all(client, profile["id"])
    assert reasons_for(readiness(client, profile["id"]),
                       "document_number") == [[]]
    client.post(f"/api/v1/profiles/{profile['id']}/documents/"
                f"{link_id}/lifecycle", json={"status": "superseded"})
    reasons = reasons_for(readiness(client, profile["id"]),
                          "document_number")[0]
    assert "superseded" in reasons or "document_superseded" in reasons


def test_an_expired_document_blocks_its_own_fields(client):
    profile = make_profile(client, "Expired passport")
    _, link_id = attach_document(client, profile["id"])
    set_field(client, profile["id"], "document_number", "SYN000145",
              link_id=link_id, scope="document")
    set_field(client, profile["id"], "expiry_date", "2020-01-01",
              link_id=link_id, scope="document")
    verify_all(client, profile["id"])
    report = readiness(client, profile["id"])
    assert "document_expired" in reasons_for(report, "document_number")[0]
    assert "document_expired" in reasons_for(report, "expiry_date")[0]


def test_a_field_that_cannot_exist_on_that_document_type_is_refused(client):
    """Passport and NID field-type mismatch.

    A Bangladeshi NID carries no expiry date. An ``expiry_date`` attached to
    an ``nid_like`` instance is not a weakly-verified value: it is a value
    that cannot have come from that document.
    """
    profile = make_profile(client, "NID holder")
    _, nid_link = attach_document(client, profile["id"],
                                  document_type="nid_like", title="NID")
    assert set_field(client, profile["id"], "document_number", "1234567890",
                     link_id=nid_link, scope="document").status_code == 201
    r = set_field(client, profile["id"], "expiry_date", "2030-01-01",
                  link_id=nid_link, scope="document")
    assert r.status_code == 422
    assert r.json()["code"] == \
        "profile.field_not_valid_for_document_type"


def test_a_document_belonging_to_another_person_cannot_be_used(client):
    one = make_profile(client, "Owner")
    other = make_profile(client, "Someone else")
    _, link_id = attach_document(client, one["id"])
    r = set_field(client, other["id"], "document_number", "SYN000146",
                  link_id=link_id, scope="document")
    assert r.status_code == 404
    assert r.json()["code"] == "profile.link_not_found"


def test_an_unverified_document_value_is_never_proposed(client):
    profile = make_profile(client, "Unverified document value")
    _, link_id = attach_document(client, profile["id"])
    set_field(client, profile["id"], "document_number", "SYN000147",
              link_id=link_id, scope="document")
    # deliberately NOT verified
    assert reasons_for(readiness(client, profile["id"]),
                       "document_number") == [["unverified"]]


# --------------------------------------------- two passports, never mixed

def two_passports(client, name):
    profile = make_profile(client, name)
    _, first = attach_document(client, profile["id"], title="Passport one")
    set_field(client, profile["id"], "document_number", "SYN000001",
              link_id=first, scope="document")
    set_field(client, profile["id"], "issue_date", "2015-02-01",
              link_id=first, scope="document")
    set_field(client, profile["id"], "expiry_date", "2035-01-31",
              link_id=first, scope="document")
    _, second = attach_document(client, profile["id"], title="Passport two")
    set_field(client, profile["id"], "document_number", "SYN000002",
              link_id=second, scope="document",
              justification="renewed passport reviewed against source")
    set_field(client, profile["id"], "issue_date", "2025-03-01",
              link_id=second, scope="document",
              justification="renewed passport reviewed against source")
    set_field(client, profile["id"], "expiry_date", "2045-02-28",
              link_id=second, scope="document",
              justification="renewed passport reviewed against source")
    verify_all(client, profile["id"])
    return profile, first, second


def test_two_current_passports_are_handed_back_not_resolved(client):
    """Both eligible, so picking one is a decision only the operator can make.

    ``select-current`` is per document type, so the second attachment became
    current and the first did not -- which is already one answer. This test
    forces the harder state: both instances current at once, through the
    lifecycle the API exposes.
    """
    profile, first, second = two_passports(client, "Two passports")
    with SessionLocal() as db:
        from scaner.db.models import ProfileDocumentLink
        for link_id in (first, second):
            db.get(ProfileDocumentLink, link_id).is_current = True
        db.commit()

    token = mint(client)
    got = preview(client, token, profile["id"],
                  [{"target": "passport_no", "source_key": "document_number"}])
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["proposed"] == {}, "one of two passports was chosen silently"
    assert body["blocked"][0]["reason"] == "multiple_document_instances"
    assert sorted(body["blocked"][0]["explanation"]) == sorted([first, second])


def test_naming_the_instance_resolves_it(client):
    profile, first, second = two_passports(client, "Chosen instance")
    with SessionLocal() as db:
        from scaner.db.models import ProfileDocumentLink
        for link_id in (first, second):
            db.get(ProfileDocumentLink, link_id).is_current = True
        db.commit()

    token = mint(client)
    got = preview(client, token, profile["id"],
                  [{"target": "passport_no", "source_key": "document_number",
                    "link_id": second}]).json()
    assert got["proposed"] == {"passport_no": "SYN000002"}
    assert got["provenance"]["passport_no"]["link_id"] == second


def test_one_fill_never_draws_on_two_documents(client):
    """Each field names a different instance, each on its own is eligible.

    Nothing in a per-field check can catch this: the operator would receive a
    passport number from one document and an expiry date from another, both
    correctly labelled verified, describing a passport that does not exist.
    """
    profile, first, second = two_passports(client, "Mixed instances")
    with SessionLocal() as db:
        from scaner.db.models import ProfileDocumentLink
        for link_id in (first, second):
            db.get(ProfileDocumentLink, link_id).is_current = True
        db.commit()

    token = mint(client)
    body = preview(client, token, profile["id"], [
        {"target": "passport_no", "source_key": "document_number",
         "link_id": first},
        {"target": "expiry", "source_key": "expiry_date", "link_id": second},
    ]).json()
    assert body["proposed"] == {}, "values from two passports were combined"
    assert {b["reason"] for b in body["blocked"]} == {"mixed_document_instances"}


def test_changing_the_document_after_preview_invalidates_it(client):
    """Same target, same value, different document: still a material change.

    A value-for-value comparison would not notice -- the identifier can be the
    same string -- so the provenance is part of what the operator approved.
    """
    profile = make_profile(client, "Instance changed after preview")
    _, first = attach_document(client, profile["id"], title="Original")
    set_field(client, profile["id"], "document_number", "SYN000500",
              link_id=first, scope="document")
    verify_all(client, profile["id"])

    token = mint(client)
    staged = preview(client, token, profile["id"],
                     [{"target": "passport_no",
                       "source_key": "document_number"}]).json()
    assert staged["proposed"] == {"passport_no": "SYN000500"}

    _, second = attach_document(client, profile["id"], title="Replacement")
    set_field(client, profile["id"], "document_number", "SYN000500",
              link_id=second, scope="document",
              justification="replacement carries the same number")
    verify_all(client, profile["id"])
    client.post(f"/api/v1/profiles/{profile['id']}/documents/"
                f"{first}/lifecycle", json={"status": "superseded"})

    confirmed = client.post("/api/v1/integration/autofill/confirm",
                            headers=bearer(token),
                            json={"profile_id": profile["id"],
                                  "nonce": staged["nonce"],
                                  "binding": staged["binding"]})
    assert confirmed.status_code == 409
    assert confirmed.json()["code"] in (
        "autofill.proposal_changed", "autofill.binding_mismatch")


# ------------------------------------------------------------- parity

@pytest.mark.parametrize("target_kind", ["browser_dom", "windows_uia",
                                         "quick_insert", "pdf_acroform"])
def test_every_surface_gets_the_same_decision(client, target_kind):
    """Browser, companion, Quick Insert and PDF filling decide identically.

    Not "similar rules": the same call. If this ever diverges, one surface
    has grown its own eligibility engine, which is the thing REC-03 forbade
    and the addendum found evidence of.
    """
    profile = make_profile(client, f"Parity {target_kind}")
    set_field(client, profile["id"], "full_name", "ARIF CHOWDHURY")
    with SessionLocal() as db:
        db.add(ProfileField(
            profile_id=profile["id"], link_id=None, scope="person",
            field_key="document_number",
            value_encrypted=_encrypted("SYN000148"),
            status="verified", human_verified=True, autofill_eligible=True))
        db.commit()
    verify_all(client, profile["id"])

    token = mint(client)
    body = preview(client, token, profile["id"], [
        {"target": "name", "source_key": "full_name"},
        {"target": "passport_no", "source_key": "document_number"},
    ], target_kind=target_kind).json()

    assert body["proposed"] == {"name": "ARIF CHOWDHURY"}, \
        f"{target_kind} proposed something the others do not"
    assert [b["reason"] for b in body["blocked"]] == ["not_eligible"]
    assert body["registry_version"]


def test_the_registry_is_the_only_source_of_field_levels(client):
    """The classification is data, not code scattered across the surfaces."""
    from scaner.core import field_registry
    assert field_registry.is_document_field("document_number")
    assert field_registry.is_document_field("issue_date")
    assert field_registry.is_document_field("expiry_date")
    assert not field_registry.is_document_field("full_name")
    assert not field_registry.is_document_field("nationality")
    # Nationality is printed on a passport but belongs to the person: it must
    # not stop being reusable when the passport expires.
    assert field_registry.level("nationality") == "person"
