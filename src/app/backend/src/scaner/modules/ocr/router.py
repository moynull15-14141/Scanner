import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core import storage_keys
from scaner.core.config import settings
from scaner.core.crypto import decrypt_bytes, encrypt_bytes, get_master_key
from scaner.core.errors import ApiError
from scaner.db.models import DocumentVersion, Job, OcrResult
from scaner.db.session import get_db
from scaner.modules.admin.workspace_settings import read_settings
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.ocr import engine

router = APIRouter(prefix="/api/v1/ocr", tags=["ocr"])


class OcrJobBody(BaseModel):
    document_id: str
    version_id: str = ""
    #: Omitted means "use the workspace's configured OCR language". Before
    #: REC-08 the workspace setting existed, was editable and was read by
    #: nothing: every job defaulted to ben+eng whatever the setting said.
    language: str | None = None


class TranscriptionBody(BaseModel):
    text: str


def _source_bytes(db, document_id, workspace_id, version_id=""):
    document = doc_service.get_scoped(db, document_id, workspace_id)
    if version_id:
        version = db.get(DocumentVersion, version_id)
        if version is None or version.document_id != document.id:
            raise ApiError(404, "ocr.version_not_found",
                           "Selected version not found for this document")
    else:
        version = doc_service.current_version(db, document)
    if not version.mime_type.startswith("image/"):
        raise ApiError(422, "ocr.image_required",
                       "OCR source must be an image version; import PDF pages first")
    return document, version, doc_service.read_version_bytes(document, version)


def _store_encrypted(workspace_id: str, name: str, plaintext: bytes):
    payload = encrypt_bytes(get_master_key(settings), plaintext)
    ciphertext = base64.b64decode(payload.pop("ciphertext"))
    key = storage_keys.normalize(f"ocr/{workspace_id}/{name}.enc")
    path = storage_keys.resolve(key, settings.data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ciphertext)
    return key, json.dumps(payload)


def _read_encrypted(storage_key: str, encryption_json: str) -> bytes:
    payload = json.loads(encryption_json)
    path = storage_keys.resolve(storage_key, settings.data_dir)
    payload["ciphertext"] = base64.b64encode(path.read_bytes()).decode()
    return decrypt_bytes(get_master_key(settings), payload)


def run_ocr_job(db, job: Job) -> None:
    payload = json.loads(job.payload_json)
    document, version, data = _source_bytes(
        db, payload["document_id"], job.workspace_id, payload.get("version_id", ""))
    job.progress = 20
    db.commit()
    result = engine.run_ocr(data, payload.get("language", "ben+eng"))
    job.progress = 80
    db.commit()
    expires = document.expires_at if document.storage_area == "temporary" else None
    row = OcrResult(workspace_id=job.workspace_id, document_id=document.id,
                    version_id=version.id, job_id=job.id,
                    language=result["language"], engine=result["engine"],
                    engine_version=result["engine_version"],
                    mean_confidence=result["mean_confidence"],
                    word_count=len(result["words"]), expires_at=expires,
                    created_by=job.created_by)
    db.add(row)
    db.flush()
    raw = json.dumps({"raw_text": result["raw_text"], "words": result["words"]},
                     ensure_ascii=False).encode()
    row.raw_storage_key, row.raw_encryption_json = _store_encrypted(
        job.workspace_id, f"{row.id}-raw", raw)
    # job metadata carries IDs/confidence only, never OCR text
    job.result_json = json.dumps({"ocr_result_id": row.id,
                                  "mean_confidence": result["mean_confidence"],
                                  "word_count": len(result["words"]),
                                  "low_confidence_words":
                                      result["low_confidence_words"]})
    job.progress = 100
    db.commit()


