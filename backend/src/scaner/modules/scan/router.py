import base64
import hashlib
import json
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from scaner.core.config import settings
from scaner.core.crypto import decrypt_bytes, encrypt_bytes, get_master_key
from scaner.core.errors import ApiError
from scaner.db.models import Job
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.scan import processing

router = APIRouter(prefix="/api/v1/scan", tags=["scan"])


class DetectBody(BaseModel):
    document_id: str


class ProcessBody(BaseModel):
    document_id: str
    corners: list[list[float]] | None = None
    rotation: int = 0
    brightness: int = 0
    contrast: int = 0
    grayscale: bool = False
    enhance: bool = False
    deskew: bool = False


class SaveBody(BaseModel):
    storage_area: str = "persistent"
    title: str = ""


def _image_bytes(db, document_id, workspace_id):
    document = doc_service.get_scoped(db, document_id, workspace_id)
    version = doc_service.current_version(db, document)
    if not version.mime_type.startswith("image/"):
        raise ApiError(422, "scan.not_an_image",
                       "Scan Studio accepts image documents only in this batch")
    return document, doc_service.read_version_bytes(document, version)


@router.post("/detect")
def detect(body: DetectBody, request: Request, db: DbSession = Depends(get_db),
           session=Depends(require_permission("documents.read"))):
    check_csrf(request, session)
    _document, data = _image_bytes(db, body.document_id, session.workspace_id)
    result = processing.analyze(data)
    audit(db, "scan.detected", session.workspace_id, session.user_id,
          "document", body.document_id)
    db.commit()
    return result


@router.post("/jobs", status_code=202)
def create_scan_job(body: ProcessBody, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    _image_bytes(db, body.document_id, session.workspace_id)  # validate scope/type
    job = Job(workspace_id=session.workspace_id, type="scan_process",
              payload_json=body.model_dump_json(), created_by=session.user_id)
    db.add(job)
    db.flush()
    audit(db, "scan.job_created", session.workspace_id, session.user_id,
          "job", job.id)
    db.commit()
    return {"id": job.id, "status": job.status}


def run_scan_job(db, job: Job) -> None:
    payload = json.loads(job.payload_json)
    document = doc_service.get_scoped(db, payload["document_id"], job.workspace_id)
    version = doc_service.current_version(db, document)
    data = doc_service.read_version_bytes(document, version)
    job.progress = 30
    db.commit()
    processed = processing.process(
        data, corners=payload.get("corners"), rotation=payload.get("rotation", 0),
        brightness=payload.get("brightness", 0),
        contrast=payload.get("contrast", 0),
        grayscale=payload.get("grayscale", False),
        enhance=payload.get("enhance", False), deskew=payload.get("deskew", False))
    job.progress = 80
    # Pending result stays encrypted until the user confirms saving.
    payload_enc = encrypt_bytes(get_master_key(settings), processed)
    ciphertext = payload_enc.pop("ciphertext")
    pending_dir = Path(settings.data_dir) / "scan-pending"
    pending_dir.mkdir(parents=True, exist_ok=True)
    (pending_dir / f"{job.id}.enc").write_bytes(base64.b64decode(ciphertext))
    job.result_json = json.dumps({
        "document_id": document.id, "pending": True,
        "encryption": payload_enc,
        "sha256": hashlib.sha256(processed).hexdigest(),
        "size_bytes": len(processed)})
    db.commit()


def _pending_bytes(job: Job) -> bytes:
    result = json.loads(job.result_json or "{}")
    if not result.get("pending"):
        raise ApiError(409, "scan.no_pending_result", "No pending scan result")
    path = Path(settings.data_dir) / "scan-pending" / f"{job.id}.enc"
    if not path.exists():
        raise ApiError(410, "scan.pending_missing", "Pending result is missing")
    payload = dict(result["encryption"])
    payload["ciphertext"] = base64.b64encode(path.read_bytes()).decode()
    return decrypt_bytes(get_master_key(settings), payload)


def _scoped_job(db, job_id, workspace_id) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != workspace_id or job.type != "scan_process":
        raise ApiError(404, "scan.job_not_found", "Scan job not found")
    return job


@router.get("/jobs/{job_id}/preview")
def job_preview(job_id: str, db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.read"))):
    job = _scoped_job(db, job_id, session.workspace_id)
    if job.status != "succeeded":
        raise ApiError(409, "scan.job_not_ready", f"Job is {job.status}")
    return Response(content=_pending_bytes(job), media_type="image/png",
                    headers={"cache-control": "no-store",
                             "x-content-type-options": "nosniff"})


@router.post("/jobs/{job_id}/save", status_code=201)
def save_result(job_id: str, body: SaveBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.write"))):
    """Save only after explicit user confirmation (this call)."""
    check_csrf(request, session)
    job = _scoped_job(db, job_id, session.workspace_id)
    if job.status != "succeeded":
        raise ApiError(409, "scan.job_not_ready", f"Job is {job.status}")
    data = _pending_bytes(job)
    result = json.loads(job.result_json)
    source = doc_service.get_scoped(db, result["document_id"], session.workspace_id)
    if body.storage_area == source.storage_area:
        version = doc_service.add_derivative_version(
            db, source, user_id=session.user_id, data=data,
            filename="scan-corrected.png", operation="scan_corrected")
        saved = {"document_id": source.id, "version_no": version.version_no,
                 "storage_area": source.storage_area}
    else:
        document = doc_service.create_document(
            db, workspace_id=session.workspace_id, user_id=session.user_id,
            data=data, filename="scan-corrected.png",
            title=body.title or f"{source.title} (scan)",
            document_type=source.document_type, storage_area=body.storage_area,
            retention_class=source.retention_class)
        saved = {"document_id": document.id, "version_no": 1,
                 "storage_area": document.storage_area}
    # remove pending encrypted result after save
    path = Path(settings.data_dir) / "scan-pending" / f"{job.id}.enc"
    if path.exists():
        path.unlink()
    result["pending"] = False
    result.pop("encryption", None)
    job.result_json = json.dumps(result)
    audit(db, "scan.saved", session.workspace_id, session.user_id,
          "document", saved["document_id"])
    db.commit()
    return saved
