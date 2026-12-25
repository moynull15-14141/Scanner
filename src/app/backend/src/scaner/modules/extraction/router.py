import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.config import settings
from scaner.core.errors import ApiError
from scaner.db.models import DocumentSchema, ExtractionResult, Job, OcrResult
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.extraction import engine
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.ocr.router import _read_encrypted, _store_encrypted

router = APIRouter(prefix="/api/v1/extraction", tags=["extraction"])


class SchemaBody(BaseModel):
    name: str
    fields: list[dict]


class ExtractionJobBody(BaseModel):
    ocr_result_id: str
    document_type: str = ""  # manual override; empty = classify
    schema_id: str = ""


class DecisionsBody(BaseModel):
    decisions: list[dict]  # {field_id, action: edited|rejected|accepted, value}


@router.get("/schemas")
def list_schemas(db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    custom = db.scalars(select(DocumentSchema).where(
        DocumentSchema.workspace_id == session.workspace_id)).all()
    return {"schemas": list(engine.BUILTIN_SCHEMAS.values()) + [
        {"id": s.id, "version": s.version, "name_en": s.name, "name_bn": s.name,
         "fields": json.loads(s.fields_json), "custom": True} for s in custom]}


@router.post("/schemas", status_code=201)
def create_schema(body: SchemaBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    if not body.fields or len(body.fields) > 60:
        raise ApiError(422, "extraction.invalid_schema", "Provide 1-60 fields")
    fields = []
    seen = set()
    for raw in body.fields:
        fid = str(raw.get("id", "")).strip()
        if not fid or fid in seen:
            raise ApiError(422, "extraction.invalid_field",
                           "Field IDs must be present and unique")
        seen.add(fid)
        fields.append(engine.field(
            fid, str(raw.get("label_en", fid)), str(raw.get("label_bn", fid)),
            [str(a) for a in raw.get("aliases", [])],
            str(raw.get("type", "text")), bool(raw.get("required", False)),
            raw.get("validators") or []))
    row = DocumentSchema(workspace_id=session.workspace_id, name=body.name,
                         fields_json=json.dumps(fields, ensure_ascii=False),
                         created_by=session.user_id)
    db.add(row)
    db.flush()
    audit(db, "extraction.schema_created", session.workspace_id,
          session.user_id, "document_schema", row.id)
    db.commit()
    return {"id": row.id, "version": row.version, "name_en": row.name,
            "fields": fields, "custom": True}


def _resolve_schema(db, workspace_id, schema_id, document_type):
    if schema_id in engine.BUILTIN_SCHEMAS:
        return engine.BUILTIN_SCHEMAS[schema_id]
    if schema_id:
        row = db.get(DocumentSchema, schema_id)
        if row is None or row.workspace_id != workspace_id:
            raise ApiError(404, "extraction.schema_not_found", "Schema not found")
        return {"id": row.id, "version": row.version, "name_en": row.name,
                "fields": json.loads(row.fields_json)}
    return engine.BUILTIN_SCHEMAS.get(document_type, engine.BUILTIN_SCHEMAS["generic"])


def _get_ocr(db, ocr_result_id, workspace_id) -> OcrResult:
    row = db.get(OcrResult, ocr_result_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(404, "ocr.result_not_found", "OCR result not found")
    doc_service.get_scoped(db, row.document_id, workspace_id)
    return row


def run_extraction_job(db, job: Job) -> None:
    payload = json.loads(job.payload_json)
    ocr = _get_ocr(db, payload["ocr_result_id"], job.workspace_id)
    raw = json.loads(_read_encrypted(ocr.raw_storage_key, ocr.raw_encryption_json))
    classification = engine.classify(raw["raw_text"])
    document_type = payload.get("document_type") or classification["document_type"]
    schema = _resolve_schema(db, job.workspace_id, payload.get("schema_id", ""),
                             document_type)
    job.progress = 50
    db.commit()
    extracted = engine.extract_candidates(raw["words"], schema)
    row = ExtractionResult(
        workspace_id=job.workspace_id, ocr_result_id=ocr.id,
        document_id=ocr.document_id, version_id=ocr.version_id, job_id=job.id,
        schema_id=schema["id"], schema_version=schema["version"],
        document_type=document_type,
        classification_confidence=classification["confidence"],
        candidate_count=len(extracted["candidates"]),
        expires_at=ocr.expires_at, created_by=job.created_by)
    db.add(row)
    db.flush()
    payload_data = {"classification": classification,
                    "manual_override": bool(payload.get("document_type")),
                    **extracted}
    row.storage_key, row.encryption_json = _store_encrypted(
        job.workspace_id, f"extraction-{row.id}",
        json.dumps(payload_data, ensure_ascii=False).encode())
    job.result_json = json.dumps({"extraction_result_id": row.id,
                                  "document_type": document_type,
                                  "candidate_count": row.candidate_count})
    job.progress = 100
    db.commit()


@router.post("/jobs", status_code=202)
def create_extraction_job(body: ExtractionJobBody, request: Request,
                          db: DbSession = Depends(get_db),
                          session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    ocr = _get_ocr(db, body.ocr_result_id, session.workspace_id)
    if body.document_type and body.document_type not in (
            *engine.BUILTIN_SCHEMAS, "unknown"):
        raise ApiError(422, "extraction.invalid_type", "Unknown document type")
    job = Job(workspace_id=session.workspace_id, type="extraction_run",
              payload_json=json.dumps({"ocr_result_id": ocr.id,
                                       "document_type": body.document_type,
                                       "schema_id": body.schema_id}),
              created_by=session.user_id)
    db.add(job)
    db.flush()
    audit(db, "extraction.job_created", session.workspace_id, session.user_id,
          "document", ocr.document_id)
    db.commit()
    return {"id": job.id, "status": job.status}


def _serialize(row: ExtractionResult) -> dict:
    return {"id": row.id, "ocr_result_id": row.ocr_result_id,
            "document_id": row.document_id, "version_id": row.version_id,
            "job_id": row.job_id, "schema_id": row.schema_id,
            "schema_version": row.schema_version,
            "document_type": row.document_type,
            "classification_confidence": row.classification_confidence,
            "candidate_count": row.candidate_count,
            "created_at": row.created_at.isoformat() if row.created_at else None}


@router.get("/results")
def list_results(db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(ExtractionResult).where(
        ExtractionResult.workspace_id == session.workspace_id)
        .order_by(ExtractionResult.created_at.desc()).limit(100)).all()
    return {"results": [_serialize(r) for r in rows]}


def _get_result(db, result_id, workspace_id) -> ExtractionResult:
    row = db.get(ExtractionResult, result_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(404, "extraction.result_not_found", "Result not found")
    if row.expires_at is not None:
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= datetime.now(UTC):
            for key in (row.storage_key, row.decisions_storage_key):
                if key:
                    (Path(settings.data_dir) / key).unlink(missing_ok=True)
            db.delete(row)
            db.commit()
            raise ApiError(410, "extraction.result_expired", "Result expired")
    doc_service.get_scoped(db, row.document_id, workspace_id)
    return row


@router.get("/results/{result_id}")
def get_result(result_id: str, db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.read"))):
    row = _get_result(db, result_id, session.workspace_id)
    data = json.loads(_read_encrypted(row.storage_key, row.encryption_json))
    decisions = []
    if row.decisions_storage_key:
        decisions = json.loads(_read_encrypted(
            row.decisions_storage_key, row.decisions_encryption_json))
    return {**_serialize(row), **data, "decisions": decisions}


@router.put("/results/{result_id}/decisions")
def save_decisions(result_id: str, body: DecisionsBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    """Edited/rejected candidate decisions, separate from original evidence."""
    check_csrf(request, session)
    row = _get_result(db, result_id, session.workspace_id)
    for decision in body.decisions:
        if decision.get("action") not in ("edited", "rejected", "accepted"):
            raise ApiError(422, "extraction.invalid_decision",
                           "Action must be edited, rejected or accepted")
    row.decisions_storage_key, row.decisions_encryption_json = _store_encrypted(
        session.workspace_id, f"extraction-{row.id}-decisions",
        json.dumps(body.decisions, ensure_ascii=False).encode())
    audit(db, "extraction.decisions_saved", session.workspace_id,
          session.user_id, "extraction_result", row.id)
    db.commit()
    return _serialize(row)
