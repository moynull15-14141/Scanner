import hashlib
import io
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import Image
from pypdf import PdfReader
from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession

from scaner.core.config import settings
from scaner.core.crypto import decrypt_bytes, encrypt_bytes, get_master_key
from scaner.core import storage_keys
from scaner.core.errors import ApiError
from scaner.db.models import Document, DocumentVersion, RetentionEvent
from scaner.modules.identity_access.service import audit

MAX_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 50_000_000
MAX_PAGES = 200
TEMP_TTL_HOURS = 24

MAGIC = [(b"\xff\xd8\xff", "image/jpeg", ".jpg"),
         (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
         (b"%PDF-", "application/pdf", ".pdf"),
         (b"PK\x03\x04", "application/zip", ".zip")]


def validate_upload(data: bytes, filename: str) -> dict:
    if not data:
        raise ApiError(422, "document.empty_file", "File is empty")
    if len(data) > MAX_BYTES:
        raise ApiError(413, "document.too_large", "File exceeds 25 MB limit")
    detected = next(((m, e) for magic, m, e in MAGIC if data.startswith(magic)), None)
    if detected is None:
        raise ApiError(415, "document.unsupported_type",
                       "Only JPEG, PNG, PDF and ZIP package files are supported")
    mime, _ext = detected
    meta = {"mime_type": mime, "page_count": None, "width": None, "height": None}
    if mime.startswith("image/"):
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
            with Image.open(io.BytesIO(data)) as img:
                meta["width"], meta["height"] = img.size
        except Exception:
            raise ApiError(422, "document.invalid_image",
                           "Image file is corrupt or unreadable") from None
        if meta["width"] * meta["height"] > MAX_PIXELS:
            raise ApiError(413, "document.image_too_large",
                           "Image exceeds 50 megapixel limit")
    elif mime == "application/zip":
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                if len(infos) > 200:
                    raise ApiError(422, "document.zip_too_many_entries",
                                   "ZIP has too many entries")
                total = sum(i.file_size for i in infos)
                if total > 100 * 1024 * 1024:
                    raise ApiError(413, "document.zip_bomb",
                                   "ZIP uncompressed size exceeds limit")
                for info in infos:
                    name = info.filename.replace("\\", "/")
                    if name.startswith("/") or ".." in name.split("/"):
                        raise ApiError(422, "document.zip_traversal",
                                       "ZIP contains unsafe paths")
        except ApiError:
            raise
        except Exception:
            raise ApiError(422, "document.invalid_zip",
                           "ZIP file is corrupt") from None
    else:
        try:
            reader = PdfReader(io.BytesIO(data))
            # Protected PDFs are stored encrypted; operations require an
            # explicitly supplied authorized password (PH-08.02).
            meta["page_count"] = len(reader.pages) if not reader.is_encrypted else None
        except ApiError:
            raise
        except Exception:
            raise ApiError(422, "document.invalid_pdf",
                           "PDF file is corrupt or unreadable") from None
        if meta["page_count"] is not None and meta["page_count"] > MAX_PAGES:
            raise ApiError(413, "document.pdf_too_many_pages",
                           "PDF exceeds 200 page limit")
    return meta


def _storage_path(document: Document, version: DocumentVersion) -> Path:
    area_dir = "quick-tools" if document.storage_area == "temporary" else "vault"
    return (Path(settings.data_dir) / area_dir / document.workspace_id /
            document.id / f"{version.id}.enc")


def _store_encrypted(document: Document, version: DocumentVersion, data: bytes) -> None:
    payload = encrypt_bytes(get_master_key(settings), data)
    ciphertext = payload.pop("ciphertext")
    version.encryption_json = json.dumps(payload)
    path = _storage_path(document, version)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(__import__("base64").b64decode(ciphertext))
    # Canonical POSIX key (F-DATA-007): a vault written on Windows must
    # verify and restore on POSIX, and vice versa.
    version.storage_key = storage_keys.from_path(path, settings.data_dir)


def read_version_bytes(document: Document, version: DocumentVersion) -> bytes:
    if not version.encryption_json:
        raise ApiError(410, "document.content_deleted", "Document content was deleted")
    payload = json.loads(version.encryption_json)
    path = storage_keys.resolve(version.storage_key, settings.data_dir)
    if not path.exists():
        raise ApiError(410, "document.content_missing", "Stored content is missing")
    import base64
    payload["ciphertext"] = base64.b64encode(path.read_bytes()).decode()
    return decrypt_bytes(get_master_key(settings), payload)


def create_document(db: DbSession, *, workspace_id: str, user_id: str,
                    data: bytes, filename: str, title: str | None,
                    document_type: str, storage_area: str,
                    retention_class: str, metadata_json: str = "{}") -> Document:
    if storage_area not in ("persistent", "temporary"):
        raise ApiError(422, "document.invalid_storage_area", "Invalid storage area")
    meta = validate_upload(data, filename)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)[:200]
    document = Document(
        workspace_id=workspace_id,
        title=(title or Path(safe_name).stem or "Untitled")[:300],
        document_type=document_type or "generic", storage_area=storage_area,
        retention_class=retention_class or "standard",
        expires_at=(datetime.now(UTC) + timedelta(hours=TEMP_TTL_HOURS)
                    if storage_area == "temporary" else None),
        created_by=user_id, metadata_json=metadata_json)
    db.add(document)
    db.flush()
    version = DocumentVersion(
        document_id=document.id, version_no=1, operation="original",
        storage_key="", sha256_plaintext=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data), original_filename=safe_name, created_by=user_id,
        **meta)
    db.add(version)
    db.flush()
    _store_encrypted(document, version, data)
    document.current_version_id = version.id
    audit(db, "document.uploaded", workspace_id, user_id, "document", document.id)
    db.commit()
    return document