@router.post("/jobs", status_code=202)
def create_ocr_job(body: OcrJobBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    language = body.language or str(
        read_settings(db, session.workspace_id)["ocr_language"])
    if language not in engine.LANGUAGES:
        raise ApiError(422, "ocr.unsupported_language", "Use eng, ben or ben+eng")
    document, version, _ = _source_bytes(db, body.document_id,
                                         session.workspace_id, body.version_id)
    job = Job(workspace_id=session.workspace_id, type="ocr_extract",
              payload_json=json.dumps({"document_id": document.id,
                                       "version_id": version.id,
                                       "language": language}),
              created_by=session.user_id)
    db.add(job)
    db.flush()
    audit(db, "ocr.job_created", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return {"id": job.id, "status": job.status, "document_id": document.id,
            "version_id": version.id, "language": language}


@router.get("/results")
def list_results(db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(OcrResult).where(
        OcrResult.workspace_id == session.workspace_id)
        .order_by(OcrResult.created_at.desc()).limit(100)).all()
    return {"results": [_serialize(r) for r in rows]}


def _serialize(row: OcrResult) -> dict:
    return {"id": row.id, "document_id": row.document_id,
            "version_id": row.version_id, "job_id": row.job_id,
            "language": row.language, "engine": row.engine,
            "engine_version": row.engine_version,
            "mean_confidence": row.mean_confidence,
            "word_count": row.word_count,
            "has_corrected": bool(row.corrected_storage_key),
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None}


def _get_result(db, result_id, workspace_id) -> OcrResult:
    row = db.get(OcrResult, result_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(404, "ocr.result_not_found", "OCR result not found")
    if row.expires_at is not None:
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= datetime.now(UTC):
            for key in (row.raw_storage_key, row.corrected_storage_key):
                if key:
                    (Path(settings.data_dir) / key).unlink(missing_ok=True)
            db.delete(row)
            db.commit()
            raise ApiError(410, "ocr.result_expired", "OCR result expired")
    # source must still be accessible in this workspace
    doc_service.get_scoped(db, row.document_id, workspace_id)
    return row


@router.get("/results/{result_id}")
def get_result(result_id: str, db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.read"))):
    row = _get_result(db, result_id, session.workspace_id)
    raw = json.loads(_read_encrypted(row.raw_storage_key,
                                     row.raw_encryption_json))
    corrected = None
    if row.corrected_storage_key:
        corrected = _read_encrypted(row.corrected_storage_key,
                                    row.corrected_encryption_json).decode()
    return {**_serialize(row), "raw_text": raw["raw_text"],
            "words": raw["words"], "corrected_text": corrected}


@router.put("/results/{result_id}/transcription")
def save_transcription(result_id: str, body: TranscriptionBody, request: Request,
                       db: DbSession = Depends(get_db),
                       session=Depends(require_permission("documents.write"))):
    """Corrected transcription is stored separately; raw evidence immutable."""
    check_csrf(request, session)
    row = _get_result(db, result_id, session.workspace_id)
    row.corrected_storage_key, row.corrected_encryption_json = _store_encrypted(
        session.workspace_id, f"{row.id}-corrected", body.text.encode())
    row.updated_at = datetime.now(UTC) + timedelta(seconds=0)
    audit(db, "ocr.transcription_saved", session.workspace_id, session.user_id,
          "ocr_result", row.id)
    db.commit()
    return _serialize(row)


@router.get("/results/{result_id}/export.txt")
def export_text(result_id: str, source: str = "corrected",
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.download"))):
    row = _get_result(db, result_id, session.workspace_id)
    if source == "corrected" and row.corrected_storage_key:
        text = _read_encrypted(row.corrected_storage_key,
                               row.corrected_encryption_json).decode()
    else:
        text = json.loads(_read_encrypted(
            row.raw_storage_key, row.raw_encryption_json))["raw_text"]
    return PlainTextResponse(text, media_type="text/plain; charset=utf-8",
                             headers={"content-disposition":
                                      'attachment; filename="ocr-text.txt"',
                                      "cache-control": "no-store"})
