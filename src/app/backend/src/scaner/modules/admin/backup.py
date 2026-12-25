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
#: Per-object descriptive metadata, encrypted (REC-04 carryover: manifest
#: metadata exposure). Format 2 archives carried original filenames and
#: plaintext hashes in the cleartext manifest, so anyone holding the file --
#: without the passphrase -- could read every document's filename and confirm
#: whether a known document was inside it. From format 3 the cleartext
#: manifest carries only what integrity checking needs (opaque UUID storage
#: keys, ciphertext hashes, sizes) and everything descriptive moves here.
METADATA_NAME = "metadata.enc"
DB_MEMBER = "db/scaner.db"
VAULT_PREFIX = "vault"

BACKUP_FORMAT = "scaner-backup/3"
#: Format 2 archives are still readable, so an owner's existing backups do not
#: become unrestorable. Their metadata exposure is reported by verify_backup.
LEGACY_FORMATS = ("scaner-backup/2",)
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

    def member(self) -> str:
        """The name this object is stored under inside the archive.

        Deliberately opaque. The canonical storage key is
        ``vault/<document uuid>/<version uuid>.enc``, so using it as the
        member name would publish a document identifier in the archive's file
        listing and in the cleartext manifest -- which is how the first
        version of this change was caught still leaking ids. The real key is
        in the sealed metadata, and only a restore needs it.
        """
        return (f"{VAULT_PREFIX}/"
                f"{hashlib.sha256(self.storage_key.encode()).hexdigest()}")

    def public(self) -> dict:
        """The part an integrity check needs and a thief learns nothing from.

        An opaque member name, a hash over ciphertext and a size. No
        filename, no plaintext hash, no document or version identifier.
        """
        return {"member": self.member(),
                "sha256_ciphertext": self.sha256_ciphertext,
                "size_bytes": self.size_bytes}

    def protected(self) -> dict:
        """Descriptive metadata. Encrypted under the recovery passphrase."""
        return {"member": self.member(),
                "storage_key": self.storage_key,
                "document_id": self.document_id,
                "version_id": self.version_id,
                "version_no": self.version_no,
                "operation": self.operation,
                "sha256_plaintext": self.sha256_plaintext,
                "original_filename": self.original_filename}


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

        # Descriptive metadata is sealed, not published (REC-04 carryover).
        protected_bytes = json.dumps(
            {"entries": [e.protected() for e in entries],
             "skipped": skipped},
            sort_keys=True, separators=(",", ":")).encode("utf-8")
        sealed_metadata = _wrap(wrapping_key, protected_bytes)
        sealed_metadata_bytes = json.dumps(
            sealed_metadata, sort_keys=True,
            separators=(",", ":")).encode("utf-8")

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
            # Opaque: storage key, ciphertext hash and size only.
            "entries": [e.public() for e in entries],
            # Counts are public; the reasons and the keys they name are not,
            # because a reason can carry an original filename.
            "skipped_count": len(skipped),
            "metadata": {
                "member": METADATA_NAME,
                "sha256": hashlib.sha256(sealed_metadata_bytes).hexdigest(),
                "note": "Per-object filenames, plaintext hashes and document "
                        "identifiers are AES-256-GCM encrypted under the "
                        "recovery passphrase and are not readable from this "
                        "manifest.",
            },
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
            archive.writestr(METADATA_NAME, sealed_metadata_bytes)
            archive.writestr(RECOVERY_NAME, json.dumps(recovery, indent=2))
            archive.writestr(DB_MEMBER, snapshot_bytes)
            for entry in entries:
                path = storage_keys.resolve(entry.storage_key, Path(data_dir))
                archive.write(path, entry.member())

    raw = destination.read_bytes()
    return BackupResult(path=destination, entries=len(entries),
                        archive_sha256=hashlib.sha256(raw).hexdigest(),
                        bytes_written=len(raw), manifest=manifest,
                        skipped=skipped)


# --------------------------------------------------------------------------
# Verify
# --------------------------------------------------------------------------

