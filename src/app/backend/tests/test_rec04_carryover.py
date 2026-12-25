"""REC-04 mandatory entry gate: the REC-03 architect-review carryover.

Every test here exists because the REC-03 review named a specific weakness.
Each one fails against the REC-03 implementation and passes against this one,
so none of them is a restatement of behaviour that already worked.

Covered, in the order the brief lists them:

* backup manifest metadata exposure
* backup integrity proved by authenticated decryption, not recorded hashes
* an incomplete or corrupted backup cannot be confirmed for restore
* every class of restored credential grants no access
* fail-closed key resolution through the DEFAULT path, not a test-only flag
* no replacement key over encrypted database columns
* persistent handling of the database key as well as the vault key
* integration-token revocation on logout, lock, deactivation, password
  reset and permission change
* approved values cannot silently change between preview and confirmation
* MFA enforcement and bypass rejection
"""
import base64
import json
import os
import tempfile
import uuid
import zipfile
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.admin import backup as backup_service  # noqa: E402

FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"
PASSPHRASE = "synthetic-recovery-passphrase"
ADMIN_PASSWORD = "synthetic-test-password"


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": ADMIN_PASSWORD,
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": ADMIN_PASSWORD})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


@pytest.fixture(scope="module")
def outside():
    yield Path(tempfile.mkdtemp(prefix="scaner-rec04-"))


@pytest.fixture(scope="module")
def subject(client):
    """A document whose filename would be worth hiding."""
    payload = (FIX / "pdf-synthetic/native_english.pdf").read_bytes()
    doc = client.post(
        "/api/v1/documents", content=payload,
        params={"filename": "ARIF-CHOWDHURY-passport-scan.pdf",
                "title": "Carryover subject"}).json()
    return doc, payload


def _archive(client, outside, name, **extra):
    path = outside / name
    if path.exists():
        path.unlink()
    r = client.post("/api/v1/admin/backup/archive",
                    json={"destination": str(path), "passphrase": PASSPHRASE,
                          **extra})
    assert r.status_code == 200, r.text
    return path


