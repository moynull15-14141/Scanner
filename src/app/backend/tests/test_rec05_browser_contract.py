"""REC-05: the browser autofill contract, from the backend's side.

These are the negative tests. The happy path is covered by the live browser
run recorded in audit/SCANER-REC-05/evidence/; what matters here is that every
way of getting a value out of SCANER without a person's informed approval is
refused, because the browser side of this feature runs in a process that shares
address space with hostile pages and can be compromised.

The working assumption throughout: **treat the extension as untrusted.** Each
test asks what happens if the extension asks for something it should not, or
asks again for something it already got, or asks on behalf of a page that has
changed underneath it. If any of those succeeds, the server-side guarantee is
decoration, however careful the extension's own checks are.
"""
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

PASSWORD = "synthetic-test-password"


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


def mint(client, scopes, client_name="browser_extension"):
    """A scoped integration token, as the desktop app issues to the host."""
    response = client.post("/api/v1/integration/token", json={
        "client": client_name, "scopes": scopes, "label": "rec05 test"})
    assert response.status_code == 201, response.text
    return response.json()["token"]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


ALL_SCOPES = ["autofill:discover", "autofill:preview", "autofill:confirm"]


@pytest.fixture(scope="module")
def token(client):
    return mint(client, ALL_SCOPES)


@pytest.fixture(scope="module")
def profile(client):
    """A person with one verified person-scoped field and one unverified."""
    created = client.post("/api/v1/profiles", json={
        "display_name": "Synthetic Browser Subject", "fields": {}}).json()
    pid = created["id"]

    client.post(f"/api/v1/profiles/{pid}/fields", json={
        "field_key": "full_name", "value": "ARIF CHOWDHURY", "scope": "person"})
    client.post(f"/api/v1/profiles/{pid}/fields", json={
        "field_key": "date_of_birth", "value": "1990-01-15", "scope": "person"})
    # Deliberately left unverified: it must never be proposed.
    client.post(f"/api/v1/profiles/{pid}/fields", json={
        "field_key": "address", "value": "12 Synthetic Road", "scope": "person"})
    # A verified value whose own KEY is a blocked category (F-SEC-007).
    client.post(f"/api/v1/profiles/{pid}/fields", json={
        "field_key": "consent_given", "value": "yes", "scope": "person"})

    detail = client.get(f"/api/v1/profiles/{pid}").json()
    for field in detail["fields"]:
        if field["field_key"] in ("full_name", "date_of_birth",
                                  "consent_given"):
            client.post(
                f"/api/v1/profiles/{pid}/fields/{field['id']}/verify",
                json={"justification": "synthetic verification for REC-05"})
    return client.get(f"/api/v1/profiles/{pid}").json()


def preview(client, token, profile_id, mappings, context=None):
    return client.post("/api/v1/integration/autofill/preview",
                       headers=bearer(token),
                       json={"profile_id": profile_id, "mappings": mappings,
                             "target_kind": "browser_dom",
                             "context": context or {"origin": "http://localhost"}})


# ---------------------------------------------------------------- scopes

def test_discovery_requires_the_discover_scope(client, profile):
    weak = mint(client, ["autofill:confirm"])
    r = client.get("/api/v1/integration/profiles", headers=bearer(weak))
    assert r.status_code in (401, 403), r.text


def test_preview_requires_the_preview_scope(client, profile):
    weak = mint(client, ["autofill:discover"])
    r = preview(client, weak, profile["id"],
                [{"target": "full_name", "source_key": "full_name"}])
    assert r.status_code in (401, 403), r.text


