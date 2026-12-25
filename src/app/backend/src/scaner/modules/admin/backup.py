"""Encrypted backup, verification and isolated restore.

Resolves F-DATA-001, F-DATA-002, F-DATA-003, F-DATA-005 and supports
F-DATA-007.

What was wrong before
---------------------
``backup_archive`` zipped vault ciphertext plus a manifest and nothing else:
no database, no key material, so the archive could not restore a workspace
(F-DATA-001). There was no restore operation at all (F-DATA-002).
``backup_verify`` read ``manifest.json`` out of the same archive and checked
only that the names it listed were present in that archive — it compared the
manifest with itself, so a corrupted payload still verified (F-DATA-003). The
archive was written back into the vault it was backing up (F-DATA-005).

Design
------
An archive holds four things:

``manifest.json``
    One entry per object, carrying the canonical storage key, the SHA-256 of
    the **ciphertext as stored**, the SHA-256 of the plaintext as recorded in
    the database, and the sizes. Plus schema revision, application version and
    counts.
``manifest.sig``
    HMAC-SHA256 over the exact ``manifest.json`` bytes, under a key derived
    from the owner's recovery passphrase. A manifest edited after the fact no
    longer authenticates, so tampering is detected rather than trusted.
``recovery.json``
    The master key and the database key, each wrapped with AES-256-GCM under a
    key-encryption key derived from the recovery passphrase with scrypt. **No
    plaintext key material is ever written.** This is what makes recovery
    independent of the original Windows account and its DPAPI state: the
    passphrase is held by the owner, not by the machine.
``db/scaner.db`` and ``vault/<storage key>``
    A consistent database snapshot taken through SQLite's online backup API,
    and the ciphertext objects themselves.

Verification recomputes hashes over the bytes actually present and compares
them with the manifest, then compares the manifest against the database where
one is available. Restore unpacks into an isolated directory, refusing to touch
the active workspace, and re-validates every entry on the way in.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import sqlite3
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from scaner.core import storage_keys
from scaner.core.storage_keys import UnsafeStorageKey

MANIFEST_NAME = "manifest.json"
SIGNATURE_NAME = "manifest.sig"
RECOVERY_NAME = "recovery.json"
DB_MEMBER = "db/scaner.db"
VAULT_PREFIX = "vault"

BACKUP_FORMAT = "scaner-backup/2"
MIN_PASSPHRASE_LENGTH = 12

#: scrypt parameters. n=2**15 keeps derivation near ~100 ms on a desktop CPU
#: while making offline guessing expensive.
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
#: scrypt needs ~128*n*r bytes (32 MiB here), which is just over OpenSSL's
#: default cap, so the limit must be stated explicitly.
SCRYPT_MAXMEM = 128 * SCRYPT_N * SCRYPT_R * 2

#: Refuse absurd archives early rather than inflating them into memory.
MAX_ENTRY_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024 * 1024


class BackupError(Exception):
    """A backup could not be produced, verified or restored."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------
# Key derivation and wrapping
# --------------------------------------------------------------------------

def _derive(passphrase: str, salt: bytes) -> tuple[bytes, bytes]:
    """Derive (wrapping key, manifest HMAC key) from the recovery passphrase.

    Two independent keys come out of one derivation so that the key used to
    unwrap secrets is never also used to authenticate the manifest.
    """
    if not isinstance(passphrase, str) or len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise BackupError(
            "backup.weak_passphrase",
            f"Recovery passphrase must be at least {MIN_PASSPHRASE_LENGTH} "
            "characters. It is the only way to recover this backup without "
            "the original Windows account.")
    material = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt,
                              n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=64,
                              maxmem=SCRYPT_MAXMEM)
    return material[:32], material[32:]


def _wrap(wrapping_key: bytes, secret: bytes) -> dict:
    nonce = os.urandom(12)
    sealed = AESGCM(wrapping_key).encrypt(nonce, secret, None)
    import base64
    return {"nonce": base64.b64encode(nonce).decode(),
            "wrapped": base64.b64encode(sealed).decode()}


def _unwrap(wrapping_key: bytes, blob: dict) -> bytes:
    import base64
    return AESGCM(wrapping_key).decrypt(
        base64.b64decode(blob["nonce"]), base64.b64decode(blob["wrapped"]), None)


# --------------------------------------------------------------------------
# Database snapshot
# --------------------------------------------------------------------------

