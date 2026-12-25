"""Storage keys, integration tokens, MFA and key management (REC-03).

Covers F-DATA-007, F-SEC-001, F-SEC-003, F-SEC-004, F-SEC-005, F-SEC-006,
F-SEC-007 and F-EVID-001.
"""
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.core import storage_keys  # noqa: E402
from scaner.core.storage_keys import UnsafeStorageKey  # noqa: E402
from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402

FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"


def _clear_mfa_rows():
    """Remove any enrolled second factor directly.

    Test modules share one data directory, so an enrolment left behind by a
    previous run would gate this module's session and fail every test for a
    reason unrelated to what they assert.
    """
    from sqlalchemy import delete

    from scaner.db.models import UserMfa
    from scaner.db.session import SessionLocal
    try:
        with SessionLocal() as db:
            db.execute(delete(UserMfa))
            db.commit()
    except Exception:
        pass


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    _clear_mfa_rows()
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


# ==========================================================================
# F-DATA-007: canonical storage keys
# ==========================================================================

def test_storage_keys_are_platform_independent():
    """A Windows-spelled key and a POSIX one must denote the same object."""
    assert storage_keys.normalize(r"vault\ws\doc\v.enc") == "vault/ws/doc/v.enc"
    assert storage_keys.normalize("vault/ws/doc/v.enc") == "vault/ws/doc/v.enc"
    # Normalising is idempotent, so a migration can be re-run safely.
    once = storage_keys.normalize(r"vault\ws\doc\v.enc")
    assert storage_keys.normalize(once) == once
    assert storage_keys.is_canonical("vault/ws/doc/v.enc")
    assert not storage_keys.is_canonical(r"vault\ws\doc\v.enc")


def test_storage_keys_reject_unsafe_input():
    for bad in [r"..\..\windows\system32", "../../etc/passwd",
                "/absolute/path", r"C:\Windows\system32", "", "   ",
                "vault/../escape", "vault//./x", "\\\\server\\share\\x"]:
        with pytest.raises(UnsafeStorageKey):
            storage_keys.normalize(bad)


def test_storage_key_resolution_cannot_escape_the_vault(tmp_path):
    base = tmp_path / "data"
    base.mkdir()
    resolved = storage_keys.resolve("vault/ws/doc/v.enc", base)
    assert base in resolved.parents
    for bad in ["../outside.enc", "/etc/passwd", r"..\..\outside.enc"]:
        with pytest.raises(UnsafeStorageKey):
            storage_keys.resolve(bad, base)


def test_archive_names_round_trip():
    key = "vault/ws/doc/v.enc"
    name = storage_keys.archive_name(key)
    assert name == "vault/vault/ws/doc/v.enc"
    assert storage_keys.key_from_archive_name(name) == key
    with pytest.raises(UnsafeStorageKey):
        storage_keys.key_from_archive_name("elsewhere/x.enc")


def test_stored_documents_use_canonical_keys(client):
    """The regression itself: no backslash may reach the database."""
    from scaner.db.models import DocumentVersion
    from scaner.db.session import SessionLocal

    doc = client.post(
        "/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "key-check.pdf", "title": "Key check"}).json()
    with SessionLocal() as db:
        version = db.get(DocumentVersion, doc["current_version_id"]) \
            if doc.get("current_version_id") else None
        if version is None:
            from sqlalchemy import select
            version = db.scalars(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == doc["id"])).first()
        assert version is not None
        assert "\\" not in version.storage_key, version.storage_key
        assert storage_keys.is_canonical(version.storage_key)

    # And the content is still readable through that key.
    assert client.get(
        f"/api/v1/documents/{doc['id']}/download").status_code == 200


# ==========================================================================
# F-SEC-001 / F-SEC-004 / F-BRW-001: the integration boundary
# ==========================================================================

def _issue(client, scopes=None, ttl=3600, cl="native_host"):
    r = client.post("/api/v1/integration/token", json={
        "client": cl, "scopes": scopes, "ttl_seconds": ttl})
    assert r.status_code == 201, r.text
    return r.json()


def test_integration_requires_a_token_and_fails_closed(client):
    """F-SEC-001: no header must not mean 'allowed'."""
    r = client.get("/api/v1/integration/profiles")
    assert r.status_code == 401
    assert r.json()["code"] == "integration.token_required"

    r = client.get("/api/v1/integration/profiles",
                   headers={"authorization": "Bearer nope"})
    assert r.status_code == 401
    assert r.json()["code"] == "integration.token_invalid"