def _login(password=ADMIN_PASSWORD, username="admin"):
    """A second, independent client, so one test cannot disturb another."""
    c = TestClient(app)
    r = c.post("/api/v1/auth/login",
               json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    c.headers["x-csrf-token"] = r.json()["csrf_token"]
    return c


# ---------------------------------------------------------------------------
# Manifest metadata exposure
# ---------------------------------------------------------------------------

def test_cleartext_manifest_discloses_no_filename_or_plaintext_hash(
        client, outside, subject):
    """REC-03 published both in manifest.json, readable without any secret.

    The filename here is deliberately the kind that identifies a person.
    """
    doc, payload = subject
    archive = _archive(client, outside, "metadata.scanerbak")

    with zipfile.ZipFile(archive) as z:
        manifest_bytes = z.read(backup_service.MANIFEST_NAME)
    text = manifest_bytes.decode()

    assert "ARIF-CHOWDHURY" not in text
    assert "passport-scan" not in text
    assert doc["id"] not in text

    manifest = json.loads(manifest_bytes)
    assert manifest["format"] == backup_service.BACKUP_FORMAT
    for entry in manifest["entries"]:
        # Only what integrity checking needs: an opaque member name, a hash
        # over ciphertext, and a size.
        assert set(entry) == {"member", "sha256_ciphertext", "size_bytes"}
        # The member name must not be the storage key, which carries the
        # document and version uuids. This is what the first attempt at this
        # change got wrong, and this assertion is what caught it.
        assert entry["member"].startswith("vault/")
        assert entry["member"].count("/") == 1
        assert doc["id"] not in entry["member"]

    # The archive's own file listing must not name documents either: an
    # attacker reads that without parsing anything.
    with zipfile.ZipFile(archive) as z:
        listing = "\n".join(z.namelist())
    assert doc["id"] not in listing
    assert "ARIF-CHOWDHURY" not in listing


def test_inspect_withholds_contents_without_the_passphrase(
        client, outside, subject):
    doc, _ = subject
    archive = _archive(client, outside, "inspect.scanerbak")

    shallow = client.post("/api/v1/admin/backup/inspect",
                          json={"archive": str(archive)})
    assert shallow.status_code == 200, shallow.text
    body = shallow.json()
    assert body["entry_count"] >= 1
    assert body["metadata_sealed"] is True
    assert body["contents"] is None, \
        "filenames were disclosed without the recovery passphrase"

    deep = client.post("/api/v1/admin/backup/inspect",
                       json={"archive": str(archive),
                             "passphrase": PASSPHRASE})
    assert deep.status_code == 200, deep.text
    contents = deep.json()["contents"]
    assert contents is not None
    names = [o["original_filename"] for o in contents["objects"]]
    assert any("ARIF-CHOWDHURY" in n for n in names), \
        "the passphrase did not open the sealed metadata"


def test_inspect_rejects_a_wrong_passphrase(client, outside, subject):
    archive = _archive(client, outside, "inspect-wrong.scanerbak")
    r = client.post("/api/v1/admin/backup/inspect",
                    json={"archive": str(archive),
                          "passphrase": "entirely-the-wrong-one"})
    assert r.status_code == 422
    assert r.json()["code"] == "backup.metadata_unreadable"


def test_tampered_sealed_metadata_is_detected(client, outside, subject):
    archive = _archive(client, outside, "metadata-tamper.scanerbak")
    rebuilt = outside / "metadata-tamper-rebuilt.scanerbak"
    if rebuilt.exists():
        rebuilt.unlink()
    with zipfile.ZipFile(archive) as src, \
            zipfile.ZipFile(rebuilt, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == backup_service.METADATA_NAME:
                blob = json.loads(data)
                raw = bytearray(base64.b64decode(blob["wrapped"]))
                raw[0] ^= 0xFF
                blob["wrapped"] = base64.b64encode(bytes(raw)).decode()
                data = json.dumps(blob, sort_keys=True,
                                  separators=(",", ":")).encode()
            dst.writestr(info.filename, data)

    r = client.post("/api/v1/admin/backup/verify",
                    json={"archive": str(rebuilt), "passphrase": PASSPHRASE})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["verified"] is False
    kinds = {p["kind"] for p in report["problems"]}
    # Either the declared hash catches it or the AEAD does; both are failures.
    assert kinds & {"metadata_hash_mismatch", "metadata_unreadable"}, kinds


# ---------------------------------------------------------------------------
# Integrity by authenticated decryption
# ---------------------------------------------------------------------------

def test_shallow_verification_does_not_claim_deep_verification(
        client, outside, subject):
    """"Not checked" must never be reported as "checked and fine"."""
    archive = _archive(client, outside, "shallow.scanerbak")
    r = client.post("/api/v1/admin/backup/verify",
                    json={"archive": str(archive), "passphrase": PASSPHRASE})
    report = r.json()
    assert report["verified"] is True
    assert report["deep_attempted"] is False
    assert report["deep_verified"] is None
    assert report["objects_decrypted"] == 0


def test_deep_verification_actually_decrypts_every_object(
        client, outside, subject):
    archive = _archive(client, outside, "deep.scanerbak")
    r = client.post("/api/v1/admin/backup/verify",
                    json={"archive": str(archive), "passphrase": PASSPHRASE,
                          "deep": True})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["verified"] is True
    assert report["deep_attempted"] is True
    assert report["deep_verified"] is True, report["decrypt_failures"]
    assert report["objects_decrypted"] >= 1
    assert report["decrypt_failures"] == []


def test_deep_verification_catches_an_object_that_will_not_open(
        client, outside, subject):
    """An archive whose hashes all agree but whose bytes no longer decrypt.

    Shallow verification passes this archive: every member hashes to exactly
    what the manifest says. Only decrypting it reveals that the workspace it
    would restore is unreadable.
    """
    archive = _archive(client, outside, "undecryptable.scanerbak")

    from scaner.db.models import Document, DocumentVersion
    doc, _ = subject
    with SessionLocal() as db:
        version = db.scalar(select(DocumentVersion).where(
            DocumentVersion.document_id == doc["id"]))
        original = version.encryption_json
        payload = json.loads(original)
        wrapped = bytearray(base64.b64decode(payload["wrapped_key"]))
        wrapped[0] ^= 0xFF          # the data key no longer unwraps
        payload["wrapped_key"] = base64.b64encode(bytes(wrapped)).decode()
        version.encryption_json = json.dumps(payload)
        db.commit()
    try:
        shallow = client.post(
            "/api/v1/admin/backup/verify",
            json={"archive": str(archive), "passphrase": PASSPHRASE}).json()
        assert shallow["verified"] is True, \
            "the premise of this test is that shallow verification passes"

        deep = client.post(
            "/api/v1/admin/backup/verify",
            json={"archive": str(archive), "passphrase": PASSPHRASE,
                  "deep": True}).json()
        assert deep["deep_verified"] is False
        assert deep["decrypt_failures"], "the broken object was not reported"

        # And such an archive must not restore.
        target = outside / "undecryptable-target"
        r = client.post("/api/v1/admin/backup/restore", json={
            "archive": str(archive), "target_dir": str(target),
            "passphrase": PASSPHRASE, "confirm": True})
        assert r.status_code == 422
        assert r.json()["code"] == "restore.objects_do_not_decrypt"
        assert not target.exists() or not any(target.iterdir())
    finally:
        with SessionLocal() as db:
            version = db.scalar(select(DocumentVersion).where(
                DocumentVersion.document_id == doc["id"]))
            version.encryption_json = original
            db.commit()


# ---------------------------------------------------------------------------
# An incomplete backup must not be confirmable for restore
# ---------------------------------------------------------------------------

def test_an_incomplete_archive_cannot_be_confirmed_for_restore(
        client, outside, subject):
    """REC-03 checked only ``verified`` here, so this restored silently."""
    archive = _archive(client, outside, "incomplete.scanerbak")

    # A document added AFTER the backup makes the archive genuinely
    # incomplete with respect to the authoritative database, without
    # corrupting anything inside it.
    extra = client.post(
        "/api/v1/documents",
        content=(FIX / "pdf-synthetic/native_english.pdf").read_bytes(),
        params={"filename": "added-after-backup.pdf", "title": "Later"})
    assert extra.status_code in (200, 201), extra.text

    report = client.post(
        "/api/v1/admin/backup/verify",
        json={"archive": str(archive), "passphrase": PASSPHRASE}).json()
    assert report["verified"] is True, "the archive itself is intact"
    assert report["complete"] is False
    assert report["incomplete_entries"]

    target = outside / "incomplete-target"
    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": True})
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "restore.archive_incomplete"
    assert not target.exists() or not any(target.iterdir()), \
        "an incomplete restore wrote data before refusing"

    # It remains restorable deliberately, after the operator has seen what
    # is missing -- refusal must not mean data is unrecoverable.
    forced = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": True, "allow_incomplete": True})
    assert forced.status_code == 200, forced.text
    assert forced.json()["restored"] is True


# ---------------------------------------------------------------------------
# Restored credentials of every class
# ---------------------------------------------------------------------------

def test_restore_clears_every_class_of_credential(client, outside, subject):
    """REC-03 cleared three tables; sharing, collection and pairing tokens
    survived a restore and kept working against the restored copy."""
    expected = {"sessions", "integration_tokens", "pending_fills",
                "share_grants", "collection_requests", "mobile_pairings"}
    assert set(backup_service.REVOKED_ON_RESTORE) == expected
    # Un-enrolling MFA during a restore would be a bypass, not a revocation.
    assert "user_mfa" not in backup_service.REVOKED_ON_RESTORE

    archive = _archive(client, outside, "credentials.scanerbak")
    target = outside / "credentials-target"
    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": True,
        "allow_incomplete": True})
    assert r.status_code == 200, r.text
    revoked = r.json()["credentials_revoked"]
    assert revoked["applied"] is True
    # Every table must be accounted for -- present and cleared, or reported
    # as absent. Silence about a table is the failure mode being excluded.
    assert set(revoked["deleted"]) == expected
    assert revoked["deleted"]["sessions"] is not None
    assert revoked["deleted"]["sessions"] >= 1, \
        "the restored database kept its sessions"

    # The ACTIVE workspace must be untouched: this very client still works.
    assert client.get("/api/v1/documents").status_code == 200