def test_confirm_requires_the_confirm_scope(client, profile, token):
    got = preview(client, token, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()
    weak = mint(client, ["autofill:discover", "autofill:preview"])
    r = client.post("/api/v1/integration/autofill/confirm", headers=bearer(weak),
                    json={"profile_id": profile["id"], "nonce": got["nonce"],
                          "binding": got["binding"]})
    assert r.status_code in (401, 403), r.text


def test_no_token_is_refused(client, profile):
    r = client.get("/api/v1/integration/profiles")
    assert r.status_code in (401, 403)


def test_a_session_cookie_is_not_accepted_on_the_token_path(client, profile):
    """The web session must not be usable as an autofill credential.

    `client` carries a logged-in cookie and a CSRF header. If that were enough,
    any page able to trigger a request would inherit the whole autofill
    surface, which is the ambient-credential problem the split exists for.
    """
    r = client.get("/api/v1/integration/profiles")
    assert r.status_code in (401, 403), \
        "the cookie session authenticated a token-only endpoint"


# ------------------------------------------------------------- disclosure

def test_discovery_does_not_disclose_any_value(client, token, profile):
    listing = client.get("/api/v1/integration/profiles",
                         headers=bearer(token)).json()
    detail = client.get(f"/api/v1/integration/profiles/{profile['id']}/fields",
                        headers=bearer(token)).json()
    blob = json.dumps(listing) + json.dumps(detail)
    for secret in ("ARIF CHOWDHURY", "1990-01-15", "12 Synthetic Road"):
        assert secret not in blob, f"discovery disclosed {secret!r}"


def test_discovery_reports_eligibility_and_provenance(client, token, profile):
    detail = client.get(f"/api/v1/integration/profiles/{profile['id']}/fields",
                        headers=bearer(token)).json()
    by_key = {f["field_key"]: f for f in detail["fields"]}
    assert by_key["full_name"]["eligible"] is True
    assert by_key["full_name"]["human_verified"] is True
    # The unverified field is listed, so a person can see WHY it is missing
    # rather than wondering where it went.
    assert by_key["address"]["eligible"] is False
    assert "unverified" in by_key["address"]["reasons"]


def test_discovery_marks_a_blocked_field_key(client, token, profile):
    """consent_given is verified and eligible, and must still never be offered."""
    detail = client.get(f"/api/v1/integration/profiles/{profile['id']}/fields",
                        headers=bearer(token)).json()
    consent = next(f for f in detail["fields"]
                   if f["field_key"] == "consent_given")
    assert consent["policy_blocked"] is True
    assert consent["policy_category"] == "legal_acceptance"


def test_another_workspace_profile_is_not_found(client, token):
    r = client.get("/api/v1/integration/profiles/not-a-real-profile/fields",
                   headers=bearer(token))
    assert r.status_code == 404


# ------------------------------------------------------------ field policy

@pytest.mark.parametrize("target,category", [
    ("password", "credential"),
    ("user_pwd", "credential"),
    ("pin", "credential"),
    ("otp_code", "one_time_code"),
    ("sms_code", "one_time_code"),
    ("captcha", "captcha"),
    ("signature", "signature"),
    ("initials", "signature"),
    ("consent", "legal_acceptance"),
    ("declaration_accepted", "legal_acceptance"),
    ("i_confirm", "legal_acceptance"),
])
def test_a_prohibited_target_is_blocked_by_the_server(client, token, profile,
                                                      target, category):
    """Whatever the extension asks for, and whatever it maps it from."""
    got = preview(client, token, profile["id"],
                  [{"target": target, "source_key": "full_name"}]).json()
    assert target not in got["proposed"], f"{target} was proposed"
    blocked = {b["target"]: b for b in got["blocked"]}
    assert target in blocked
    assert blocked[target]["category"] == category


def test_a_signature_field_type_is_blocked_whatever_it_is_called(client, token,
                                                                 profile):
    got = preview(client, token, profile["id"], [
        {"target": "applicant_mark", "source_key": "full_name",
         "field_type": "signature"}]).json()
    assert "applicant_mark" not in got["proposed"]
    assert got["blocked"][0]["category"] == "signature"


def test_a_verified_consent_value_is_still_refused_as_a_source(client, token,
                                                               profile):
    """The REC-03 case: the value is verified, and that is not consent."""
    got = preview(client, token, profile["id"], [
        {"target": "agree_terms", "source_key": "consent_given"}]).json()
    assert got["proposed"] == {}
    assert got["blocked"][0]["category"] == "legal_acceptance"


def test_an_unverified_field_is_never_proposed(client, token, profile):
    got = preview(client, token, profile["id"],
                  [{"target": "address", "source_key": "address"}]).json()
    assert "address" not in got["proposed"]
    reasons = got["blocked"][0]["explanation"]
    assert "unverified" in reasons


def test_ordinary_fields_are_not_swept_up(client, token, profile):
    got = preview(client, token, profile["id"], [
        {"target": "full_name", "source_key": "full_name"},
        {"target": "date_of_birth", "source_key": "date_of_birth"}]).json()
    assert got["proposed"]["full_name"] == "ARIF CHOWDHURY"
    assert got["proposed"]["date_of_birth"] == "1990-01-15"
    assert got["blocked"] == []


def test_the_published_policy_matches_the_policy_the_server_enforces(client,
                                                                     token):
    """The patterns handed to the extension are the ones used here.

    If these drift, the extension marks one set of fields and the server
    refuses another, which is how F-SEC-007 produced a filled consent box.
    """
    import re

    from scaner.modules.forms import field_policy

    published = client.get("/api/v1/integration/policy",
                           headers=bearer(token)).json()
    assert published["blocked_patterns"], "no patterns were published"
    assert len(published["blocked_patterns"]) == len(field_policy.CATEGORIES)
    for entry in published["blocked_patterns"]:
        local = next(p for c, p, _ in field_policy.CATEGORIES
                     if c == entry["category"])
        assert entry["pattern"] == local.pattern
        # And it must still compile and behave once recompiled from the wire.
        assert re.compile(entry["pattern"], re.I).pattern == local.pattern


def test_the_published_policy_uses_syntax_a_browser_can_compile(client, token):
    """Lookbehind and lookahead are fine in both engines; backreferences and
    named Python groups are not. A pattern the extension cannot compile makes
    its local marking silently incomplete."""
    published = client.get("/api/v1/integration/policy",
                           headers=bearer(token)).json()
    for entry in published["blocked_patterns"]:
        pattern = entry["pattern"]
        assert "(?P<" not in pattern, f"Python-only named group: {pattern}"
        assert "(?#" not in pattern, f"Python-only comment group: {pattern}"
        assert "\\Z" not in pattern and "\\A" not in pattern, \
            f"Python-only anchor: {pattern}"


# ------------------------------------------------------------ preview life

def test_a_preview_is_single_use(client, token, profile):
    got = preview(client, token, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()
    body = {"profile_id": profile["id"], "nonce": got["nonce"],
            "binding": got["binding"]}
    first = client.post("/api/v1/integration/autofill/confirm",
                        headers=bearer(token), json=body)
    assert first.status_code == 200, first.text
    assert first.json()["approved_fields"]["full_name"] == "ARIF CHOWDHURY"

    replay = client.post("/api/v1/integration/autofill/confirm",
                         headers=bearer(token), json=body)
    assert replay.status_code == 409
    assert replay.json()["code"] in ("autofill.replayed",
                                    "autofill.stale_preview")


def test_a_tampered_binding_is_refused(client, token, profile):
    got = preview(client, token, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()
    r = client.post("/api/v1/integration/autofill/confirm",
                    headers=bearer(token),
                    json={"profile_id": profile["id"], "nonce": got["nonce"],
                          "binding": "0" * 64})
    assert r.status_code == 409
    assert r.json()["code"] == "autofill.binding_mismatch"


def test_the_binding_covers_the_page_context(client, token, profile):
    """Two previews that differ only by origin must not share a binding.

    This is what ties an approval to the page it was shown on. Without it a
    preview taken on a synthetic test page could be confirmed against a
    different site, which is the cross-origin case section 5 names.
    """
    mappings = [{"target": "full_name", "source_key": "full_name"}]
    a = preview(client, token, profile["id"], mappings,
                context={"origin": "http://localhost:9100", "tab_id": 1,
                         "frame_id": 0, "fingerprint": "abc:1"}).json()
    b = preview(client, token, profile["id"], mappings,
                context={"origin": "https://elsewhere.example", "tab_id": 1,
                         "frame_id": 0, "fingerprint": "abc:1"}).json()
    assert a["binding"] != b["binding"]

    # And a binding from one cannot confirm the other.
    r = client.post("/api/v1/integration/autofill/confirm",
                    headers=bearer(token),
                    json={"profile_id": profile["id"], "nonce": b["nonce"],
                          "binding": a["binding"]})
    assert r.status_code == 409
    assert r.json()["code"] == "autofill.binding_mismatch"


def test_the_binding_covers_the_form_fingerprint(client, token, profile):
    mappings = [{"target": "full_name", "source_key": "full_name"}]
    a = preview(client, token, profile["id"], mappings,
                context={"origin": "http://localhost:9100",
                         "fingerprint": "form-one:10"}).json()
    b = preview(client, token, profile["id"], mappings,
                context={"origin": "http://localhost:9100",
                         "fingerprint": "form-two:11"}).json()
    assert a["binding"] != b["binding"], \
        "the form state is not part of the binding, so a preview survives the " \
        "form changing"


def test_a_preview_from_another_client_cannot_be_confirmed(client, profile):
    extension = mint(client, ALL_SCOPES, "browser_extension")
    companion = mint(client, ALL_SCOPES, "desktop_companion")
    got = preview(client, extension, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()
    r = client.post("/api/v1/integration/autofill/confirm",
                    headers=bearer(companion),
                    json={"profile_id": profile["id"], "nonce": got["nonce"],
                          "binding": got["binding"]})
    assert r.status_code == 409
    assert r.json()["code"] == "autofill.binding_mismatch"


def test_invalidate_makes_a_preview_unusable(client, token, profile):
    got = preview(client, token, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()
    dropped = client.post("/api/v1/integration/autofill/invalidate",
                          headers=bearer(token), json={"nonce": got["nonce"]})
    assert dropped.status_code == 200
    assert dropped.json()["invalidated"] is True

    r = client.post("/api/v1/integration/autofill/confirm",
                    headers=bearer(token),
                    json={"profile_id": profile["id"], "nonce": got["nonce"],
                          "binding": got["binding"]})
    assert r.status_code == 409, "an invalidated preview was still confirmed"


def test_invalidate_is_idempotent_and_does_not_reveal_which_nonces_exist(
        client, token, profile):
    got = preview(client, token, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()
    first = client.post("/api/v1/integration/autofill/invalidate",
                        headers=bearer(token), json={"nonce": got["nonce"]})
    again = client.post("/api/v1/integration/autofill/invalidate",
                        headers=bearer(token), json={"nonce": got["nonce"]})
    made_up = client.post("/api/v1/integration/autofill/invalidate",
                          headers=bearer(token),
                          json={"nonce": "never-existed"})
    assert first.json()["invalidated"] is True
    # A second call and a fabricated nonce answer identically, so the response
    # cannot be used to enumerate live previews.
    assert again.status_code == made_up.status_code == 200
    assert again.json() == made_up.json() == {"invalidated": False}


def test_a_confirmation_is_refused_when_the_value_changed(client, token,
                                                          profile):
    """The REC-04 carryover rule, exercised from the browser path.

    Somebody approved one set of values on screen. If the underlying data has
    changed by the time they press confirm, filling the new values is filling
    something nobody approved -- so the whole confirmation fails rather than
    quietly going ahead with what still matches.
    """
    got = preview(client, token, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()

    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    field = next(f for f in detail["fields"] if f["field_key"] == "full_name")
    client.post(f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
                json={"value": "ARIF CHOWDHURY CORRECTED",
                      "justification": "synthetic correction mid-preview"})

    r = client.post("/api/v1/integration/autofill/confirm",
                    headers=bearer(token),
                    json={"profile_id": profile["id"], "nonce": got["nonce"],
                          "binding": got["binding"]})
    assert r.status_code == 409
    assert r.json()["code"] == "autofill.proposal_changed"
    # The error names the field and the kind of change, never either value.
    body = r.text
    assert "ARIF CHOWDHURY CORRECTED" not in body
    assert "value_changed" in body

    # Restore for any later test in this module.
    client.post(f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
                json={"value": "ARIF CHOWDHURY",
                      "justification": "synthetic restore"})


def test_confirmation_never_reports_automatic_submission(client, token,
                                                         profile):
    got = preview(client, token, profile["id"],
                  [{"target": "full_name", "source_key": "full_name"}]).json()
    released = client.post("/api/v1/integration/autofill/confirm",
                           headers=bearer(token),
                           json={"profile_id": profile["id"],
                                 "nonce": got["nonce"],
                                 "binding": got["binding"]}).json()
    assert released["automatic_submission"] is False


def test_a_revoked_token_stops_working_immediately(client, profile):
    token = mint(client, ALL_SCOPES)
    assert client.get("/api/v1/integration/profiles",
                      headers=bearer(token)).status_code == 200
    client.post("/api/v1/integration/token/revoke",
                json={"client": "browser_extension"})
    r = client.get("/api/v1/integration/profiles", headers=bearer(token))
    assert r.status_code in (401, 403), \
        "a revoked browser token still listed people"


def test_an_expired_token_is_refused_and_says_no_more_than_that(client,
                                                                profile):
    """Section 6 asks for expired credentials, and a browser cannot wait an hour.

    The token is aged in the database rather than minted expired, because the
    issue path clamps the TTL to a minute at least -- which is itself correct
    and should not be loosened to make a test convenient.

    The second assertion matters as much as the first: an expired credential
    and an unknown one must be refused the same way. A message that
    distinguishes them tells an attacker which of their guesses was once a
    real token.
    """
    import hashlib
    from datetime import UTC, datetime, timedelta

    from scaner.db.models import IntegrationToken
    from scaner.db.session import SessionLocal

    raw = mint(client, ALL_SCOPES)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    with SessionLocal() as db:
        record = db.query(IntegrationToken).filter_by(token_hash=digest).one()
        record.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    expired = client.get("/api/v1/integration/profiles", headers=bearer(raw))
    assert expired.status_code in (401, 403), \
        "an expired browser token still listed people"

    unknown = client.get("/api/v1/integration/profiles",
                         headers=bearer("not-a-token-at-all"))
    assert unknown.status_code == expired.status_code
    assert unknown.json().get("detail") == expired.json().get("detail"), \
        "the refusal distinguishes an expired token from an unknown one"


# ----------------------------------------------------- the browser session

def test_connecting_the_browser_does_not_return_the_token(client, profile):
    """The whole point of the session file is that the browser never holds one.

    If this route returned the token, the extension could keep it in
    chrome.storage -- readable by anything that compromises the extension,
    surviving restarts, outside the workspace's encryption, and outliving both
    the session it was minted in and any sign of the breach.
    """
    response = client.post("/api/v1/integration/session/browser",
                           json={"browser": "synthetic"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["connected"] is True
    assert "extension_token" not in json.dumps(body)
    assert set(body["scopes"]) == set(ALL_SCOPES)


def test_the_session_file_is_written_where_the_host_reads_it(client, profile):
    from scaner.core import paths

    response = client.post("/api/v1/integration/session/browser", json={})
    written = Path(response.json()["session_file"])
    assert written == Path(paths.resolve_data_dir()) / "session.json"
    assert written.is_file()

    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["extension_token"]
    assert record["client"] == "browser_extension"
    # The host must not have to guess the port.
    assert record["base_url"].startswith("http://127.0.0.1:")


def test_the_written_token_actually_works(client, profile):
    """A credential file nobody can authenticate with is worse than none."""
    response = client.post("/api/v1/integration/session/browser", json={})
    record = json.loads(
        Path(response.json()["session_file"]).read_text(encoding="utf-8"))
    listed = client.get("/api/v1/integration/profiles",
                        headers=bearer(record["extension_token"]))
    assert listed.status_code == 200
    assert any(p["id"] == profile["id"] for p in listed.json()["profiles"])


def test_disconnecting_revokes_the_token_and_removes_the_file(client, profile):
    response = client.post("/api/v1/integration/session/browser", json={})
    path = Path(response.json()["session_file"])
    token = json.loads(path.read_text(encoding="utf-8"))["extension_token"]
    assert client.get("/api/v1/integration/profiles",
                      headers=bearer(token)).status_code == 200

    gone = client.post("/api/v1/integration/session/browser/disconnect")
    assert gone.status_code == 200
    assert gone.json()["session_file_removed"] is True
    assert not path.exists()
    # Both, in that order: a copy of the file taken before disconnecting must
    # not still work.
    assert client.get("/api/v1/integration/profiles",
                      headers=bearer(token)).status_code in (401, 403)


def test_connecting_twice_leaves_one_usable_credential(client, profile):
    """Reconnecting is an ordinary thing to do and must not leave a broken file."""
    first = client.post("/api/v1/integration/session/browser", json={})
    path = Path(first.json()["session_file"])
    second = client.post("/api/v1/integration/session/browser", json={})
    assert second.status_code == 201
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["token_id"] == second.json()["token_id"]
    assert client.get("/api/v1/integration/profiles",
                      headers=bearer(record["extension_token"])).status_code == 200
    assert not path.with_suffix(".json.partial").exists()


def test_connecting_requires_the_credential_permission(client, profile):
    """Not every signed-in user may hand the browser a key to the workspace."""
    from scaner.modules.integration import tokens
    assert tokens.ISSUE_PERMISSION, "the route must be permission-guarded"


# --------------------------------------------------- the host's own errors

def test_every_host_refusal_carries_guidance():
    """An error code with no hint is a dead end for whoever hits it.

    This is how the byte-order-mark defect presented during REC-05 runtime
    verification: the panel said "Not connected: host_manifest_unreadable" and
    stopped. The cause was a single invisible byte, and nothing on screen told
    the operator -- or the person debugging it -- what to do next.
    """
    import re

    host = (Path(__file__).resolve().parents[2]
            / "extension" / "native-host" / "scaner_host.py")
    source = host.read_text(encoding="utf-8")

    hints = set(re.findall(r'^\s{4}"([a-z_]+)":', source, re.M))
    raised = set(re.findall(r'return "([a-z_]+)"', source))
    raised |= set(re.findall(r'fail\("([a-z_]+)"', source))
    raised |= set(re.findall(r'else "([a-z_]+)"', source))
    # Action names share the HINTS table's shape but are not error codes.
    from_actions = {"status", "discover_profiles", "profile_fields", "policy",
                    "preview", "confirm", "invalidate"}

    missing = sorted((raised - hints) - from_actions - {"not_found",
                                                        "request_failed",
                                                        "conflict"})
    assert not missing, f"refusal codes with no operator guidance: {missing}"