def snapshot_database(db_path: Path, destination: Path,
                      db_key: str | None) -> None:
    """Copy the live database to ``destination`` as a consistent snapshot.

    Uses SQLite's online backup API rather than a file copy: with WAL
    journalling a plain copy can capture a torn state where committed pages
    live in the ``-wal`` sidecar that was not copied with it.
    """
    if not db_path.exists():
        raise BackupError("backup.database_missing",
                          f"Database not found at {db_path}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    if db_key:
        import sqlcipher3 as driver
    else:
        driver = sqlite3

    # PRAGMA key takes no bound parameter; apply_key contains the key so a
    # driver error cannot carry it into a traceback (F-SEC-006).
    from scaner.db import sqlcipher as cipher

    source = driver.connect(str(db_path))
    try:
        if db_key:
            cipher.apply_key(source, db_key)
            cipher.assert_encrypted(source, db_key, integrity_check=False)
        target = driver.connect(str(destination))
        try:
            if db_key:
                cipher.apply_key(target, db_key)
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


# --------------------------------------------------------------------------
# Manifest
# --------------------------------------------------------------------------

@dataclass
class BackupEntry:
    storage_key: str
    document_id: str
    version_id: str
    version_no: int
    operation: str
    sha256_ciphertext: str
    sha256_plaintext: str
    size_bytes: int
    original_filename: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class BackupResult:
    path: Path
    entries: int
    archive_sha256: str
    bytes_written: int
    manifest: dict
    skipped: list = field(default_factory=list)


def _collect_entries(db, workspace_id: str, data_dir: Path
                     ) -> tuple[list[BackupEntry], list[dict]]:
    from sqlalchemy import select

    from scaner.db.models import Document, DocumentVersion

    entries: list[BackupEntry] = []
    skipped: list[dict] = []

    documents = db.scalars(select(Document).where(
        Document.workspace_id == workspace_id)).all()
    for document in documents:
        versions = db.scalars(select(DocumentVersion).where(
            DocumentVersion.document_id == document.id)).all()
        for version in versions:
            if not version.storage_key:
                continue
            try:
                key = storage_keys.normalize(version.storage_key)
                path = storage_keys.resolve(key, data_dir)
            except UnsafeStorageKey as exc:
                skipped.append({"version_id": version.id,
                                "reason": f"unsafe_storage_key: {exc}"})
                continue
            if not path.exists():
                # Recorded but absent: report it rather than producing an
                # archive that silently lacks the object.
                skipped.append({"version_id": version.id,
                                "storage_key": key,
                                "reason": "ciphertext_missing_on_disk"})
                continue
            raw = path.read_bytes()
            entries.append(BackupEntry(
                storage_key=key,
                document_id=document.id,
                version_id=version.id,
                version_no=version.version_no,
                operation=version.operation,
                sha256_ciphertext=hashlib.sha256(raw).hexdigest(),
                sha256_plaintext=version.sha256_plaintext,
                size_bytes=len(raw),
                original_filename=version.original_filename or ""))
    return entries, skipped


def _schema_revision(db) -> str:
    from sqlalchemy import text
    try:
        row = db.execute(text("SELECT version_num FROM alembic_version")).first()
        return row[0] if row else ""
    except Exception:
        return ""


# --------------------------------------------------------------------------
# Create
# --------------------------------------------------------------------------

def create_backup(db, *, workspace_id: str, destination: Path,
                  passphrase: str, data_dir: Path, db_path: Path,
                  db_key: str | None, master_key: bytes,
                  app_version: str = "0.1.0") -> BackupResult:
    """Write an encrypted, verifiable backup to ``destination``.

    ``destination`` must be outside ``data_dir`` (F-DATA-005): a backup stored
    inside the vault it protects is lost with the vault.
    """
    destination = Path(destination)
    data_resolved = Path(data_dir).resolve()

    parent = destination.parent.resolve() if destination.parent.exists() \
        else destination.parent
    try:
        inside = parent == data_resolved or data_resolved in parent.parents
    except Exception:
        inside = False
    if inside:
        raise BackupError(
            "backup.destination_inside_vault",
            "Backup destination must be outside the data directory; a backup "
            "stored inside the vault it protects is lost with the vault.")
    if destination.exists():
        raise BackupError("backup.destination_exists",
                          f"Refusing to overwrite an existing file: {destination}")

    salt = os.urandom(16)
    wrapping_key, mac_key = _derive(passphrase, salt)

    entries, skipped = _collect_entries(db, workspace_id, Path(data_dir))

    import tempfile
    with tempfile.TemporaryDirectory(prefix="scaner-backup-") as tmp:
        snapshot = Path(tmp) / "scaner.db"
        snapshot_database(Path(db_path), snapshot, db_key)
        snapshot_bytes = snapshot.read_bytes()

        manifest = {
            "format": BACKUP_FORMAT,
            "created_at": datetime.now(UTC).isoformat(),
            "workspace_id": workspace_id,
            "app_version": app_version,
            "schema_revision": _schema_revision(db),
            "database": {
                "member": DB_MEMBER,
                "sha256": hashlib.sha256(snapshot_bytes).hexdigest(),
                "size_bytes": len(snapshot_bytes),
                "encrypted": bool(db_key),
            },
            "entry_count": len(entries),
            "entries": [e.as_dict() for e in entries],
            "skipped": skipped,
        }
        manifest_bytes = json.dumps(manifest, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8")
        signature = hmac.new(mac_key, manifest_bytes, hashlib.sha256).hexdigest()

        import base64
        recovery = {
            "format": BACKUP_FORMAT,
            "kdf": {"algorithm": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R,
                    "p": SCRYPT_P, "dklen": 64,
                    "salt": base64.b64encode(salt).decode()},
            "master_key": _wrap(wrapping_key, master_key),
            "db_key": (_wrap(wrapping_key, db_key.encode("utf-8"))
                       if db_key else None),
            "note": ("Key material is wrapped with AES-256-GCM under a key "
                     "derived from the recovery passphrase. No plaintext key "
                     "is stored. Recovery does not require the original "
                     "Windows account or its DPAPI state."),
        }

        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST_NAME, manifest_bytes)
            archive.writestr(SIGNATURE_NAME, signature)
            archive.writestr(RECOVERY_NAME, json.dumps(recovery, indent=2))
            archive.writestr(DB_MEMBER, snapshot_bytes)
            for entry in entries:
                path = storage_keys.resolve(entry.storage_key, Path(data_dir))
                archive.write(path, storage_keys.archive_name(
                    entry.storage_key, VAULT_PREFIX))

    raw = destination.read_bytes()
    return BackupResult(path=destination, entries=len(entries),
                        archive_sha256=hashlib.sha256(raw).hexdigest(),
                        bytes_written=len(raw), manifest=manifest,
                        skipped=skipped)


# --------------------------------------------------------------------------
# Verify
# --------------------------------------------------------------------------

def verify_backup(archive_path: Path, *, passphrase: str | None = None,
                  db=None, workspace_id: str | None = None) -> dict:
    """Verify an archive against its manifest, and the manifest against the DB.

    Unlike the previous implementation this recomputes hashes over the bytes
    actually present. A corrupted or substituted entry fails.
    """
    archive_path = Path(archive_path)
    if not archive_path.exists():
        raise BackupError("backup.not_found", f"No archive at {archive_path}")

    problems: list[dict] = []      # integrity: the archive is wrong
    incomplete: list[dict] = []    # coverage: the archive is intact but partial
    checked = 0

    try:
        archive = zipfile.ZipFile(archive_path)
    except zipfile.BadZipFile as exc:
        raise BackupError("backup.corrupt_archive",
                          f"Archive is not a readable zip file: {exc}") from exc

    with archive:
        names = set(archive.namelist())
        if MANIFEST_NAME not in names:
            raise BackupError("backup.manifest_missing",
                              "Archive has no manifest")
        manifest_bytes = archive.read(MANIFEST_NAME)
        try:
            manifest = json.loads(manifest_bytes)
        except json.JSONDecodeError as exc:
            raise BackupError("backup.manifest_unreadable",
                              f"Manifest is not valid JSON: {exc}") from exc

        # --- manifest authenticity -------------------------------------
        manifest_authenticated = False
        if passphrase:
            recovery = json.loads(archive.read(RECOVERY_NAME)) \
                if RECOVERY_NAME in names else None
            if recovery is None:
                problems.append({"kind": "recovery_missing",
                                 "detail": "No recovery block to derive the "
                                           "manifest key from"})
            else:
                import base64
                salt = base64.b64decode(recovery["kdf"]["salt"])
                _, mac_key = _derive(passphrase, salt)
                expected = hmac.new(mac_key, manifest_bytes,
                                    hashlib.sha256).hexdigest()
                actual = archive.read(SIGNATURE_NAME).decode().strip() \
                    if SIGNATURE_NAME in names else ""
                manifest_authenticated = hmac.compare_digest(expected, actual)
                if not manifest_authenticated:
                    problems.append({
                        "kind": "manifest_signature_invalid",
                        "detail": "The manifest does not authenticate under "
                                  "this passphrase: it was modified, or the "
                                  "passphrase is wrong."})

        # --- database snapshot ------------------------------------------
        database = manifest.get("database") or {}
        db_member = database.get("member", DB_MEMBER)
        if db_member not in names:
            problems.append({"kind": "database_missing", "member": db_member,
                             "detail": "Archive contains no database snapshot; "
                                       "it cannot restore a workspace."})
        else:
            digest = hashlib.sha256(archive.read(db_member)).hexdigest()
            if digest != database.get("sha256"):
                problems.append({"kind": "database_hash_mismatch",
                                 "member": db_member})

        # --- vault entries ----------------------------------------------
        entries = manifest.get("entries", [])
        listed_members = set()
        for entry in entries:
            try:
                key = storage_keys.normalize(entry["storage_key"])
            except (UnsafeStorageKey, KeyError) as exc:
                problems.append({"kind": "unsafe_storage_key",
                                 "detail": str(exc), "entry": entry})
                continue
            member = storage_keys.archive_name(key, VAULT_PREFIX)
            listed_members.add(member)
            if member not in names:
                problems.append({"kind": "entry_missing", "storage_key": key})
                continue
            info = archive.getinfo(member)
            if info.file_size > MAX_ENTRY_BYTES:
                problems.append({"kind": "entry_too_large", "storage_key": key,
                                 "size_bytes": info.file_size})
                continue
            payload = archive.read(member)
            checked += 1
            if hashlib.sha256(payload).hexdigest() != entry.get("sha256_ciphertext"):
                problems.append({"kind": "ciphertext_hash_mismatch",
                                 "storage_key": key})
            if len(payload) != entry.get("size_bytes"):
                problems.append({"kind": "size_mismatch", "storage_key": key})

        # Members under vault/ that the manifest does not account for.
        for name in names:
            if name.startswith(VAULT_PREFIX + "/") and name not in listed_members:
                problems.append({"kind": "unexpected_member", "member": name})
            if name.startswith("/") or ".." in name.replace("\\", "/").split("/"):
                problems.append({"kind": "unsafe_member", "member": name})

        # --- manifest against the database -------------------------------
        database_cross_checked = False
        if db is not None and workspace_id:
            from sqlalchemy import select

            from scaner.db.models import Document, DocumentVersion
            recorded = {}
            for document in db.scalars(select(Document).where(
                    Document.workspace_id == workspace_id)).all():
                for version in db.scalars(select(DocumentVersion).where(
                        DocumentVersion.document_id == document.id)).all():
                    if version.storage_key:
                        try:
                            recorded[storage_keys.normalize(
                                version.storage_key)] = version
                        except UnsafeStorageKey:
                            continue
            database_cross_checked = True
            by_key = {}
            for entry in entries:
                try:
                    by_key[storage_keys.normalize(entry["storage_key"])] = entry
                except (UnsafeStorageKey, KeyError):
                    continue
            skipped_keys = {s.get("storage_key") for s in
                            manifest.get("skipped", [])}
            for key, version in recorded.items():
                entry = by_key.get(key)
                if entry is None:
                    # Not an integrity failure: the archive is intact, but it
                    # does not represent this record. Usually the ciphertext
                    # was already missing from disk when the backup was taken.
                    incomplete.append({
                        "kind": "database_entry_not_in_backup",
                        "storage_key": key,
                        "known_at_backup_time": key in skipped_keys})
                elif entry.get("sha256_plaintext") != version.sha256_plaintext:
                    problems.append({"kind": "plaintext_hash_mismatch",
                                     "storage_key": key})

    return {
        "archive": str(archive_path),
        "format": manifest.get("format", ""),
        "created_at": manifest.get("created_at", ""),
        "schema_revision": manifest.get("schema_revision", ""),
        "app_version": manifest.get("app_version", ""),
        "entries": len(manifest.get("entries", [])),
        "entries_hashed": checked,
        "manifest_authenticated": manifest_authenticated,
        "database_cross_checked": database_cross_checked,
        # Two distinct claims, deliberately not conflated:
        #   verified  -- the archive is authentic and internally consistent
        #   complete  -- it represents every record the database holds
        # A restore requires the first; the second is reported so an operator
        # is never told "verified" about a backup that silently omits data.
        "problems": problems,
        "verified": not problems,
        "incomplete_entries": incomplete,
        "complete": not incomplete,
        "skipped_at_backup": manifest.get("skipped", []),
        "primary_workspace_modified": False,
    }


# --------------------------------------------------------------------------
# Inspect
# --------------------------------------------------------------------------

def inspect_backup(archive_path: Path) -> dict:
    """Summarise an archive without extracting anything.

    This is the "inspect contents" step of the restore workflow: the owner can
    see what a backup holds before deciding to restore it.
    """
    archive_path = Path(archive_path)
    if not archive_path.exists():
        raise BackupError("backup.not_found", f"No archive at {archive_path}")
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read(MANIFEST_NAME)) \
            if MANIFEST_NAME in names else {}
        total = sum(archive.getinfo(n).file_size for n in names)
    entries = manifest.get("entries", [])
    return {
        "archive": str(archive_path),
        "format": manifest.get("format", ""),
        "created_at": manifest.get("created_at", ""),
        "workspace_id": manifest.get("workspace_id", ""),
        "app_version": manifest.get("app_version", ""),
        "schema_revision": manifest.get("schema_revision", ""),
        "entry_count": len(entries),
        "documents": len({e.get("document_id") for e in entries}),
        "database_included": (manifest.get("database") or {}).get("member")
        in names,
        "database_encrypted": (manifest.get("database") or {}).get("encrypted"),
        "recovery_block_present": RECOVERY_NAME in names,
        "signed": SIGNATURE_NAME in names,
        "uncompressed_bytes": total,
        "skipped_at_backup": manifest.get("skipped", []),
    }