# ---------------------------------------------------------------------------
# Key management
# ---------------------------------------------------------------------------

def test_default_key_resolution_fails_closed_without_the_flag(tmp_path):
    """REC-03 proved this only by passing ``allow_create=False`` explicitly.

    Here the DEFAULT path is exercised: ``resolve_master_key`` is called the
    way the application calls it, with a workspace that holds ciphertext.
    """
    from scaner.core import crypto
    from scaner.core.config import Settings

    workspace = tmp_path / "ws"
    (workspace / "vault" / "doc").mkdir(parents=True)
    (workspace / "vault" / "doc" / "v1.enc").write_bytes(b"ciphertext")

    previous = dict(os.environ)
    try:
        os.environ["SCANER_DATA_DIR"] = str(workspace)
        os.environ.pop("SCANER_MASTER_KEY_B64", None)
        os.environ.pop("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", None)
        settings = Settings()
        assert crypto._workspace_has_encrypted_data(settings) is True
        with pytest.raises(RuntimeError) as caught:
            crypto.resolve_master_key(settings)      # no allow_create at all
        assert "generate" in str(caught.value).lower() or \
               "no master key" in str(caught.value).lower()
        # Nothing was minted.
        assert not (workspace / ".synthetic-dev-master-key").exists()
    finally:
        os.environ.clear()
        os.environ.update(previous)