def verify_backup(archive_path: Path, *, passphrase: str | None = None,
                  db=None, workspace_id: str | None = None,
                  master_key: bytes | None = None) -> dict:
    """Verify an archive against its manifest, and the manifest against the DB.

    Unlike the previous implementation this recomputes hashes over the bytes
    actually present. A corrupted or substituted entry fails.

    Three depths, reported separately so none is mistaken for another:

    ``verified``
        The archive is authentic and internally consistent: the manifest
        authenticates under the passphrase and every member hashes to the
        value the manifest records.
    ``complete``
        It represents every object the authoritative database records. Needs
        ``db`` and ``workspace_id``.
    ``deep_verified``
        Every recoverable object was actually **decrypted** with the master
        key and its plaintext hashed, and the result matched the hash the
        database records. Needs ``db``, ``workspace_id`` and ``master_key``.
        A hash recorded in a manifest proves only that the manifest and the
        archive agree; this proves the bytes still decrypt to the document.
    """
    archive_path = Path(archive_path)
    if not archive_path.exists():
        raise BackupError("backup.not_found", f"No archive at {archive_path}")

    problems: list[dict] = []      # integrity: the archive is wrong
    incomplete: list[dict] = []    # coverage: the archive is intact but partial
    decrypt_failures: list[dict] = []   # depth: the bytes do not open
    checked = 0
    decrypted_ok = 0
    deep_attempted = False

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

        fmt = manifest.get("format", "")
        legacy_format = fmt in LEGACY_FORMATS
        warnings: list[dict] = []
        if legacy_format:
            warnings.append({
                "kind": "cleartext_metadata",
                "detail": "This archive was written in format 2, whose "
                          "cleartext manifest carries original filenames and "
                          "plaintext hashes. Anyone holding the file can read "
                          "them without the passphrase. Take a fresh backup "
                          "to move the metadata behind the passphrase."})
        elif fmt != BACKUP_FORMAT:
            problems.append({"kind": "unknown_format", "format": fmt})

        # --- manifest authenticity -------------------------------------
        manifest_authenticated = False
        wrapping_key: bytes | None = None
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
                wrapping_key, mac_key = _derive(passphrase, salt)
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
            # Format 3 names an opaque member; format 2 named the storage key
            # and must still verify so existing archives stay restorable.
            if legacy_format:
                try:
                    key = storage_keys.normalize(entry["storage_key"])
                except (UnsafeStorageKey, KeyError) as exc:
                    problems.append({"kind": "unsafe_storage_key",
                                     "detail": str(exc)})
                    continue
                member = storage_keys.archive_name(key, VAULT_PREFIX)
            else:
                member = entry.get("member", "")
                if not member.startswith(VAULT_PREFIX + "/") or \
                        "/" in member[len(VAULT_PREFIX) + 1:]:
                    problems.append({"kind": "unsafe_member",
                                     "member": member})
                    continue
            listed_members.add(member)
            if member not in names:
                problems.append({"kind": "entry_missing", "member": member})
                continue
            info = archive.getinfo(member)
            if info.file_size > MAX_ENTRY_BYTES:
                problems.append({"kind": "entry_too_large", "member": member,
                                 "size_bytes": info.file_size})
                continue
            payload = archive.read(member)
            checked += 1
            if hashlib.sha256(payload).hexdigest() != entry.get("sha256_ciphertext"):
                problems.append({"kind": "ciphertext_hash_mismatch",
                                 "member": member})
            if len(payload) != entry.get("size_bytes"):
                problems.append({"kind": "size_mismatch", "member": member})

        # Members under vault/ that the manifest does not account for.
        for name in names:
            if name.startswith(VAULT_PREFIX + "/") and \
                    name not in listed_members:
                problems.append({"kind": "unexpected_member", "member": name})
            if name.startswith("/") or ".." in name.replace("\\", "/").split("/"):
                problems.append({"kind": "unsafe_member", "member": name})

        # --- protected metadata -----------------------------------------
        # Descriptive detail lives behind the passphrase from format 3 on.
        metadata_protected = not legacy_format and METADATA_NAME in names
        protected: dict[str, dict] = {}
        protected_readable = False
        if legacy_format:
            # Format 2 published everything in the manifest; read it from
            # there so an old archive can still be verified and restored.
            for entry in entries:
                try:
                    protected[storage_keys.normalize(entry["storage_key"])] = entry
                except (UnsafeStorageKey, KeyError):
                    continue
            protected_readable = bool(protected)
        elif METADATA_NAME in names:
            sealed_bytes = archive.read(METADATA_NAME)
            declared = (manifest.get("metadata") or {}).get("sha256")
            if declared and hashlib.sha256(sealed_bytes).hexdigest() != declared:
                problems.append({"kind": "metadata_hash_mismatch",
                                 "member": METADATA_NAME})
            elif wrapping_key is not None:
                try:
                    opened = json.loads(_unwrap(wrapping_key,
                                                json.loads(sealed_bytes)))
                except Exception:                              # noqa: BLE001
                    problems.append({
                        "kind": "metadata_unreadable",
                        "detail": "The sealed metadata did not decrypt under "
                                  "this passphrase: it was modified, or the "
                                  "passphrase is wrong."})
                else:
                    protected_readable = True
                    for entry in opened.get("entries", []):
                        try:
                            protected[storage_keys.normalize(
                                entry["storage_key"])] = entry
                        except (UnsafeStorageKey, KeyError):
                            continue
                    manifest["skipped"] = opened.get("skipped", [])
                    # The sealed set and the public set must describe the same
                    # objects; a mismatch means one of them was edited.
                    public_members = {e.get("member", "") for e in entries}
                    sealed_members = {e.get("member", "")
                                      for e in opened.get("entries", [])}
                    if public_members != sealed_members:
                        problems.append({
                            "kind": "metadata_entry_set_mismatch",
                            "only_public": len(public_members - sealed_members),
                            "only_sealed": len(sealed_members - public_members)})
                    # The sealed key must actually name the member it claims,
                    # or a restore would write an object to the wrong path.
                    for sealed_entry in opened.get("entries", []):
                        try:
                            key = storage_keys.normalize(
                                sealed_entry["storage_key"])
                        except (UnsafeStorageKey, KeyError) as exc:
                            problems.append({"kind": "unsafe_storage_key",
                                             "detail": str(exc)})
                            continue
                        expected = (f"{VAULT_PREFIX}/"
                                    f"{hashlib.sha256(key.encode()).hexdigest()}")
                        if sealed_entry.get("member") != expected:
                            problems.append({
                                "kind": "member_key_mismatch",
                                "member": sealed_entry.get("member", "")})
        else:
            problems.append({"kind": "metadata_missing",
                             "member": METADATA_NAME})

        # --- manifest against the database -------------------------------
        database_cross_checked = False
        if db is not None and workspace_id and not protected_readable:
            # Completeness compares archive objects with database records, and
            # from format 3 the mapping between the two is sealed. Without the
            # passphrase the question cannot be answered, so it is reported as
            # unanswered rather than answered wrongly in either direction.
            warnings.append({
                "kind": "completeness_not_checked",
                "detail": "The archive's object-to-record mapping is sealed; "
                          "supply the recovery passphrase to check whether "
                          "the backup covers every database record."})
        if db is not None and workspace_id and protected_readable:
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
            # Mapping from canonical key to its archive member. In format 3
            # this is only knowable from the sealed metadata, so a
            # database cross-check needs the passphrase.
            by_key = dict(protected)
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
                    continue
                described = protected.get(key)
                if protected_readable and described is not None and \
                        described.get("sha256_plaintext") != \
                        version.sha256_plaintext:
                    problems.append({"kind": "plaintext_hash_mismatch",
                                     "storage_key": key})

            # --- authenticated decryption of every recoverable object ----
            # The checks above compare recorded hash against recorded hash.
            # This one opens the archived ciphertext with the master key,
            # which fails on any tampering because AES-GCM is authenticated,
            # and hashes the plaintext that actually comes out.
            if master_key is not None:
                from scaner.core import crypto

                for key, version in recorded.items():
                    if key not in by_key:
                        continue            # already reported as incomplete
                    member = by_key[key].get(
                        "member", storage_keys.archive_name(key, VAULT_PREFIX))
                    if member not in names:
                        continue            # already reported as missing
                    if not version.encryption_json:
                        decrypt_failures.append({
                            "storage_key": key,
                            "reason": "no encryption payload recorded in the "
                                      "database, so the object cannot be "
                                      "decrypted on recovery"})
                        continue
                    import base64 as _b64
                    try:
                        payload = dict(json.loads(version.encryption_json))
                        payload["ciphertext"] = _b64.b64encode(
                            archive.read(member)).decode()
                        plaintext = crypto.decrypt_bytes(master_key, payload)
                    except Exception as exc:                   # noqa: BLE001
                        decrypt_failures.append({
                            "storage_key": key,
                            "reason": f"authenticated decryption failed: "
                                      f"{type(exc).__name__}"})
                        continue
                    digest = hashlib.sha256(plaintext).hexdigest()
                    if digest != version.sha256_plaintext:
                        decrypt_failures.append({
                            "storage_key": key,
                            "reason": "decrypted plaintext does not match the "
                                      "hash the database records"})
                        continue
                    decrypted_ok += 1
                deep_attempted = True

    return {
        "archive": str(archive_path),
        "format": manifest.get("format", ""),
        "created_at": manifest.get("created_at", ""),
        "schema_revision": manifest.get("schema_revision", ""),
        "app_version": manifest.get("app_version", ""),
        "entries": len(manifest.get("entries", [])),
        "entries_hashed": checked,
        "manifest_authenticated": manifest_authenticated,
        "metadata_protected": metadata_protected,
        "metadata_readable": protected_readable,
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
        #   deep_verified -- every recoverable object was decrypted with the
        #   master key and its plaintext hash matched the database. Reported
        #   as None, not False, when it was not attempted, so "not checked"
        #   can never be read as "checked and fine".
        "deep_attempted": deep_attempted,
        "deep_verified": (not decrypt_failures) if deep_attempted else None,
        "objects_decrypted": decrypted_ok,
        "decrypt_failures": decrypt_failures,
        "warnings": warnings,
        "skipped_at_backup": manifest.get("skipped", []),
        "primary_workspace_modified": False,
    }


