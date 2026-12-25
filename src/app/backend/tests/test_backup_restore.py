"""Backup, verification and isolated restore (REC-03 section 4).

Covers F-DATA-001, F-DATA-002, F-DATA-003, F-DATA-005 and F-DATA-007.

The point of these tests is the *negative* cases. A backup system that only
ever proves "a good archive verifies" is the system this replaces: the old
``backup_verify`` read the manifest out of the archive and checked that the
names it listed were present in it, so it compared the manifest with itself
and a corrupted payload still verified.
"""
import io
import json
import os
import tempfile
import base64 as base64_mod
import zipfile
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.admin import backup as backup_service  # noqa: E402

FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"
PASSPHRASE = "synthetic-recovery-passphrase"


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
def outside():
    """A destination outside the vault (F-DATA-005)."""
    path = Path(tempfile.mkdtemp(prefix="scaner-backup-suite-"))
    yield path


@pytest.fixture(scope="module")
def populated(client):
    """A document with known content, so hashes mean something."""
    payload = (FIX / "pdf-synthetic/native_english.pdf").read_bytes()
    doc = client.post("/api/v1/documents", content=payload,
                      params={"filename": "backup-subject.pdf",
                              "title": "Backup subject"}).json()
    return doc, payload


def _make(client, outside, name):
    archive = outside / name
    if archive.exists():
        archive.unlink()
    r = client.post("/api/v1/admin/backup/archive", json={
        "destination": str(archive), "passphrase": PASSPHRASE})
    assert r.status_code == 200, r.text
    return archive, r.json()


# --------------------------------------------------------------------------
# Creation
# --------------------------------------------------------------------------

def test_backup_includes_database_and_wrapped_keys(client, outside, populated):
    """F-DATA-001: the archive used to hold ciphertext and a manifest only."""
    archive, result = _make(client, outside, "complete.zip")
    assert result["database_included"] is True
    assert result["entries"] >= 1

    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        assert backup_service.DB_MEMBER in names, "no database snapshot"
        assert backup_service.RECOVERY_NAME in names, "no recovery block"
        assert backup_service.SIGNATURE_NAME in names, "manifest not signed"
        recovery = json.loads(z.read(backup_service.RECOVERY_NAME))
        blob = json.dumps(recovery)

    # Key material must be wrapped, never stored in the clear.
    assert "wrapped" in recovery["master_key"]
    assert recovery["kdf"]["algorithm"] == "scrypt"
    from scaner.core.config import settings
    from scaner.core.crypto import get_master_key
    import base64
    plain = base64.b64encode(get_master_key(settings)).decode()
    assert plain not in blob, "master key appears in the archive in clear"
    assert get_master_key(settings).hex() not in blob


def test_backup_refuses_destination_inside_the_vault(client, populated):
    """F-DATA-005: a backup inside the vault is lost with the vault."""
    from scaner.core.config import settings
    inside = Path(settings.data_dir) / "self-backup.zip"
    r = client.post("/api/v1/admin/backup/archive", json={
        "destination": str(inside), "passphrase": PASSPHRASE})
    assert r.status_code == 422
    assert r.json()["code"] == "backup.destination_inside_vault"
    assert not inside.exists()


def test_backup_requires_a_strong_passphrase(client, outside, populated):
    r = client.post("/api/v1/admin/backup/archive", json={
        "destination": str(outside / "weak.zip"), "passphrase": "short"})
    assert r.status_code == 422
    assert r.json()["code"] == "backup.weak_passphrase"


# --------------------------------------------------------------------------
# Verification: the negative cases
# --------------------------------------------------------------------------