# --------------------------------------------------------------------------
# Restore
# --------------------------------------------------------------------------

def recover_keys(archive_path: Path, passphrase: str) -> dict:
    """Unwrap the key material from an archive's recovery block.

    This is the path that does not depend on the original Windows account:
    given the passphrase, the keys come out of the archive itself.
    """
    with zipfile.ZipFile(Path(archive_path)) as archive:
        if RECOVERY_NAME not in archive.namelist():
            raise BackupError("backup.recovery_missing",
                              "Archive carries no recovery block")
        recovery = json.loads(archive.read(RECOVERY_NAME))
    import base64
    salt = base64.b64decode(recovery["kdf"]["salt"])
    wrapping_key, _ = _derive(passphrase, salt)
    try:
        master_key = _unwrap(wrapping_key, recovery["master_key"])
        db_key = _unwrap(wrapping_key, recovery["db_key"]).decode("utf-8") \
            if recovery.get("db_key") else None
    except Exception as exc:
        raise BackupError(
            "backup.recovery_failed",
            "Could not unwrap key material: the recovery passphrase is "
            "incorrect, or the recovery block was modified.") from exc
    return {"master_key": master_key, "db_key": db_key}


#: Tables whose rows are live credentials rather than owner records. A restore
#: copies them like everything else, so a session cookie or integration token
#: captured before the backup would authenticate against the restored copy --
#: found by the REC-03 section 4 recovery drill, step 9. They are cleared in
#: the restored database only. Nothing in the active workspace is touched, and
#: no document, profile, mapping, case or audit record is affected.
REVOKED_ON_RESTORE = ("sessions", "integration_tokens", "pending_fills")