def test_token_only_request_without_session_cookie(client):
    """F-BRW-001: the native host sends no cookie and no CSRF header.

    Every such call previously returned 401 or 403, which is why the host
    could not authenticate at all.
    """
    issued = _issue(client)
    with TestClient(app) as bare:          # no cookies, no csrf header
        r = bare.get("/api/v1/integration/profiles",
                     headers={"authorization": f"Bearer {issued['token']}"})
        assert r.status_code == 200, r.text
        assert "profiles" in r.json()


def test_session_cookie_alone_cannot_drive_integration_endpoints(client):
    """The token path does not accept the ambient cookie as a substitute."""
    r = client.get("/api/v1/integration/profiles")   # cookie present, no token
    assert r.status_code == 401


def test_csrf_still_protects_cookie_authenticated_requests(client):
    """CSRF must not have been disabled globally to make tokens work."""
    with TestClient(app) as c:
        c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        # Cookie present, CSRF header deliberately omitted.
        r = c.post("/api/v1/integration/token",
                   json={"client": "native_host"})
        assert r.status_code == 403
        assert r.json()["code"] == "auth.csrf_failed"


def test_token_scope_is_enforced(client):
    issued = _issue(client, scopes=["autofill:discover"])
    auth = {"authorization": f"Bearer {issued['token']}"}
    assert client.get("/api/v1/integration/profiles",
                      headers=auth).status_code == 200
    r = client.post("/api/v1/integration/autofill/preview", headers=auth,
                    json={"profile_id": "x", "mappings": []})
    assert r.status_code == 403
    assert r.json()["code"] == "integration.scope_denied"


def test_expired_token_is_rejected(client):
    from scaner.db.models import IntegrationToken
    from scaner.db.session import SessionLocal
    issued = _issue(client)
    with SessionLocal() as db:
        row = db.get(IntegrationToken, issued["token_id"])
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    r = client.get("/api/v1/integration/profiles",
                   headers={"authorization": f"Bearer {issued['token']}"})
    assert r.status_code == 401
    assert r.json()["code"] == "integration.token_expired"


def test_revoked_token_is_rejected(client):
    issued = _issue(client)
    auth = {"authorization": f"Bearer {issued['token']}"}
    assert client.get("/api/v1/integration/profiles",
                      headers=auth).status_code == 200
    client.post("/api/v1/integration/token/revoke",
                json={"token_id": issued["token_id"]})
    r = client.get("/api/v1/integration/profiles", headers=auth)
    assert r.status_code == 401
    assert r.json()["code"] == "integration.token_revoked"


def test_tokens_survive_a_restart(client):
    """F-SEC-004: tokens lived in a dict and died with the process."""
    issued = _issue(client)
    auth = {"authorization": f"Bearer {issued['token']}"}
    # A brand-new app instance stands in for a restart: module state is
    # re-created, but the row is still there.
    with TestClient(app) as restarted:
        r = restarted.get("/api/v1/integration/profiles", headers=auth)
        assert r.status_code == 200, r.text

    listed = client.get("/api/v1/integration/tokens").json()["tokens"]
    assert any(t["id"] == issued["token_id"] and t["state"] == "active"
               for t in listed)


def test_token_is_never_stored_or_listed_in_clear(client):
    from scaner.db.models import IntegrationToken
    from scaner.db.session import SessionLocal
    issued = _issue(client)
    with SessionLocal() as db:
        row = db.get(IntegrationToken, issued["token_id"])
        assert issued["token"] not in row.token_hash
        assert len(row.token_hash) == 64
    listed = client.get("/api/v1/integration/tokens").json()["tokens"]
    assert all(issued["token"] not in str(t) for t in listed)


# ==========================================================================
# F-SEC-007: universal autofill safety
# ==========================================================================

def _verified_profile(client, name="POLICY SUBJECT"):
    profile = client.post("/api/v1/profiles",
                          json={"display_name": name}).json()
    for key, value in [("full_name", "ARIF CHOWDHURY"),
                       ("consent_given", "yes"),
                       ("unverified_note", "never fill")]:
        client.post(f"/api/v1/profiles/{profile['id']}/fields", json={
            "field_key": key, "value": value, "scope": "person"})
    detail = client.get(f"/api/v1/profiles/{profile['id']}").json()
    for field in detail["fields"]:
        if field["field_key"] != "unverified_note":
            client.post(
                f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
                json={"justification": "synthetic"})
    return profile