def test_no_replacement_key_over_encrypted_database_columns(tmp_path):
    """REC-03 documented this gap: a workspace whose only ciphertext lived in
    database columns did not trip the guard, so a new key could be minted
    over it and every encrypted value became unreadable."""
    import sqlite3

    from scaner.core import crypto
    from scaner.core.config import Settings

    workspace = tmp_path / "columns-only"
    workspace.mkdir(parents=True)
    # No vault directory at all -- only an encrypted column value.
    connection = sqlite3.connect(workspace / "scaner.db")
    connection.execute("CREATE TABLE user_mfa (id TEXT, secret_encrypted TEXT)")
    connection.execute(
        "INSERT INTO user_mfa VALUES ('u1', '{\"ciphertext\": \"abc\"}')")
    connection.commit()
    connection.close()

    previous = dict(os.environ)
    try:
        os.environ["SCANER_DATA_DIR"] = str(workspace)
        os.environ.pop("SCANER_DB_KEY", None)
        os.environ.pop("SCANER_MASTER_KEY_B64", None)
        settings = Settings()
        assert crypto._workspace_has_encrypted_data(settings) is True, \
            "encrypted database columns were not detected"
        with pytest.raises(RuntimeError):
            crypto.resolve_master_key(settings)
    finally:
        os.environ.clear()
        os.environ.update(previous)


def test_an_empty_workspace_is_still_allowed_to_create_a_key(tmp_path):
    """The guard must block replacement, not first use."""
    from scaner.core import crypto
    from scaner.core.config import Settings

    workspace = tmp_path / "fresh"
    workspace.mkdir(parents=True)
    previous = dict(os.environ)
    try:
        os.environ["SCANER_DATA_DIR"] = str(workspace)
        os.environ["SCANER_ALLOW_PLAINTEXT_SYNTHETIC"] = "1"
        os.environ.pop("SCANER_MASTER_KEY_B64", None)
        settings = Settings()
        assert crypto._workspace_has_encrypted_data(settings) is False
        key, provider = crypto.resolve_master_key(settings)
        assert len(key) == 32
        assert provider == "synthetic_dev"
    finally:
        os.environ.clear()
        os.environ.update(previous)


def test_the_database_key_has_a_persistent_store_not_only_an_env_var():
    """REC-04 carryover: BOTH keys must persist securely.

    The vault master key has had a DPAPI store since REC-03; the SQLCipher key
    had none, so a real install had to keep it in a plaintext environment
    variable. Runtime proof of the DPAPI round-trip is in the Windows
    verification evidence; this asserts the mechanism exists and that
    configuration consults it without ever creating a key.
    """
    from scaner.core import config
    from scaner.core.crypto import OSKeystoreProvider

    provider = OSKeystoreProvider()
    for name in ("db_key", "store_db_key", "has_stored_db_key",
                 "store_master_key"):
        assert callable(getattr(provider, name, None)), name

    previous = os.environ.get("SCANER_DB_KEY")
    try:
        os.environ.pop("SCANER_DB_KEY", None)
        # No stored key anywhere in this synthetic workspace, so resolution
        # yields nothing -- and critically does NOT mint one.
        assert config._resolve_db_key() is None
        assert provider.has_stored_db_key() is False
        os.environ["SCANER_DB_KEY"] = "explicit-wins"
        assert config._resolve_db_key() == "explicit-wins"
        assert config.Settings().db_key_source == "environment"
    finally:
        if previous is None:
            os.environ.pop("SCANER_DB_KEY", None)
        else:
            os.environ["SCANER_DB_KEY"] = previous


# ---------------------------------------------------------------------------
# Integration-token lifecycle
# ---------------------------------------------------------------------------

def _issue_token(c):
    r = c.post("/api/v1/integration/token",
               json={"client": "browser_extension",
                     "scopes": ["autofill:discover"]})
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


def _use(token, expect=200):
    """Use a token on a token-only request: no cookie, no CSRF header."""
    with TestClient(app) as bare:
        r = bare.get("/api/v1/integration/profiles",
                     headers={"authorization": f"Bearer {token}"})
    assert r.status_code == expect, f"{r.status_code}: {r.text}"
    return r