def _revoke_restored_credentials(db_path: Path, db_key: str | None) -> dict:
    """Clear live credentials from a RESTORED database.

    Returns what was actually deleted per table, so the caller can report
    measured numbers instead of an assumption. A table that does not exist in
    the restored schema is reported as ``None`` rather than silently ignored.
    """
    if not db_path.exists():
        return {"applied": False, "reason": "no database in the archive"}

    from scaner.db import sqlcipher as cipher

    deleted: dict[str, int | None] = {}
    try:
        connection = cipher.connect(str(db_path), db_key)
    except Exception as exc:                                   # noqa: BLE001
        # Fail loudly: leaving usable sessions behind is a security result,
        # not a cosmetic one.
        raise BackupError(
            "restore.credential_revocation_failed",
            "The restored database could not be opened to revoke sessions "
            f"and integration tokens: {cipher.scrub(exc, db_key)}") from None
    try:
        for table in REVOKED_ON_RESTORE:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,)).fetchone()
            if not exists:
                deleted[table] = None
                continue
            cursor = connection.execute(f"DELETE FROM {table}")
            deleted[table] = cursor.rowcount
        connection.commit()
    finally:
        connection.close()

    return {"applied": True, "deleted": deleted,
            "note": "Restored sessions, integration tokens and pending fills "
                    "were cleared. Everyone must authenticate again and every "
                    "integration must be re-authorised against the restored "
                    "workspace."}


