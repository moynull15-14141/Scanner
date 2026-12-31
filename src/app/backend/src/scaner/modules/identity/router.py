import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.config import settings
from scaner.core.errors import ApiError
from scaner.db.models import IdentityResult, Job, OcrResult
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.extraction import engine as extraction_engine
from scaner.modules.identity import engine
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.ocr.router import _read_encrypted, _store_encrypted

router = APIRouter(prefix="/api/v1/identity", tags=["identity"])


class IdentityJobBody(BaseModel):
    ocr_result_id: str
    back_ocr_result_id: str = ""
    document_type: str  # passport_like | nid_like (explicit selection)


class VerifyBody(BaseModel):
    verifications: list[dict]  # {field_id, action: verified|rejected, value}


def _get_ocr(db, ocr_id, workspace_id) -> OcrResult:
    row = db.get(OcrResult, ocr_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(404, "ocr.result_not_found", "OCR result not found")
    doc_service.get_scoped(db, row.document_id, workspace_id)
    return row


def run_identity_job(db, job: Job) -> None:
    payload = json.loads(job.payload_json)
    document_type = payload["document_type"]
    schema = extraction_engine.BUILTIN_SCHEMAS[document_type]
    candidates, mrz, front = [], None, None
    for side, key in (("front", "ocr_result_id"),
                      ("back", "back_ocr_result_id")):
        ocr_id = payload.get(key)
        if not ocr_id:
            continue
        ocr = _get_ocr(db, ocr_id, job.workspace_id)
        if front is None:
            front = ocr
        raw = json.loads(_read_encrypted(ocr.raw_storage_key,
                                         ocr.raw_encryption_json))
        extracted = extraction_engine.extract_candidates(raw["words"], schema)
        for candidate in extracted["candidates"]:
            candidate["side"] = side
            candidate["document_id"] = ocr.document_id
            candidate["version_id"] = ocr.version_id
            candidates.append(candidate)
        if document_type == "passport_like" and mrz is None:
            detected = engine.detect_mrz(raw["raw_text"])
            if detected:
                mrz = engine.parse_td3(detected)
    resolution = engine.resolve_identity(
        candidates, mrz, document_type,
        # So a field the schema defines but nothing was found for comes back
        # as explicitly missing rather than as an absent key.
        schema_field_ids=[f["id"] for f in schema.get("fields", [])])
    row = IdentityResult(
        workspace_id=job.workspace_id, document_id=front.document_id,
        version_id=front.version_id, job_id=job.id,
        document_type=document_type,
        checksum_valid=resolution["checksum_valid"],
        expires_at=front.expires_at, created_by=job.created_by)
    db.add(row)
    db.flush()
    row.storage_key, row.encryption_json = _store_encrypted(
        job.workspace_id, f"identity-{row.id}",
        json.dumps(resolution, ensure_ascii=False).encode())
    job.result_json = json.dumps({"identity_result_id": row.id,
                                  "document_type": document_type,
                                  "checksum_valid": resolution["checksum_valid"]})
    job.progress = 100
    db.commit()


@router.post("/jobs", status_code=202)
def create_identity_job(body: IdentityJobBody, request: Request,
                        db: DbSession = Depends(get_db),
                        session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    if body.document_type not in ("passport_like", "nid_like"):
        raise ApiError(422, "identity.invalid_type",
                       "Select passport_like or nid_like explicitly")
    front = _get_ocr(db, body.ocr_result_id, session.workspace_id)
    if body.back_ocr_result_id:
        _get_ocr(db, body.back_ocr_result_id, session.workspace_id)
    job = Job(workspace_id=session.workspace_id, type="identity_extract",
              payload_json=json.dumps(body.model_dump()),
              created_by=session.user_id)
    db.add(job)
    db.flush()
    audit(db, "identity.job_created", session.workspace_id, session.user_id,
          "document", front.document_id)
    db.commit()
    return {"id": job.id, "status": job.status}


def _serialize(row: IdentityResult) -> dict:
    return {"id": row.id, "document_id": row.document_id,
            "version_id": row.version_id, "job_id": row.job_id,
            "document_type": row.document_type,
            "checksum_valid": row.checksum_valid,
            "authenticity": "not_verified",
            "created_at": row.created_at.isoformat() if row.created_at else None}


@router.get("/results")
def list_results(db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(IdentityResult).where(
        IdentityResult.workspace_id == session.workspace_id)
        .order_by(IdentityResult.created_at.desc()).limit(100)).all()
    return {"results": [_serialize(r) for r in rows]}


def _get_result(db, result_id, workspace_id) -> IdentityResult:
    row = db.get(IdentityResult, result_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(404, "identity.result_not_found", "Result not found")
    if row.expires_at is not None:
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= datetime.now(UTC):
            for key in (row.storage_key, row.verification_storage_key):
                if key:
                    (Path(settings.data_dir) / key).unlink(missing_ok=True)
            db.delete(row)
            db.commit()
            raise ApiError(410, "identity.result_expired", "Result expired")
    doc_service.get_scoped(db, row.document_id, workspace_id)
    return row


@router.get("/results/{result_id}")
def get_result(result_id: str, db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.read"))):
    row = _get_result(db, result_id, session.workspace_id)
    data = json.loads(_read_encrypted(row.storage_key, row.encryption_json))
    verifications = []
    if row.verification_storage_key:
        verifications = json.loads(_read_encrypted(
            row.verification_storage_key, row.verification_encryption_json))
    return {**_serialize(row), **data, "verifications": verifications}


@router.put("/results/{result_id}/verify")
def verify_fields(result_id: str, body: VerifyBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    """Explicit human verification, separate from machine resolution.
    Uncertain values require an explicit chosen value from the reviewer."""
    check_csrf(request, session)
    row = _get_result(db, result_id, session.workspace_id)
    for item in body.verifications:
        if item.get("action") not in ("verified", "rejected"):
            raise ApiError(422, "identity.invalid_verification",
                           "Action must be verified or rejected")
        if item["action"] == "verified" and not str(item.get("value", "")).strip():
            raise ApiError(422, "identity.value_required",
                           "Verified fields require an explicit value")
    row.verification_storage_key, row.verification_encryption_json = \
        _store_encrypted(session.workspace_id, f"identity-{row.id}-verify",
                         json.dumps(body.verifications,
                                    ensure_ascii=False).encode())
    audit(db, "identity.verification_saved", session.workspace_id,
          session.user_id, "identity_result", row.id)
    db.commit()
    return _serialize(row)