def test_token_works_before_any_lifecycle_event(client):
    """The premise of every test below: the credential starts out working."""
    session = _login()
    token = _issue_token(session)
    _use(token, expect=200)


def test_logout_revokes_the_integration_token(client):
    """REC-03: signing out left the extension's token fully usable."""
    session = _login()
    token = _issue_token(session)
    _use(token, expect=200)

    out = session.post("/api/v1/auth/logout")
    assert out.status_code == 200, out.text
    assert out.json()["integration_tokens_revoked"] >= 1

    r = _use(token, expect=401)
    assert r.json()["code"] in ("integration.token_revoked",
                               "integration.session_ended")


def test_lock_suspends_the_token_and_unlock_restores_it(client):
    """Lock is reversible, so the credential must come back on unlock rather
    than force the client to pair again."""
    session = _login()
    token = _issue_token(session)
    _use(token, expect=200)

    assert session.post("/api/v1/auth/lock").status_code == 200
    r = _use(token, expect=401)
    assert r.json()["code"] == "integration.session_locked"

    assert session.post("/api/v1/auth/unlock",
                        json={"password": ADMIN_PASSWORD}).status_code == 200
    _use(token, expect=200)


def test_a_token_with_no_session_binding_is_refused(client):
    """Tokens predating the binding must not be grandfathered in."""
    from scaner.db.models import IntegrationToken

    session = _login()
    token = _issue_token(session)
    _use(token, expect=200)

    with SessionLocal() as db:
        row = db.scalars(select(IntegrationToken).where(
            IntegrationToken.revoked_at.is_(None))).all()[-1]
        row.session_id = None       # exactly what an upgraded row looks like
        db.commit()

    r = _use(token, expect=401)
    assert r.json()["code"] == "integration.token_unbound"


def test_password_change_ends_sessions_and_revokes_tokens(client):
    """Uses its own account on purpose.

    A password change ends every session the account holds, which is the
    behaviour under test -- so running it against the shared admin would tear
    down the module's own fixture. That it would have done so is itself the
    point: the change really does reach every session, not just the caller's.
    """
    original = "changer-synthetic-password"
    new_password = "another-synthetic-password"
    created = client.post("/api/v1/admin/users", json={
        "username": "carryover-changer", "display_name": "Changer",
        "password": original, "role": "admin"})
    assert created.status_code == 201, created.text

    session = _login(username="carryover-changer", password=original)
    other_device = _login(username="carryover-changer", password=original)
    token = _issue_token(session)
    _use(token, expect=200)

    r = session.post("/api/v1/auth/password",
                     json={"current_password": original,
                           "new_password": new_password})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sessions_ended"] >= 1
    assert body["integration_tokens_revoked"] >= 1
    # The second factor must survive: a reset is not a way around MFA.
    assert body["mfa_enrolment_preserved"] is True

    _use(token, expect=401)
    # Every session, not only the one that made the change.
    assert other_device.get("/api/v1/documents").status_code == 401
    # The old password no longer works, the new one does.
    bad = TestClient(app).post("/api/v1/auth/login",
                               json={"username": "carryover-changer",
                                     "password": original})
    assert bad.status_code == 401
    _login(username="carryover-changer", password=new_password)
    # The shared admin fixture was never touched.
    assert client.get("/api/v1/documents").status_code == 200


def test_wrong_current_password_cannot_change_it(client):
    session = _login()

    r = session.post("/api/v1/auth/password",
                     json={"current_password": "not-the-password",
                           "new_password": "a-perfectly-long-password"})
    assert r.status_code == 401
    assert r.json()["code"] == "auth.invalid_credentials"


def test_a_short_new_password_is_refused(client):
    session = _login()
    r = session.post("/api/v1/auth/password",
                     json={"current_password": ADMIN_PASSWORD,
                           "new_password": "short"})
    assert r.status_code == 422


def test_deactivation_revokes_the_users_tokens(client):
    created = client.post("/api/v1/admin/users", json={
        "username": "carryover-operator", "display_name": "Carryover",
        "password": "operator-synthetic-password", "role": "admin"})
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    operator = _login(username="carryover-operator",
                      password="operator-synthetic-password")
    token = _issue_token(operator)
    _use(token, expect=200)

    r = client.patch(f"/api/v1/admin/users/{user_id}",
                     json={"status": "deactivated"})
    assert r.status_code == 200, r.text
    assert r.json()["integration_tokens_revoked"] >= 1
    _use(token, expect=401)


