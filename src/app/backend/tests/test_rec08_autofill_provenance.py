"""REC-08 / F-BRW-019: the panel must say where a proposed value came from.

The registered finding is that the browser panel does not display document
provenance. Reading the code first (Phase A's method) showed the field table
already named a document instance, so the finding looked half-answered -- but
two things were genuinely missing, and both sit at the moment that matters:

* **The preview did not show provenance at all.** Preview is the screen where
  an operator approves values. Approving a passport number without being told
  which passport it was read from is exactly the decision the provenance is
  for, and the confirmation table had three columns: field, value, existing
  value.

* **An ambiguity was described only by identifier.** When a person holds two
  eligible passports the server refuses to choose, which is right, and handed
  back ``explanation: ["<uuid>", "<uuid>"]``. No operator can act on that, and
  the panel had no chooser, so a person with two live passports could not be
  filled for at all.

So the service now describes instances in words -- title, type, role, and
whether the instance is current, superseded by a newer document of the same
type, or past its expiry -- and the refusals that turn on "which instance"
carry those descriptions with them.

The descriptions are deliberately outside the binding hash and out of the
stored pending payload: a title is presentation. ``test_retitling_a_document
_does_not_invalidate_a_preview`` pins that, because the alternative -- folding
labels into the binding -- would make an innocuous rename silently break a
preview that draws on exactly the same bytes.
"""
import os
from datetime import UTC, datetime
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Document, ProfileDocumentLink  # noqa: E402
from scaner.db.models import Base  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402

PASSWORD = "synthetic-test-password"
FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"
IMAGE = FIX / "ocr-synthetic/01_eng_clean.png"
SCOPES = ["autofill:discover", "autofill:preview", "autofill:confirm"]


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

def attach(client, profile_id, *, title, document_type="passport_like",
           current=True):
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


def field(client, profile_id, key, value, *, link_id="", scope="person"):
    r = client.post(f"/api/v1/profiles/{profile_id}/fields", json={
        "field_key": key, "value": value, "scope": scope, "link_id": link_id,
        "justification": "synthetic source check"})
    assert r.status_code == 201, r.text


def verify_all(client, profile_id):
    for f in client.get(f"/api/v1/profiles/{profile_id}").json()["fields"]:
        client.post(f"/api/v1/profiles/{profile_id}/fields/{f['id']}/verify",
                    json={"justification": "synthetic reviewer check"})


def one_passport(client, name, *, title="Passport 2024"):
    profile = client.post("/api/v1/profiles", json={
        "display_name": name, "fields": {}}).json()
    doc, link = attach(client, profile["id"], title=title)
    field(client, profile["id"], "document_number", "SYN000900",
          link_id=link, scope="document")
    field(client, profile["id"], "full_name", "ARIF CHOWDHURY")
    verify_all(client, profile["id"])
    return profile, doc, link


def two_passports(client, name, *, both_current):
    profile = client.post("/api/v1/profiles", json={
        "display_name": name, "fields": {}}).json()
    _, first = attach(client, profile["id"], title="Passport 2015")
    field(client, profile["id"], "document_number", "SYN000001",
          link_id=first, scope="document")
    _, second = attach(client, profile["id"], title="Passport 2025")
    field(client, profile["id"], "document_number", "SYN000002",
          link_id=second, scope="document")
    verify_all(client, profile["id"])
    if both_current:
        with SessionLocal() as db:
            for link_id in (first, second):
                db.get(ProfileDocumentLink, link_id).is_current = True
            db.commit()
    return profile, first, second