# --------------------------------------------------------------------------
# Inspect
# --------------------------------------------------------------------------

def inspect_backup(archive_path: Path, *, passphrase: str | None = None
                   ) -> dict:
    """Summarise an archive without extracting anything.

    This is the "inspect contents" step of the restore workflow: the owner can
    see what a backup holds before deciding to restore it.

    Without a passphrase the summary is deliberately shallow -- counts, format
    and whether the parts are present. Original filenames, document ids and
    plaintext hashes are returned only when the passphrase opens the sealed
    metadata, because somebody holding a stolen archive is exactly who must
    not learn what is in it (REC-04 carryover: manifest metadata exposure).
    """
    archive_path = Path(archive_path)
    if not archive_path.exists():
        raise BackupError("backup.not_found", f"No archive at {archive_path}")
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read(MANIFEST_NAME)) \
            if MANIFEST_NAME in names else {}
        total = sum(archive.getinfo(n).file_size for n in names)
        fmt = manifest.get("format", "")
        legacy = fmt in LEGACY_FORMATS
        entries = manifest.get("entries", [])

        contents: dict | None = None
        if legacy:
            # Already published in the clear; withholding it here would hide
            # the exposure rather than remove it.
            contents = {
                "source": "cleartext manifest (format 2)",
                "documents": len({e.get("document_id") for e in entries}),
                "objects": [{"original_filename": e.get("original_filename", ""),
                             "version_no": e.get("version_no"),
                             "operation": e.get("operation", "")}
                            for e in entries],
            }
        elif passphrase and METADATA_NAME in names and RECOVERY_NAME in names:
            import base64
            recovery = json.loads(archive.read(RECOVERY_NAME))
            wrapping_key, _ = _derive(
                passphrase, base64.b64decode(recovery["kdf"]["salt"]))
            try:
                opened = json.loads(_unwrap(
                    wrapping_key, json.loads(archive.read(METADATA_NAME))))
            except Exception as exc:                           # noqa: BLE001
                raise BackupError(
                    "backup.metadata_unreadable",
                    "Could not open the sealed metadata: the passphrase is "
                    "incorrect, or the archive was modified.") from None
            sealed_entries = opened.get("entries", [])
            contents = {
                "source": "sealed metadata (format 3)",
                "documents": len({e.get("document_id")
                                  for e in sealed_entries}),
                "objects": [{"original_filename": e.get("original_filename", ""),
                             "version_no": e.get("version_no"),
                             "operation": e.get("operation", "")}
                            for e in sealed_entries],
                "skipped_at_backup": opened.get("skipped", []),
            }

    return {
        "archive": str(archive_path),
        "format": fmt,
        "created_at": manifest.get("created_at", ""),
        "workspace_id": manifest.get("workspace_id", ""),
        "app_version": manifest.get("app_version", ""),
        "schema_revision": manifest.get("schema_revision", ""),
        "entry_count": len(entries),
        "database_included": (manifest.get("database") or {}).get("member")
        in names,
        "database_encrypted": (manifest.get("database") or {}).get("encrypted"),
        "recovery_block_present": RECOVERY_NAME in names,
        "metadata_sealed": (not legacy) and METADATA_NAME in names,
        "signed": SIGNATURE_NAME in names,
        "uncompressed_bytes": total,
        "skipped_count": manifest.get("skipped_count",
                                      len(manifest.get("skipped", []))),
        # Present only when the passphrase opened it, or when the archive
        # published it in the clear.
        "contents": contents,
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
#:
#: REC-04 carryover widened this from three tables to six. REC-03 cleared only
#: the credentials its own drill replayed; sharing grants, collection requests
#: and mobile pairings are bearer tokens too, and each would have survived a
#: restore and kept working against the restored copy.
#:
#: ``user_mfa`` is deliberately NOT here. Clearing it would un-enrol every
#: second factor and turn a restore into an MFA bypass, which is the opposite
#: of the intent.
REVOKED_ON_RESTORE = (
    "sessions",             # browser sessions (cookie + CSRF pair)
    "integration_tokens",   # extension / native host / companion scoped tokens
    "pending_fills",        # short-lived autofill confirmation bindings
    "share_grants",         # outbound sharing links
    "collection_requests",  # inbound document collection links
    "mobile_pairings",      # phone pairing tokens
)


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
            "tables": list(REVOKED_ON_RESTORE),
            "note": "Restored sessions, integration tokens, pending autofill "
                    "confirmations, sharing grants, collection requests and "
                    "mobile pairings were cleared. Everyone must authenticate "
                    "again and every integration, share and pairing must be "
                    "re-authorised against the restored workspace. MFA "
                    "enrolment is deliberately preserved."}