def add_derivative_version(db: DbSession, document: Document, *, user_id: str,
                           data: bytes, filename: str, operation: str) -> DocumentVersion:
    """Derivative-version interface: originals stay immutable."""
    meta = validate_upload(data, filename)
    latest = db.scalar(select(DocumentVersion)
                       .where(DocumentVersion.document_id == document.id)
                       .order_by(DocumentVersion.version_no.desc()).limit(1))
    version = DocumentVersion(
        document_id=document.id, version_no=(latest.version_no + 1 if latest else 1),
        operation=operation or "derivative",
        derived_from_version_id=latest.id if latest else None,
        storage_key="", sha256_plaintext=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        original_filename=re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)[:200],
        created_by=user_id, **meta)
    db.add(version)
    db.flush()
    _store_encrypted(document, version, data)
    document.current_version_id = version.id
    audit(db, "document.derivative_added", document.workspace_id, user_id,
          "document", document.id)
    db.commit()
    return version


def get_scoped(db: DbSession, document_id: str, workspace_id: str) -> Document:
    document = db.get(Document, document_id)
    if document is None or document.workspace_id != workspace_id \
            or document.status == "deleted":
        raise ApiError(404, "document.not_found", "Document not found")
    if document.storage_area == "temporary" and document.expires_at is not None:
        expires = document.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= datetime.now(UTC):
            _shred(db, document, actor=None, action="temporary_expired")
            db.commit()
            raise ApiError(404, "document.not_found", "Document not found")
    return document


def current_version(db: DbSession, document: Document) -> DocumentVersion:
    version = db.get(DocumentVersion, document.current_version_id)
    if version is None:
        raise ApiError(404, "document.version_not_found", "Document version not found")
    return version


def cleanup_expired_temporary(db: DbSession) -> int:
    now = datetime.now(UTC)
    docs = db.scalars(select(Document).where(
        Document.storage_area == "temporary", Document.status == "active",
        Document.expires_at.is_not(None))).all()
    count = 0
    for doc in docs:
        expires = doc.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= now:
            _shred(db, doc, actor=None, action="temporary_expired")
            count += 1
    if count:
        db.commit()
    return count


def _shred(db: DbSession, document: Document, actor, action: str) -> None:
    """Crypto-shredding: delete encrypted files and wrapped keys."""
    versions = db.scalars(select(DocumentVersion)
                          .where(DocumentVersion.document_id == document.id)).all()
    for version in versions:
        try:
            path = storage_keys.resolve(version.storage_key, settings.data_dir)
        except storage_keys.UnsafeStorageKey:
            # An unusable key cannot name a file to delete; the wrapped key is
            # still destroyed below, which is what makes the content
            # unrecoverable.
            version.encryption_json = None
            continue
        if path.exists():
            path.unlink()
        version.encryption_json = None
    document.status = "deleted"
    document.deleted_at = datetime.now(UTC)
    db.add(RetentionEvent(document_id=document.id, action=action, actor_user_id=actor))
    audit(db, f"document.{action}", document.workspace_id, actor,
          "document", document.id)


def delete_document(db: DbSession, document: Document, user_id: str) -> None:
    if document.legal_hold:
        raise ApiError(409, "document.legal_hold",
                       "Document is under legal hold and cannot be deleted")
    _shred(db, document, actor=user_id, action="deleted")
    db.commit()


def list_documents(db: DbSession, workspace_id: str, search: str = "",
                   document_type: str = "", storage_area: str = ""):
    cleanup_expired_temporary(db)
    query = select(Document).where(Document.workspace_id == workspace_id,
                                   Document.status == "active")
    if search:
        query = query.where(or_(Document.title.ilike(f"%{search}%"),
                                Document.document_type.ilike(f"%{search}%")))
    if document_type:
        query = query.where(Document.document_type == document_type)
    if storage_area:
        query = query.where(Document.storage_area == storage_area)
    return db.scalars(query.order_by(Document.created_at.desc())).all()


def serialize(db: DbSession, document: Document) -> dict:
    version = db.get(DocumentVersion, document.current_version_id)
    return {
        "id": document.id, "title": document.title,
        "document_type": document.document_type,
        "storage_area": document.storage_area, "status": document.status,
        "retention_class": document.retention_class,
        "legal_hold": document.legal_hold,
        "metadata": json.loads(document.metadata_json or "{}"),
        "expires_at": document.expires_at.isoformat() if document.expires_at else None,
        "created_at": document.created_at.isoformat() if document.created_at else None,
        "current_version": None if version is None else {
            "id": version.id, "version_no": version.version_no,
            "operation": version.operation, "mime_type": version.mime_type,
            "size_bytes": version.size_bytes, "page_count": version.page_count,
            "width": version.width, "height": version.height,
            "sha256": version.sha256_plaintext,
            "original_filename": version.original_filename,
        },
    }