def token(client):
    r = client.post("/api/v1/integration/token", json={
        "client": "browser_extension", "scopes": SCOPES,
        "label": "rec08 provenance"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def preview(client, headers, profile_id, mappings):
    r = client.post("/api/v1/integration/autofill/preview", headers=headers,
                    json={"profile_id": profile_id, "mappings": mappings,
                          "target_kind": "browser_dom", "context": {}})
    assert r.status_code == 200, r.text
    return r.json()


# -------------------------------------------------- the preview names it

def test_the_preview_names_the_document_a_value_came_from(client):
    profile, _, link = one_passport(client, "Named source")
    body = preview(client, token(client), profile["id"],
                   [{"target": "passport_no",
                     "source_key": "document_number"}])
    assert body["proposed"] == {"passport_no": "SYN000900"}

    where = body["provenance_detail"]["passport_no"]
    assert where["link_id"] == link
    # The operator-authored title, not the identifier: the whole point.
    assert where["document_title"] == "Passport 2024"
    assert where["document_type"] == "passport_like"
    assert where["state"] == "current"


def test_a_person_level_value_says_it_is_person_level(client):
    """Person-level and document-level are different claims about evidence."""
    profile, _, _ = one_passport(client, "Person level source")
    body = preview(client, token(client), profile["id"],
                   [{"target": "name", "source_key": "full_name"}])
    where = body["provenance_detail"]["name"]
    assert where["link_id"] == ""
    assert where["state"] == "person"
    assert where["document_title"] == ""


# ------------------------------------------- an ambiguity one can act on

def test_an_ambiguous_fill_describes_the_instances_it_would_not_choose(client):
    profile, first, second = two_passports(client, "Describe the ambiguity",
                                           both_current=True)
    body = preview(client, token(client), profile["id"],
                   [{"target": "passport_no",
                     "source_key": "document_number"}])
    assert body["proposed"] == {}, "one of two passports was chosen silently"

    refusal = body["blocked"][0]
    assert refusal["reason"] == "multiple_document_instances"
    # The identifiers stay, for a client that wants to act on them...
    assert sorted(refusal["explanation"]) == sorted([first, second])
    # ...and the same instances are described, for the person who must choose.
    titles = sorted(c["document_title"] for c in refusal["choices"])
    assert titles == ["Passport 2015", "Passport 2025"]
    assert {c["link_id"] for c in refusal["choices"]} == {first, second}
    assert all(c["state"] == "current" for c in refusal["choices"])


def test_choosing_an_instance_resolves_it_and_names_the_choice(client):
    profile, _, second = two_passports(client, "Choose the instance",
                                       both_current=True)
    body = preview(client, token(client), profile["id"],
                   [{"target": "passport_no", "source_key": "document_number",
                     "link_id": second}])
    assert body["proposed"] == {"passport_no": "SYN000002"}
    assert body["provenance_detail"]["passport_no"]["document_title"] == \
        "Passport 2025"


def test_a_refused_instance_is_described_rather_than_named(client):
    """Choosing the superseded passport is refused, and says which one."""
    profile, first, _ = two_passports(client, "Refused instance",
                                      both_current=False)
    body = preview(client, token(client), profile["id"],
                   [{"target": "passport_no", "source_key": "document_number",
                     "link_id": first}])
    assert body["proposed"] == {}
    refusal = body["blocked"][0]
    assert refusal["reason"] == "document_instance_not_eligible"
    assert refusal["instance"]["document_title"] == "Passport 2015"
    assert refusal["instance"]["state"] == "superseded"


# --------------------------------------------------- current / superseded

def test_discovery_distinguishes_current_superseded_and_expired(client):
    profile, first, second = two_passports(client, "Instance states",
                                           both_current=False)
    described = {i["link_id"]: i for i in client.get(
        f"/api/v1/integration/profiles/{profile['id']}/fields",
        headers=token(client)).json()["document_instances"]}
    assert described[second]["state"] == "current"
    # Not merely "not current": superseded by a newer document of its type.
    assert described[first]["state"] == "superseded"

    # An expiry in the past outranks currency: a current-but-expired passport
    # is expired, and saying "current" about it would be the lie the
    # distinction exists to prevent.
    with SessionLocal() as db:
        link = db.get(ProfileDocumentLink, second)
        document = db.get(Document, link.document_id)
        document.expires_at = datetime(2001, 1, 1, tzinfo=UTC)
        db.commit()
    described = {i["link_id"]: i for i in client.get(
        f"/api/v1/integration/profiles/{profile['id']}/fields",
        headers=token(client)).json()["document_instances"]}
    assert described[second]["state"] == "expired"
    assert described[second]["expires_at"].startswith("2001-01-01")


# --------------------------------------- a label is presentation, not proof

def test_retitling_a_document_does_not_invalidate_a_preview(client):
    """The descriptors must not leak into the binding.

    A preview is invalidated when the values or the document instance behind
    them change -- not when somebody tidies up a title. If the label were
    hashed, renaming "Passport 2024" to "Passport (2024)" would refuse a
    confirmation for values that had not moved at all.
    """
    profile, doc, link = one_passport(client, "Retitled", title="Before")
    headers = token(client)
    body = preview(client, headers, profile["id"],
                   [{"target": "passport_no",
                     "source_key": "document_number"}])
    assert body["provenance_detail"]["passport_no"]["document_title"] == \
        "Before"

    with SessionLocal() as db:
        db.get(Document, doc["id"]).title = "After"
        db.commit()

    confirmed = client.post("/api/v1/integration/autofill/confirm",
                            headers=headers,
                            json={"profile_id": profile["id"],
                                  "nonce": body["nonce"],
                                  "binding": body["binding"]})
    assert confirmed.status_code == 200, confirmed.text
    released = confirmed.json()
    assert released["approved_fields"] == {"passport_no": "SYN000900"}
    # And the result reports the source as it now reads.
    assert released["provenance_detail"]["passport_no"]["link_id"] == link
    assert released["provenance_detail"]["passport_no"]["document_title"] == \
        "After"


def test_a_changed_instance_still_invalidates_a_preview(client):
    """The negative control for the test above.

    Describing instances must not have softened the check that matters: if the
    value now comes from a different document, the confirmation is refused.
    """
    profile, first, second = two_passports(client, "Instance changed",
                                           both_current=False)
    headers = token(client)
    body = preview(client, headers, profile["id"],
                   [{"target": "passport_no",
                     "source_key": "document_number"}])
    assert body["provenance_detail"]["passport_no"]["link_id"] == second

    # The older passport is made current again, so the same target now draws
    # on the other instance.
    with SessionLocal() as db:
        db.get(ProfileDocumentLink, second).is_current = False
        db.get(ProfileDocumentLink, first).is_current = True
        db.commit()

    refused = client.post("/api/v1/integration/autofill/confirm",
                          headers=headers,
                          json={"profile_id": profile["id"],
                                "nonce": body["nonce"],
                                "binding": body["binding"]})
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "autofill.proposal_changed"