def restore_backup(archive_path: Path, *, target_dir: Path, passphrase: str,
                   active_data_dir: Path, confirm: bool = False,
                   db=None, workspace_id: str | None = None,
                   master_key: bytes | None = None,
                   allow_incomplete: bool = False) -> dict:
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
    report = verify_backup(archive_path, passphrase=passphrase, db=db,
                           workspace_id=workspace_id, master_key=master_key)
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
    # REC-04 carryover: an archive that is intact but does not hold every
    # object the database records is an INCOMPLETE backup, and confirming it
    # restores a workspace with silently missing documents. REC-03 checked
    # only ``verified`` here, so such an archive restored without a word.
    # Completeness can only be judged against the authoritative database, so
    # it is enforced whenever one was supplied, and its absence is reported.
    if report["database_cross_checked"] and not report["complete"] \
            and not allow_incomplete:
        raise BackupError(
            "restore.archive_incomplete",
            "This archive is intact but does not contain every object the "
            f"database records ({len(report['incomplete_entries'])} missing). "
            "Restoring it would produce a workspace with missing documents. "
            "Nothing was restored. Re-take the backup, or restore explicitly "
            "with allow_incomplete after reviewing what is absent.")
    if report["deep_attempted"] and not report["deep_verified"]:
        raise BackupError(
            "restore.objects_do_not_decrypt",
            f"{len(report['decrypt_failures'])} archived object(s) did not "
            "decrypt to the plaintext the database records, so the restored "
            "workspace would not be readable. Nothing was restored.")

    keys = recover_keys(archive_path, passphrase)

    plan: list[dict] = []
    with zipfile.ZipFile(archive_path) as archive:
        manifest = json.loads(archive.read(MANIFEST_NAME))
        names = set(archive.namelist())
        legacy = manifest.get("format", "") in LEGACY_FORMATS

        if legacy:
            described = manifest.get("entries", [])
        else:
            # Where each object belongs is sealed, so the passphrase that
            # already authenticated the manifest also supplies the layout.
            import base64 as _b64
            recovery = json.loads(archive.read(RECOVERY_NAME))
            wrapping_key, _ = _derive(
                passphrase, _b64.b64decode(recovery["kdf"]["salt"]))
            described = json.loads(_unwrap(
                wrapping_key,
                json.loads(archive.read(METADATA_NAME)))).get("entries", [])

        total = 0
        for entry in described:
            key = storage_keys.normalize(entry["storage_key"])
            member = entry.get("member") if not legacy else \
                storage_keys.archive_name(key, VAULT_PREFIX)
            if member not in names:
                raise BackupError(
                    "restore.member_missing",
                    "The archive is missing an object its metadata names; "
                    "nothing was restored.")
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
                    "database_included": DB_MEMBER in names,
                    "verification": report,
                    "complete": report["complete"],
                    "deep_verified": report["deep_verified"],
                    "note": "Preview only. Nothing was written. Pass "
                            "confirm=true to restore."}

        target.mkdir(parents=True, exist_ok=True)
        # Database first, so a failure leaves an obviously incomplete target.
        if DB_MEMBER in names:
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