def test_admin_password_reset_revokes_the_users_credentials(client):
    created = client.post("/api/v1/admin/users", json={
        "username": "carryover-reset", "display_name": "Reset me",
        "password": "reset-synthetic-password", "role": "admin"})
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    victim = _login(username="carryover-reset",
                    password="reset-synthetic-password")
    token = _issue_token(victim)
    _use(token, expect=200)

    r = client.post(f"/api/v1/admin/users/{user_id}/reset-password",
                    json={"new_password": "a-fresh-synthetic-password"})
    assert r.status_code == 200, r.text
    assert r.json()["integration_tokens_revoked"] >= 1
    assert r.json()["sessions_ended"] >= 1
    _use(token, expect=401)
    # The victim's old session is gone too.
    assert victim.get("/api/v1/documents").status_code == 401


# ---------------------------------------------------------------------------
# Approved values must not silently change between preview and confirmation
# ---------------------------------------------------------------------------

def _verified_profile(c, name="ARIF CHOWDHURY"):
    profile = c.post("/api/v1/profiles",
                     json={"display_name": name}).json()
    for key, value in [("full_name", name), ("nationality", "BGD")]:
        c.post(f"/api/v1/profiles/{profile['id']}/fields",
               json={"field_key": key, "value": value, "scope": "person"})
    detail = c.get(f"/api/v1/profiles/{profile['id']}").json()
    for field in detail["fields"]:
        c.post(f"/api/v1/profiles/{profile['id']}/fields/{field['id']}/verify",
               json={"justification": "synthetic"})
    return profile