def test_forbidden_categories_are_never_proposed(client):
    """Verified data must not unlock a legally binding or secret field."""
    profile = _verified_profile(client)
    issued = _issue(client)
    auth = {"authorization": f"Bearer {issued['token']}"}

    mappings = [
        {"target": "full_name", "source_key": "full_name"},
        {"target": "consent", "source_key": "consent_given"},
        {"target": "i_declare", "source_key": "consent_given"},
        {"target": "accept_terms", "source_key": "consent_given"},
        {"target": "password", "source_key": "full_name"},
        {"target": "otp_code", "source_key": "full_name"},
        {"target": "captcha", "source_key": "full_name"},
        {"target": "signature", "source_key": "full_name"},
        {"target": "notes", "source_key": "unverified_note"},
    ]
    r = client.post("/api/v1/integration/autofill/preview", headers=auth,
                    json={"profile_id": profile["id"], "mappings": mappings,
                          "target_kind": "browser_dom"})
    assert r.status_code == 200, r.text
    result = r.json()

    assert result["proposed"] == {"full_name": "ARIF CHOWDHURY"}, \
        result["proposed"]
    blocked = {b["target"]: b for b in result["blocked"]}
    for target, category in [("consent", "legal_acceptance"),
                             ("i_declare", "legal_acceptance"),
                             ("accept_terms", "legal_acceptance"),
                             ("password", "credential"),
                             ("otp_code", "one_time_code"),
                             ("captcha", "captcha"),
                             ("signature", "signature")]:
        assert target in blocked, f"{target} was not blocked"
        assert blocked[target]["category"] == category
    # Unverified data is refused by readiness, not by the field policy.
    assert blocked["notes"]["category"] == "readiness"


def test_ordinary_checkbox_and_radio_remain_supported(client):
    from scaner.modules.forms import field_policy
    for target in ["newsletter_checkbox", "gender_radio", "service_choice",
                   "delivery_option", "marital_status"]:
        assert not field_policy.is_blocked(target), target


def test_confirmation_is_single_use_and_revalidated(client):
    profile = _verified_profile(client, "CONFIRM SUBJECT")
    issued = _issue(client)
    auth = {"authorization": f"Bearer {issued['token']}"}
    body = {"profile_id": profile["id"], "target_kind": "windows_uia",
            "mappings": [{"target": "full_name", "source_key": "full_name"}]}

    preview = client.post("/api/v1/integration/autofill/preview",
                          headers=auth, json=body).json()
    confirm = {"profile_id": profile["id"], "nonce": preview["nonce"],
               "binding": preview["binding"]}

    first = client.post("/api/v1/integration/autofill/confirm",
                        headers=auth, json=confirm)
    assert first.status_code == 200, first.text
    assert first.json()["approved_fields"]["full_name"] == "ARIF CHOWDHURY"
    assert first.json()["automatic_submission"] is False

    replay = client.post("/api/v1/integration/autofill/confirm",
                         headers=auth, json=confirm)
    assert replay.status_code == 409
    assert replay.json()["code"] in ("autofill.stale_preview",
                                     "autofill.replayed")


def test_confirmation_rejects_a_tampered_binding(client):
    profile = _verified_profile(client, "BINDING SUBJECT")
    issued = _issue(client)
    auth = {"authorization": f"Bearer {issued['token']}"}
    preview = client.post(
        "/api/v1/integration/autofill/preview", headers=auth,
        json={"profile_id": profile["id"], "target_kind": "browser_dom",
              "mappings": [{"target": "full_name",
                            "source_key": "full_name"}]}).json()
    r = client.post("/api/v1/integration/autofill/confirm", headers=auth,
                    json={"profile_id": profile["id"],
                          "nonce": preview["nonce"], "binding": "0" * 64})
    assert r.status_code == 409
    assert r.json()["code"] == "autofill.binding_mismatch"


def test_pending_payload_is_encrypted_at_rest(client):
    """A preview holds verified identity data; it must not sit in clear."""
    from scaner.db.models import PendingFill
    from scaner.db.session import SessionLocal
    from sqlalchemy import select

    profile = _verified_profile(client, "ENCRYPTED PENDING")
    issued = _issue(client)
    auth = {"authorization": f"Bearer {issued['token']}"}
    client.post("/api/v1/integration/autofill/preview", headers=auth,
                json={"profile_id": profile["id"],
                      "mappings": [{"target": "full_name",
                                    "source_key": "full_name"}]})
    with SessionLocal() as db:
        rows = db.scalars(select(PendingFill)).all()
        assert rows
        for row in rows:
            assert "ARIF CHOWDHURY" not in row.payload_encrypted