def test_verification_detects_corrupted_ciphertext(client, outside, populated):
    """F-DATA-003: a flipped payload must fail, not pass."""
    archive, _ = _make(client, outside, "corrupt.zip")
    tampered = outside / "corrupt-tampered.zip"

    with zipfile.ZipFile(archive) as src, \
            zipfile.ZipFile(tampered, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename.startswith("vault/"):
                data = b"CORRUPTED" + data[9:] if len(data) > 9 else b"X"
            dst.writestr(info.filename, data)

    report = backup_service.verify_backup(tampered, passphrase=PASSPHRASE)
    assert report["verified"] is False
    assert any(p["kind"] == "ciphertext_hash_mismatch"
               for p in report["problems"]), report["problems"]


def test_verification_detects_a_modified_manifest(client, outside, populated):
    """An edited manifest must fail authentication."""
    archive, _ = _make(client, outside, "manifest.zip")
    tampered = outside / "manifest-tampered.zip"

    with zipfile.ZipFile(archive) as src, \
            zipfile.ZipFile(tampered, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == backup_service.MANIFEST_NAME:
                manifest = json.loads(data)
                manifest["app_version"] = "9.9.9-forged"
                data = json.dumps(manifest, sort_keys=True,
                                  separators=(",", ":")).encode()
            dst.writestr(info.filename, data)

    report = backup_service.verify_backup(tampered, passphrase=PASSPHRASE)
    assert report["manifest_authenticated"] is False
    assert report["verified"] is False
    assert any(p["kind"] == "manifest_signature_invalid"
               for p in report["problems"])


def test_verification_detects_a_missing_object(client, outside, populated):
    archive, _ = _make(client, outside, "missing.zip")
    stripped = outside / "missing-stripped.zip"

    with zipfile.ZipFile(archive) as src, \
            zipfile.ZipFile(stripped, "w") as dst:
        dropped = False
        for info in src.infolist():
            if info.filename.startswith("vault/") and not dropped:
                dropped = True
                continue
            dst.writestr(info.filename, src.read(info.filename))
    assert dropped, "fixture produced no vault entry to drop"

    report = backup_service.verify_backup(stripped, passphrase=PASSPHRASE)
    assert report["verified"] is False
    assert any(p["kind"] == "entry_missing" for p in report["problems"])


def test_verification_detects_a_missing_database(client, outside, populated):
    """An archive without a database cannot restore a workspace."""
    archive, _ = _make(client, outside, "nodb.zip")
    stripped = outside / "nodb-stripped.zip"
    with zipfile.ZipFile(archive) as src, \
            zipfile.ZipFile(stripped, "w") as dst:
        for info in src.infolist():
            if info.filename == backup_service.DB_MEMBER:
                continue
            dst.writestr(info.filename, src.read(info.filename))

    report = backup_service.verify_backup(stripped, passphrase=PASSPHRASE)
    assert report["verified"] is False
    assert any(p["kind"] == "database_missing" for p in report["problems"])


def test_verification_rejects_an_unsafe_archive_entry(client, outside,
                                                      populated):
    """A crafted member name must never be joined to a directory ("zip slip")."""
    archive, _ = _make(client, outside, "slip.zip")
    hostile = outside / "slip-hostile.zip"
    with zipfile.ZipFile(archive) as src, \
            zipfile.ZipFile(hostile, "w") as dst:
        for info in src.infolist():
            dst.writestr(info.filename, src.read(info.filename))
        dst.writestr("vault/../../escaped.txt", b"owned")

    report = backup_service.verify_backup(hostile, passphrase=PASSPHRASE)
    assert report["verified"] is False
    assert any(p["kind"] in ("unsafe_member", "unexpected_member")
               for p in report["problems"]), report["problems"]

    # And the key resolver refuses the name outright.
    from scaner.core.storage_keys import UnsafeStorageKey, key_from_archive_name
    with pytest.raises(UnsafeStorageKey):
        key_from_archive_name("vault/../../escaped.txt")


def test_verification_fails_with_the_wrong_passphrase(client, outside,
                                                      populated):
    archive, _ = _make(client, outside, "wrongpass.zip")
    report = backup_service.verify_backup(
        archive, passphrase="definitely-not-the-passphrase")
    assert report["manifest_authenticated"] is False
    assert report["verified"] is False


def test_verification_rejects_a_truncated_archive(client, outside, populated):
    archive, _ = _make(client, outside, "truncated.zip")
    broken = outside / "truncated-broken.zip"
    broken.write_bytes(archive.read_bytes()[: len(archive.read_bytes()) // 3])
    with pytest.raises(backup_service.BackupError) as exc:
        backup_service.verify_backup(broken, passphrase=PASSPHRASE)
    assert exc.value.code in ("backup.corrupt_archive", "backup.manifest_missing")


# --------------------------------------------------------------------------
# Key recovery, independent of DPAPI
# --------------------------------------------------------------------------

def test_keys_recover_without_the_original_account(client, outside, populated):
    """The recovery path must not depend on the machine's key store.

    This is the property that matters if the Windows profile is lost: the
    passphrase alone, with the archive, must yield the key material.
    """
    archive, _ = _make(client, outside, "recovery.zip")
    recovered = backup_service.recover_keys(archive, PASSPHRASE)

    from scaner.core.config import settings
    from scaner.core.crypto import get_master_key
    assert recovered["master_key"] == get_master_key(settings)

    with pytest.raises(backup_service.BackupError) as exc:
        backup_service.recover_keys(archive, "wrong-passphrase-entirely")
    assert exc.value.code == "backup.recovery_failed"


# --------------------------------------------------------------------------
# Restore
# --------------------------------------------------------------------------

def test_restore_preview_writes_nothing(client, outside, populated):
    archive, _ = _make(client, outside, "preview.zip")
    target = outside / "preview-target"
    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": False}).json()
    assert r["restored"] is False
    assert r["preview"] is True
    assert r["would_restore_entries"] >= 1
    assert not target.exists() or not any(target.iterdir())


def test_restore_refuses_the_active_workspace(client, outside, populated):
    """Never overwrite the workspace in use."""
    from scaner.core.config import settings
    archive, _ = _make(client, outside, "active.zip")
    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(settings.data_dir),
        "passphrase": PASSPHRASE, "confirm": True})
    assert r.status_code == 422
    assert r.json()["code"] == "restore.target_is_active_workspace"


def test_restore_refuses_a_failed_archive(client, outside, populated):
    """Integrity first: a bad archive is never unpacked."""
    archive, _ = _make(client, outside, "badrestore.zip")
    tampered = outside / "badrestore-tampered.zip"
    with zipfile.ZipFile(archive) as src, \
            zipfile.ZipFile(tampered, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename.startswith("vault/"):
                data = b"X" * len(data)
            dst.writestr(info.filename, data)

    target = outside / "badrestore-target"
    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(tampered), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": True})
    assert r.status_code == 422
    assert r.json()["code"] == "restore.verification_failed"
    assert not target.exists() or not any(target.iterdir())


def test_restore_into_an_isolated_directory(client, outside, populated):
    """F-DATA-002: there was no restore operation at all."""
    doc, payload = populated
    archive, _ = _make(client, outside, "restore.zip")
    target = outside / "restore-target"

    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": True})
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["restored"] is True
    assert result["database_restored"] is True
    assert result["active_workspace_modified"] is False
    assert result["entries_restored"] >= 1

    assert (target / "scaner.db").exists()
    restored_files = list(target.rglob("*.enc"))
    assert restored_files, "no ciphertext objects were restored"

    # The restored ciphertext must decrypt to the original bytes under the
    # recovered key. A manifest check alone would not have proved this.
    import hashlib

    from scaner.core.crypto import decrypt_bytes
    from scaner.core.storage_keys import resolve
    keys = backup_service.recover_keys(archive, PASSPHRASE)

    # From format 3 the document identifiers and plaintext hashes live in the
    # SEALED metadata, not the cleartext manifest, so they come out only with
    # the passphrase. Open them the way a recovering operator would.
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read(backup_service.MANIFEST_NAME))
        recovery = json.loads(z.read(backup_service.RECOVERY_NAME))
        wrapping_key, _ = backup_service._derive(
            PASSPHRASE, base64_mod.b64decode(recovery["kdf"]["salt"]))
        sealed = json.loads(backup_service._unwrap(
            wrapping_key, json.loads(z.read(backup_service.METADATA_NAME))))

    # And they must NOT be readable from the manifest itself.
    for public_entry in manifest["entries"]:
        assert "original_filename" not in public_entry
        assert "sha256_plaintext" not in public_entry
        assert "document_id" not in public_entry

    entry = next(e for e in sealed["entries"]
                 if e["document_id"] == doc["id"])

    from scaner.db.models import DocumentVersion
    from scaner.db.session import SessionLocal
    with SessionLocal() as db:
        version = db.get(DocumentVersion, entry["version_id"])
        encryption = json.loads(version.encryption_json)

    import base64
    restored_path = resolve(entry["storage_key"], target)
    encryption["ciphertext"] = base64.b64encode(
        restored_path.read_bytes()).decode()
    plaintext = decrypt_bytes(keys["master_key"], encryption)

    assert hashlib.sha256(plaintext).hexdigest() == entry["sha256_plaintext"]
    assert plaintext == payload, "restored content differs from the original"


def test_restore_refuses_a_non_empty_target(client, outside, populated):
    archive, _ = _make(client, outside, "nonempty.zip")
    target = outside / "nonempty-target"
    target.mkdir(parents=True, exist_ok=True)
    (target / "existing.txt").write_text("do not clobber me")

    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": True})
    assert r.status_code == 422
    assert r.json()["code"] == "restore.target_not_empty"
    assert (target / "existing.txt").read_text() == "do not clobber me"


def test_inspect_reports_contents_without_extracting(client, outside,
                                                     populated):
    archive, _ = _make(client, outside, "inspect.zip")
    info = client.post("/api/v1/admin/backup/inspect", json={
        "archive": str(archive)}).json()
    assert info["database_included"] is True
    assert info["recovery_block_present"] is True
    assert info["signed"] is True
    assert info["entry_count"] >= 1
    assert info["schema_revision"] != "" or info["format"]


def test_restore_revokes_sessions_and_integration_tokens(client, outside,
                                                         populated):
    """A restore must not hand out live credentials.

    Found by the REC-03 section 4 recovery drill, step 9: the backup copies
    the sessions and integration_tokens tables like any other data, so a
    session cookie or scoped token captured before the backup authenticated
    against the restored copy. The restore now clears those rows in the
    RESTORED database only.
    """
    archive, _ = _make(client, outside, "revoke.zip")
    target = outside / "revoke-target"

    r = client.post("/api/v1/admin/backup/restore", json={
        "archive": str(archive), "target_dir": str(target),
        "passphrase": PASSPHRASE, "confirm": True})
    assert r.status_code == 200, r.text
    revoked = r.json()["credentials_revoked"]
    assert revoked["applied"] is True

    # Every credential table is accounted for: a count, or None if the table
    # is absent from the restored schema. Never silently skipped.
    for table in backup_service.REVOKED_ON_RESTORE:
        assert table in revoked["deleted"]

    # The restored database really holds no sessions or tokens any more.
    from scaner.core.config import settings
    from scaner.db import sqlcipher as cipher
    keys = backup_service.recover_keys(archive, PASSPHRASE)
    conn = cipher.connect(str(target / "scaner.db"), keys["db_key"])
    try:
        for table in ("sessions", "integration_tokens", "pending_fills"):
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,)).fetchone()
            if exists:
                count = conn.execute(
                    f"SELECT count(*) FROM {table}").fetchone()[0]
                assert count == 0, f"{table} still holds {count} rows"
    finally:
        conn.close()

    # The ACTIVE workspace keeps its own session: this client is still logged
    # in, which proves nothing was revoked outside the restore target.
    assert client.get("/api/v1/documents").status_code == 200
    assert Path(settings.data_dir).resolve() != target.resolve()