def restore_backup(archive_path: Path, *, target_dir: Path, passphrase: str,
                   active_data_dir: Path, confirm: bool = False) -> dict:
    """Restore into an isolated directory. Never touches the active workspace.

    The caller must pass ``confirm=True``; the preview path returns what
    *would* happen without writing anything.
    """
    archive_path = Path(archive_path)
    target = Path(target_dir)
    active = Path(active_data_dir).resolve()

    resolved_target = target.resolve() if target.exists() else \
        (target.parent.resolve() / target.name if target.parent.exists() else target)
    if resolved_target == active or active in getattr(resolved_target, "parents", []):
        raise BackupError(
            "restore.target_is_active_workspace",
            "Refusing to restore into the active workspace. Choose an empty "
            "directory outside the current data directory.")
    if target.exists() and any(target.iterdir()):
        raise BackupError(
            "restore.target_not_empty",
            f"Restore target must be empty: {target}")

    # Integrity first: never unpack an archive that does not verify.
    report = verify_backup(archive_path, passphrase=passphrase)
    if not report["verified"]:
        raise BackupError(
            "restore.verification_failed",
            "Archive failed verification; nothing was restored. "
            f"Problems: {json.dumps(report['problems'][:5])}")
    if not report["manifest_authenticated"]:
        raise BackupError(
            "restore.manifest_not_authenticated",
            "The manifest did not authenticate under this passphrase; "
            "nothing was restored.")

    keys = recover_keys(archive_path, passphrase)

    plan: list[dict] = []
    with zipfile.ZipFile(archive_path) as archive:
        manifest = json.loads(archive.read(MANIFEST_NAME))
        total = 0
        for entry in manifest.get("entries", []):
            key = storage_keys.normalize(entry["storage_key"])
            member = storage_keys.archive_name(key, VAULT_PREFIX)
            size = archive.getinfo(member).file_size
            total += size
            if total > MAX_TOTAL_BYTES:
                raise BackupError("restore.archive_too_large",
                                  "Archive exceeds the restore size limit")
            plan.append({"storage_key": key, "member": member,
                         "size_bytes": size})

        if not confirm:
            return {"restored": False, "preview": True,
                    "target_dir": str(target),
                    "would_restore_entries": len(plan),
                    "would_restore_bytes": total,
                    "database_included": DB_MEMBER in archive.namelist(),
                    "verification": report,
                    "note": "Preview only. Nothing was written. Pass "
                            "confirm=true to restore."}

        target.mkdir(parents=True, exist_ok=True)
        # Database first, so a failure leaves an obviously incomplete target.
        if DB_MEMBER in archive.namelist():
            db_target = target / "scaner.db"
            db_target.write_bytes(archive.read(DB_MEMBER))

        written = 0
        for item in plan:
            # resolve() re-validates containment, so a crafted member name
            # cannot escape the restore directory ("zip slip").
            out = storage_keys.resolve(item["storage_key"], target)
            out.parent.mkdir(parents=True, exist_ok=True)
            payload = archive.read(item["member"])
            out.write_bytes(payload)
            written += len(payload)

    revoked = _revoke_restored_credentials(target / "scaner.db",
                                           keys.get("db_key"))

    return {
        "restored": True,
        "target_dir": str(target),
        "entries_restored": len(plan),
        "bytes_restored": written,
        "database_restored": (target / "scaner.db").exists(),
        "db_key_recovered": keys["db_key"] is not None,
        "credentials_revoked": revoked,
        "verification": report,
        "active_workspace_modified": False,
        "next_steps": [
            f"Set SCANER_DATA_DIR={target}",
            "Supply the recovered database key as SCANER_DB_KEY",
            "Supply the recovered master key as SCANER_MASTER_KEY_B64",
            "Start the application and authenticate to validate the restore",
        ],
    }