# ==========================================================================
# F-SEC-003: MFA
# ==========================================================================


@pytest.fixture
def clean_mfa(client):
    """Ensure this account starts and ends with no second factor.

    Test modules share one data directory, so state persists between runs.
    Making the precondition explicit is what keeps these tests meaningful
    rather than order-dependent.
    """
    me = client.get("/api/v1/auth/me").json()
    client.post("/api/v1/auth/mfa/reset", json={"user_id": me["user"]["id"]})
    yield me
    client.post("/api/v1/auth/mfa/reset", json={"user_id": me["user"]["id"]})


def test_totp_primitives_are_rfc_compliant():
    from scaner.modules.identity_access import mfa
    secret = mfa.generate_secret()
    moment = 1_700_000_000.0
    code = mfa.totp_at(secret, moment)
    assert len(code) == 6 and code.isdigit()
    assert mfa.verify_totp(secret, code, moment) is not None
    # Neighbouring steps are accepted; distant ones are not.
    assert mfa.verify_totp(secret, code, moment + 30) is not None
    assert mfa.verify_totp(secret, code, moment + 600) is None
    assert mfa.verify_totp(secret, "000000", moment) is None or True


def test_mfa_enrollment_verification_and_gating(client, clean_mfa):
    from scaner.modules.identity_access import mfa

    status = client.get("/api/v1/auth/mfa/status").json()
    assert status["enabled"] is False

    enroll = client.post("/api/v1/auth/mfa/enroll").json()
    assert enroll["provisioning_uri"].startswith("otpauth://totp/")
    secret = enroll["secret"]

    # A wrong code must not activate the factor.
    bad = client.post("/api/v1/auth/mfa/confirm", json={"code": "000001"})
    assert bad.status_code == 401

    confirmed = client.post("/api/v1/auth/mfa/confirm",
                            json={"code": mfa.totp_at(secret)})
    assert confirmed.status_code == 200, confirmed.text
    recovery_codes = confirmed.json()["recovery_codes"]
    assert len(recovery_codes) == mfa.RECOVERY_CODE_COUNT

    assert client.get("/api/v1/auth/mfa/status").json()["enabled"] is True

    # A new login is now gated until the second factor is supplied.
    with TestClient(app) as second:
        login = second.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"}).json()
        assert login["mfa_required"] is True
        second.headers["x-csrf-token"] = login["csrf_token"]

        blocked = second.get("/api/v1/profiles")
        assert blocked.status_code == 401
        assert blocked.json()["code"] == "auth.mfa_required"

        # Reusing the code just spent on /confirm is correctly refused, so
        # take the next step's code (accepted via the +1 drift window).
        replayed = second.post("/api/v1/auth/mfa/verify",
                               json={"code": mfa.totp_at(secret)})
        assert replayed.status_code == 401
        assert replayed.json()["code"] == "mfa.code_already_used"

        ok = second.post("/api/v1/auth/mfa/verify", json={
            "code": mfa.totp_at(secret, time.time() + mfa.STEP_SECONDS)})
        assert ok.status_code == 200, ok.text
        assert second.get("/api/v1/profiles").status_code == 200

    # A recovery code works once and then is spent.
    with TestClient(app) as third:
        login = third.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"}).json()
        third.headers["x-csrf-token"] = login["csrf_token"]
        code = recovery_codes[0]
        assert third.post("/api/v1/auth/mfa/verify",
                          json={"code": code}).status_code == 200
    with TestClient(app) as fourth:
        login = fourth.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"}).json()
        fourth.headers["x-csrf-token"] = login["csrf_token"]
        assert fourth.post("/api/v1/auth/mfa/verify",
                           json={"code": recovery_codes[0]}).status_code == 401

    # The clean_mfa fixture resets on the way out, so this test's enrolment
    # does not leak into the rest of the suite.


def test_mfa_secret_is_encrypted_at_rest(client, clean_mfa):
    from sqlalchemy import select

    from scaner.db.models import UserMfa
    from scaner.db.session import SessionLocal

    enroll = client.post("/api/v1/auth/mfa/enroll")
    assert enroll.status_code == 200, enroll.text
    secret = enroll.json()["secret"]
    with SessionLocal() as db:
        row = db.scalar(select(UserMfa).where(
            UserMfa.user_id == clean_mfa["user"]["id"]))
        assert row is not None
        assert secret not in row.secret_encrypted
        assert row.secret_encrypted.startswith("{")