def _preview(c, token, profile, targets=("full_name", "nationality")):
    mappings = [{"target": t, "source_key": t} for t in targets]
    r = c.post("/api/v1/integration/autofill/preview",
               json={"profile_id": profile["id"], "target_kind": "browser_dom",
                     "mappings": mappings, "context": {"form": "synthetic"}},
               headers={"authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    return r.json()


def test_confirmation_releases_exactly_what_was_previewed(client):
    """The premise: an unchanged proposal confirms cleanly and completely."""
    session = _login()
    token = session.post("/api/v1/integration/token", json={
        "client": "browser_extension",
        "scopes": ["autofill:discover", "autofill:preview",
                   "autofill:confirm"]}).json()["token"]
    profile = _verified_profile(session, "CONFIRM CLEAN")
    preview = _preview(session, token, profile)
    assert set(preview["proposed"]) == {"full_name", "nationality"}

    r = session.post("/api/v1/integration/autofill/confirm",
                     json={"profile_id": profile["id"],
                           "nonce": preview["nonce"],
                           "binding": preview["binding"]},
                     headers={"authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["approved_fields"] == preview["proposed"]
    assert body["withdrawn"] == []
    assert body["automatic_submission"] is False


def test_a_value_changed_after_preview_invalidates_the_whole_confirmation(
        client):
    """REC-03 released the fields that still matched and silently dropped the
    rest, so a confirmation could be partly honoured against a proposal the
    person never saw. Any material change must now invalidate all of it."""
    session = _login()
    token = session.post("/api/v1/integration/token", json={
        "client": "browser_extension",
        "scopes": ["autofill:discover", "autofill:preview",
                   "autofill:confirm"]}).json()["token"]
    profile = _verified_profile(session, "CHANGED AFTER PREVIEW")
    preview = _preview(session, token, profile)
    assert preview["proposed"]["nationality"] == "BGD"

    # The evidence behind one field is withdrawn between the two calls.
    detail = session.get(f"/api/v1/profiles/{profile['id']}").json()
    target = next(f for f in detail["fields"]
                  if f["field_key"] == "nationality")
    from scaner.db.models import ProfileField
    with SessionLocal() as db:
        row = db.get(ProfileField, target["id"])
        row.status = "superseded"       # a newer document replaced it
        db.commit()

    r = session.post("/api/v1/integration/autofill/confirm",
                     json={"profile_id": profile["id"],
                           "nonce": preview["nonce"],
                           "binding": preview["binding"]},
                     headers={"authorization": f"Bearer {token}"})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "autofill.proposal_changed"
    # The unaffected field must NOT have been released.
    assert "ARIF" not in r.text and "CHANGED AFTER PREVIEW" not in r.text
    # And the diff explains what moved without quoting identity values.
    assert "no_longer_eligible" in body["detail"]


def test_an_invalidated_confirmation_cannot_be_retried(client):
    """It is single-use: invalidating it must also consume it, so a client
    cannot simply confirm again and hope the second attempt lands."""
    session = _login()
    token = session.post("/api/v1/integration/token", json={
        "client": "browser_extension",
        "scopes": ["autofill:discover", "autofill:preview",
                   "autofill:confirm"]}).json()["token"]
    profile = _verified_profile(session, "RETRY REFUSED")
    preview = _preview(session, token, profile)

    detail = session.get(f"/api/v1/profiles/{profile['id']}").json()
    from scaner.db.models import ProfileField
    with SessionLocal() as db:
        row = db.get(ProfileField, next(
            f["id"] for f in detail["fields"]
            if f["field_key"] == "nationality"))
        row.status = "superseded"
        db.commit()

    confirm = {"profile_id": profile["id"], "nonce": preview["nonce"],
               "binding": preview["binding"]}
    auth = {"authorization": f"Bearer {token}"}
    first = session.post("/api/v1/integration/autofill/confirm",
                         json=confirm, headers=auth)
    assert first.status_code == 409
    assert first.json()["code"] == "autofill.proposal_changed"

    # Restore eligibility, then retry the SAME confirmation.
    with SessionLocal() as db:
        row = db.get(ProfileField, next(
            f["id"] for f in detail["fields"]
            if f["field_key"] == "nationality"))
        row.status = "verified"         # eligibility restored
        db.commit()

    second = session.post("/api/v1/integration/autofill/confirm",
                          json=confirm, headers=auth)
    assert second.status_code == 409
    assert second.json()["code"] in ("autofill.replayed",
                                    "autofill.stale_preview")


# ---------------------------------------------------------------------------
# MFA enforcement and bypass rejection
# ---------------------------------------------------------------------------

def _satisfy(session, secret):
    """Satisfy the second factor for a session.

    Uses the NEXT time step, not the current one: enrolment was confirmed with
    the current step's code and the same code cannot be used twice, which is
    the replay protection working rather than a problem to route around.
    Within SKEW_STEPS the server accepts it.
    """
    import time

    from scaner.modules.identity_access import mfa as mfa_mod
    r = session.post("/api/v1/auth/mfa/verify", json={
        "code": mfa_mod.totp_at(secret, time.time() + mfa_mod.STEP_SECONDS)})
    assert r.status_code == 200, r.text
    return r


@pytest.fixture
def mfa_user(client):
    """An enrolled account, torn down so no other test inherits the factor."""
    from scaner.db.models import UserMfa

    # A fresh account per test: an enrolled second factor is exactly the kind
    # of state that leaked between modules before F-TEST-005 was fixed, and
    # reusing one name here would reintroduce it within this module.
    username = f"carryover-mfa-{uuid.uuid4().hex[:8]}"
    password = "mfa-synthetic-password"
    created = client.post("/api/v1/admin/users", json={
        "username": username, "display_name": "MFA subject",
        "password": password, "role": "admin"})
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    session = _login(username=username, password=password)
    begin = session.post("/api/v1/auth/mfa/enroll")
    assert begin.status_code == 200, begin.text
    secret = begin.json()["secret"]

    from scaner.modules.identity_access import mfa as mfa_mod
    confirmed = session.post("/api/v1/auth/mfa/confirm",
                             json={"code": mfa_mod.totp_at(secret)})
    assert confirmed.status_code == 200, confirmed.text
    recovery = confirmed.json().get("recovery_codes") or []

    yield {"user_id": user_id, "username": username, "password": password,
           "secret": secret, "recovery_codes": recovery}

    with SessionLocal() as db:
        for row in db.scalars(select(UserMfa).where(
                UserMfa.user_id == user_id)).all():
            db.delete(row)
        db.commit()


def test_an_enrolled_session_is_authorised_for_nothing_until_verified(
        mfa_user):
    """Authenticated is not authorised. Every permissioned route must refuse."""
    session = _login(username=mfa_user["username"],
                     password=mfa_user["password"])
    assert session.post("/api/v1/auth/login", json={
        "username": mfa_user["username"],
        "password": mfa_user["password"]}).json()["mfa_required"] is True

    for method, path, body in (
            ("get", "/api/v1/documents", None),
            ("get", "/api/v1/profiles", None),
            ("get", "/api/v1/admin/users", None),
            ("post", "/api/v1/profiles", {"display_name": "should not exist"}),
            ("post", "/api/v1/integration/token",
             {"client": "browser_extension", "scopes": ["autofill:discover"]}),
    ):
        r = getattr(session, method)(path, **({"json": body} if body else {}))
        assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
        assert r.json()["code"] == "auth.mfa_required", path


def test_a_wrong_code_does_not_satisfy_the_factor(mfa_user):
    session = _login(username=mfa_user["username"],
                     password=mfa_user["password"])
    r = session.post("/api/v1/auth/mfa/verify", json={"code": "000000"})
    assert r.status_code >= 400
    assert session.get("/api/v1/documents").status_code == 401


def test_a_correct_code_satisfies_it_and_cannot_be_replayed(mfa_user):
    import time

    from scaner.modules.identity_access import mfa as mfa_mod

    session = _login(username=mfa_user["username"],
                     password=mfa_user["password"])
    code = mfa_mod.totp_at(mfa_user["secret"],
                           time.time() + mfa_mod.STEP_SECONDS)
    r = session.post("/api/v1/auth/mfa/verify", json={"code": code})
    assert r.status_code == 200, r.text
    assert r.json()["session_satisfied"] is True
    assert session.get("/api/v1/documents").status_code == 200

    # A second session must not be able to reuse the same code.
    other = _login(username=mfa_user["username"],
                   password=mfa_user["password"])
    replay = other.post("/api/v1/auth/mfa/verify", json={"code": code})
    assert replay.status_code >= 400
    assert replay.json()["code"] == "mfa.code_already_used"

    # Nor an EARLIER code that is still inside the skew window. This is the
    # case F-SEC-009 missed: the old check compared a wall-clock timestamp
    # with the matched counter, so any code the window still accepts but that
    # was not from the current step slipped past it.
    for offset in (0, -mfa_mod.STEP_SECONDS):
        earlier = mfa_mod.totp_at(mfa_user["secret"], time.time() + offset)
        if earlier == code:
            continue
        stale = other.post("/api/v1/auth/mfa/verify", json={"code": earlier})
        assert stale.status_code >= 400, \
            f"a code {offset}s old was accepted after a later one"
        assert stale.json()["code"] in ("mfa.code_already_used",
                                       "mfa.invalid_code",
                                       "mfa.locked_out")

    # The session that did verify stays satisfied throughout.
    assert session.get("/api/v1/documents").status_code == 200


def test_an_integration_token_is_not_a_way_around_the_factor(client, mfa_user):
    """Issue a token from a satisfied session, then enrol-equivalent: make the
    session unsatisfied again. The token must stop working with it."""
    from scaner.db.models import Session as SessionRow
    from scaner.modules.identity_access import mfa as mfa_mod

    session = _login(username=mfa_user["username"],
                     password=mfa_user["password"])
    _satisfy(session, mfa_user["secret"])

    token = session.post("/api/v1/integration/token", json={
        "client": "browser_extension",
        "scopes": ["autofill:discover"]}).json()["token"]
    _use(token, expect=200)

    with SessionLocal() as db:
        for row in db.scalars(select(SessionRow).where(
                SessionRow.user_id == mfa_user["user_id"])).all():
            row.mfa_satisfied = False
        db.commit()

    r = _use(token, expect=401)
    assert r.json()["code"] == "integration.mfa_required"


def test_a_recovery_code_works_once(mfa_user):
    codes = mfa_user["recovery_codes"]
    assert codes, "enrolment issued no recovery codes"
    session = _login(username=mfa_user["username"],
                     password=mfa_user["password"])
    assert session.post("/api/v1/auth/mfa/verify",
                        json={"code": codes[0]}).status_code == 200
    assert session.get("/api/v1/documents").status_code == 200

    other = _login(username=mfa_user["username"],
                   password=mfa_user["password"])
    again = other.post("/api/v1/auth/mfa/verify", json={"code": codes[0]})
    assert again.status_code >= 400, "a recovery code was accepted twice"


def test_only_an_administrator_can_reset_another_factor(client, mfa_user):
    created = client.post("/api/v1/admin/users", json={
        "username": f"carryover-viewer-{uuid.uuid4().hex[:8]}",
        "display_name": "Viewer",
        "password": "viewer-synthetic-password", "role": "viewer"})
    assert created.status_code == 201, created.text
    viewer = _login(username=created.json()["username"],
                    password="viewer-synthetic-password")

    r = viewer.post("/api/v1/auth/mfa/reset",
                    json={"user_id": mfa_user["user_id"]})
    assert r.status_code == 403

    ok = client.post("/api/v1/auth/mfa/reset",
                     json={"user_id": mfa_user["user_id"]})
    assert ok.status_code == 200, ok.text