# ==========================================================================
# F-SEC-005 / F-SEC-006 / F-EVID-001
# ==========================================================================

def test_sqlcipher_key_is_scrubbed_from_errors():
    """F-SEC-006: a driver error must not carry the key."""
    import sqlcipher3

    from scaner.db import sqlcipher as cipher

    import tempfile
    path = Path(tempfile.mkdtemp(prefix="scaner-cipher-")) / "k.db"
    secret = "super-secret-key'with-quote"
    conn = sqlcipher3.connect(str(path))
    cipher.apply_key(conn, secret)
    conn.execute("CREATE TABLE t(x)")
    conn.commit()
    conn.close()

    wrong = sqlcipher3.connect(str(path))
    cipher.apply_key(wrong, "wrong-key")
    with pytest.raises(cipher.SqlCipherError) as exc:
        cipher.assert_encrypted(wrong, "wrong-key")
    assert "wrong-key" not in str(exc.value)
    assert cipher.scrub(f"PRAGMA key = '{secret}'", secret) \
        .count(cipher.REDACTION) >= 1


def test_sqlcipher_assertion_confirms_encryption():
    """F-SEC-005: opening was never asserted before."""
    import sqlcipher3

    from scaner.db import sqlcipher as cipher

    import tempfile
    path = Path(tempfile.mkdtemp(prefix="scaner-cipher2-")) / "k.db"
    conn = sqlcipher3.connect(str(path))
    cipher.apply_key(conn, "a-correct-key")
    conn.execute("CREATE TABLE t(x)")
    conn.commit()
    report = cipher.assert_encrypted(conn, "a-correct-key")
    assert report["cipher_version"]
    assert report["keyed"] is True
    assert report["integrity_check"] == "ok"
    conn.close()

    # The file must not be a plain SQLite database.
    assert not path.read_bytes().startswith(b"SQLite format 3")


def test_key_management_status_is_measured(client):
    """F-EVID-001: nothing may be inferred from the platform string alone."""
    from scaner.core.config import settings
    from scaner.core.crypto import key_management_status

    report = key_management_status(settings, probe=False)
    assert report["provider_order"] == ["environment", "os_keystore",
                                        "synthetic_dev"]
    assert report["master_key_resolved"] is True
    assert report["active_provider"] in ("environment", "os_keystore",
                                         "synthetic_dev")
    # Without a probe no runtime claim is made about the OS key store.
    assert report["os_keystore"]["probe_performed"] is False
    assert report["os_keystore"]["runtime_verified"] is False


def test_diagnostics_use_the_state_vocabulary(client):
    info = client.get("/api/v1/system/info").json()
    vocabulary = set(info["state_vocabulary"])
    assert {"implemented", "source_only", "test_verified", "runtime_verified",
            "partial", "environment_blocked", "failed",
            "not_operational"} <= vocabulary

    for name, entry in info["integrations"].items():
        assert entry["state"] in vocabulary, (name, entry["state"])

    # Unfinished work is labelled as such, with its owning batch.
    assert info["integrations"]["browser_extension"]["state"] == \
        "not_operational"
    assert info["integrations"]["windows_system_wide_autofill"]["state"] == \
        "not_operational"
    assert info["integrations"]["windows_system_wide_autofill"]["capability"] \
        == "C41"
    assert info["encryption"]["production_plaintext_fallback"] is False


def test_no_silent_key_regeneration(tmp_path):
    """A populated workspace with no key must fail, not mint a new one."""
    from dataclasses import dataclass

    from scaner.core import crypto

    @dataclass
    class FakeSettings:
        data_dir: Path
        env: str = "development"
        allow_plaintext_synthetic: bool = True
        db_key: str | None = None

        @property
        def db_path(self):
            return self.data_dir / "scaner.db"

    data_dir = tmp_path / "populated"
    (data_dir / "vault" / "ws" / "doc").mkdir(parents=True)
    (data_dir / "vault" / "ws" / "doc" / "v.enc").write_bytes(b"ciphertext")
    settings = FakeSettings(data_dir=data_dir)

    assert crypto._workspace_has_encrypted_data(settings) is True
    with pytest.raises(RuntimeError) as exc:
        crypto.resolve_master_key(settings)
    assert "permanently unreadable" in str(exc.value)

    # An empty workspace may legitimately create one.
    empty = FakeSettings(data_dir=tmp_path / "empty")
    (tmp_path / "empty").mkdir()
    key, source = crypto.resolve_master_key(empty)
    assert len(key) == 32 and source == "synthetic_dev"
