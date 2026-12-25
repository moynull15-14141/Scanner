import base64
import hashlib
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from scaner.core.config import settings
from scaner.core.crypto import decrypt_bytes, encrypt_bytes, get_master_key
from scaner.core.errors import ApiError
from scaner.db.models import Job, ScanPreset
from sqlalchemy import select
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


def _image_bytes(db, document_id, workspace_id, version_id: str = ""):
    document = doc_service.get_scoped(db, document_id, workspace_id)
    if version_id:
        from scaner.db.models import DocumentVersion
        version = db.get(DocumentVersion, version_id)
        if version is None or version.document_id != document.id:
            raise ApiError(404, "scan.version_not_found",
                           "Selected version not found for this document")
    else:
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
    cleanup_pending(db, session.workspace_id,
                    supersede_document_id=body.document_id)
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
        "size_bytes": len(processed),
        "expires_at": (datetime.now(UTC) + timedelta(hours=24)).isoformat()})
    db.commit()


PENDING_TTL_HOURS = 24


def _discard_pending(db, job: Job, reason: str) -> None:
    result = json.loads(job.result_json or "{}")
    for name in [f"{job.id}.enc"] + [f"{job.id}-{i}.enc"
                                     for i in range(len(result.get("regions", [])))]:
        path = Path(settings.data_dir) / "scan-pending" / name
        if path.exists():
            path.unlink()
    result["pending"] = False
    result["discarded"] = reason
    result.pop("encryption", None)
    for region in result.get("regions", []):
        region.pop("encryption", None)
    job.result_json = json.dumps(result)
    db.commit()


def cleanup_pending(db, workspace_id: str, supersede_document_id: str = "") -> int:
    """Expire abandoned/failed/superseded pending scan results."""
    jobs = db.scalars(select(Job).where(
        Job.workspace_id == workspace_id,
        Job.type.in_(["scan_process", "scan_regions", "scan_a4"]))).all()
    count = 0
    for job in jobs:
        result = json.loads(job.result_json or "{}")
        if not result.get("pending"):
            if job.status == "failed":
                _discard_pending(db, job, "failed")
            continue
        expires = result.get("expires_at")
        expired = bool(expires) and datetime.fromisoformat(expires) <= datetime.now(UTC)
        superseded = bool(supersede_document_id) and             result.get("document_id") == supersede_document_id
        if expired or superseded:
            _discard_pending(db, job, "expired" if expired else "superseded")
            count += 1
    return count


def _check_pending_source(db, job: Job) -> None:
    result = json.loads(job.result_json or "{}")
    source_id = result.get("document_id")
    if source_id:
        try:
            doc_service.get_scoped(db, source_id, job.workspace_id)
        except ApiError:
            _discard_pending(db, job, "source_gone")
            raise ApiError(410, "scan.source_gone",
                           "Source document expired or was deleted") from None


def _pending_bytes(job: Job, db=None) -> bytes:
    result = json.loads(job.result_json or "{}")
    if not result.get("pending"):
        raise ApiError(409, "scan.no_pending_result", "No pending scan result")
    expires = result.get("expires_at")
    if expires and datetime.fromisoformat(expires) <= datetime.now(UTC):
        if db is not None:
            _discard_pending(db, job, "expired")
        raise ApiError(410, "scan.pending_expired", "Pending scan result expired")
    if db is not None:
        _check_pending_source(db, job)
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
    return Response(content=_pending_bytes(job, db), media_type="image/png",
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
    data = _pending_bytes(job, db)
    result = json.loads(job.result_json)
    source = doc_service.get_scoped(db, result["document_id"], session.workspace_id)
    if body.storage_area == source.storage_area:
        version = doc_service.add_derivative_version(
            db, source, user_id=session.user_id, data=data,
            filename="scan-corrected.png", operation="scan_corrected")
        saved = {"document_id": source.id, "version_no": version.version_no,
                 "version_id": version.id, "storage_area": source.storage_area}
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


class BatchBody(BaseModel):
    items: list[ProcessBody]


class RegionsBody(BaseModel):
    document_id: str
    regions: list[list[list[float]]]
    brightness: int = 0
    contrast: int = 0
    grayscale: bool = False
    enhance: bool = True


class A4Body(BaseModel):
    front_document_id: str
    back_document_id: str = ""
    front_version_id: str = ""
    back_version_id: str = ""
    margin_mm: float = 12
    spacing_mm: float = 8
    scale_percent: float = 100
    placement: str = "center"
    orientation: str = "portrait"


class ExportItem(BaseModel):
    document_id: str
    version_id: str = ""


class ExportPdfBody(BaseModel):
    document_ids: list[str] = []
    items: list[ExportItem] = []
    storage_area: str = "persistent"
    title: str = "Scan export"
    margin_pt: float = 36


class PresetBody(BaseModel):
    name: str
    settings: dict


@router.post("/batch/jobs", status_code=202)
def create_batch(body: BatchBody, request: Request, db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    if not body.items or len(body.items) > 50:
        raise ApiError(422, "scan.invalid_batch", "Batch must contain 1-50 items")
    cleanup_pending(db, session.workspace_id)
    jobs = []
    for item in body.items:
        _image_bytes(db, item.document_id, session.workspace_id)
        job = Job(workspace_id=session.workspace_id, type="scan_process",
                  payload_json=item.model_dump_json(), created_by=session.user_id)
        db.add(job)
        db.flush()
        jobs.append({"id": job.id, "document_id": item.document_id,
                     "status": job.status})
    audit(db, "scan.batch_created", session.workspace_id, session.user_id,
          "job", jobs[0]["id"])
    db.commit()
    return {"jobs": jobs}


def _store_pending(job_id: str, suffix: str, data: bytes) -> dict:
    payload = encrypt_bytes(get_master_key(settings), data)
    ciphertext = payload.pop("ciphertext")
    pending_dir = Path(settings.data_dir) / "scan-pending"
    pending_dir.mkdir(parents=True, exist_ok=True)
    (pending_dir / f"{job_id}{suffix}.enc").write_bytes(base64.b64decode(ciphertext))
    return {"encryption": payload, "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data)}


def run_regions_job(db, job: Job) -> None:
    payload = json.loads(job.payload_json)
    document, data = _image_bytes(db, payload["document_id"], job.workspace_id)
    regions = []
    for i, corners in enumerate(payload["regions"]):
        processed = processing.process(
            data, corners=corners, brightness=payload.get("brightness", 0),
            contrast=payload.get("contrast", 0),
            grayscale=payload.get("grayscale", False),
            enhance=payload.get("enhance", True))
        regions.append(_store_pending(job.id, f"-{i}", processed))
        job.progress = int((i + 1) * 100 / len(payload["regions"]))
        db.commit()
    job.result_json = json.dumps({
        "document_id": document.id, "pending": True, "regions": regions,
        "expires_at": (datetime.now(UTC) + timedelta(hours=24)).isoformat()})
    db.commit()


@router.post("/regions/jobs", status_code=202)
def create_regions_job(body: RegionsBody, request: Request,
                       db: DbSession = Depends(get_db),
                       session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    if not body.regions or len(body.regions) > 12:
        raise ApiError(422, "scan.invalid_regions", "Provide 1-12 regions")
    _image_bytes(db, body.document_id, session.workspace_id)
    job = Job(workspace_id=session.workspace_id, type="scan_regions",
              payload_json=body.model_dump_json(), created_by=session.user_id)
    db.add(job)
    db.flush()
    db.commit()
    return {"id": job.id, "status": job.status, "regions": len(body.regions)}


@router.get("/regions/jobs/{job_id}/preview/{index}")
def region_preview(job_id: str, index: int, db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.read"))):
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id \
            or job.type != "scan_regions":
        raise ApiError(404, "scan.job_not_found", "Scan job not found")
    result = json.loads(job.result_json or "{}")
    if job.status != "succeeded" or not result.get("pending"):
        raise ApiError(409, "scan.job_not_ready", "Regions not ready")
    expires = result.get("expires_at")
    if expires and datetime.fromisoformat(expires) <= datetime.now(UTC):
        _discard_pending(db, job, "expired")
        raise ApiError(410, "scan.pending_expired", "Pending result expired")
    _check_pending_source(db, job)
    if index >= len(result["regions"]):
        raise ApiError(404, "scan.region_not_found", "Region not found")
    payload = dict(result["regions"][index]["encryption"])
    path = Path(settings.data_dir) / "scan-pending" / f"{job.id}-{index}.enc"
    payload["ciphertext"] = base64.b64encode(path.read_bytes()).decode()
    data = decrypt_bytes(get_master_key(settings), payload)
    return Response(content=data, media_type="image/png",
                    headers={"cache-control": "no-store"})


@router.post("/regions/jobs/{job_id}/save", status_code=201)
def save_regions(job_id: str, body: SaveBody, request: Request,
                 db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id \
            or job.type != "scan_regions":
        raise ApiError(404, "scan.job_not_found", "Scan job not found")
    result = json.loads(job.result_json or "{}")
    if job.status != "succeeded" or not result.get("pending"):
        raise ApiError(409, "scan.job_not_ready", "Regions not ready")
    _check_pending_source(db, job)
    source = doc_service.get_scoped(db, result["document_id"], session.workspace_id)
    saved = []
    for i, region in enumerate(result["regions"]):
        payload = dict(region["encryption"])
        path = Path(settings.data_dir) / "scan-pending" / f"{job.id}-{i}.enc"
        payload["ciphertext"] = base64.b64encode(path.read_bytes()).decode()
        data = decrypt_bytes(get_master_key(settings), payload)
        document = doc_service.create_document(
            db, workspace_id=session.workspace_id, user_id=session.user_id,
            data=data, filename=f"region-{i + 1}.png",
            title=f"{source.title} region {i + 1}",
            document_type=source.document_type, storage_area=body.storage_area,
            retention_class=source.retention_class,
            metadata_json=json.dumps({"source_document_id": source.id,
                                      "region_index": i}))
        saved.append(document.id)
    _discard_pending(db, job, "saved")
    audit(db, "scan.regions_saved", session.workspace_id, session.user_id,
          "document", source.id)
    db.commit()
    return {"document_ids": saved}


def run_a4_job(db, job: Job) -> None:
    payload = json.loads(job.payload_json)
    _front_doc, front = _image_bytes(db, payload["front_document_id"],
                                     job.workspace_id,
                                     payload.get("front_version_id", ""))
    back = None
    if payload.get("back_document_id"):
        _back_doc, back = _image_bytes(db, payload["back_document_id"],
                                       job.workspace_id,
                                       payload.get("back_version_id", ""))
    composed = processing.compose_a4(
        front, back, payload.get("margin_mm", 12),
        payload.get("orientation", "portrait"),
        spacing_mm=payload.get("spacing_mm", 8),
        scale_percent=payload.get("scale_percent", 100),
        placement=payload.get("placement", "center"))
    stored = _store_pending(job.id, "", composed)
    job.result_json = json.dumps({
        "document_id": payload["front_document_id"], "pending": True, **stored,
        "expires_at": (datetime.now(UTC) + timedelta(hours=24)).isoformat()})
    db.commit()


@router.post("/a4/jobs", status_code=202)
def create_a4_job(body: A4Body, request: Request, db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    _image_bytes(db, body.front_document_id, session.workspace_id,
                 body.front_version_id)
    if body.back_document_id:
        _image_bytes(db, body.back_document_id, session.workspace_id,
                     body.back_version_id)
    job = Job(workspace_id=session.workspace_id, type="scan_a4",
              payload_json=body.model_dump_json(), created_by=session.user_id)
    db.add(job)
    db.flush()
    db.commit()
    return {"id": job.id, "status": job.status}


@router.get("/a4/jobs/{job_id}/preview")
def a4_preview(job_id: str, db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.read"))):
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id or job.type != "scan_a4":
        raise ApiError(404, "scan.job_not_found", "Scan job not found")
    if job.status != "succeeded":
        raise ApiError(409, "scan.job_not_ready", f"Job is {job.status}")
    return Response(content=_pending_bytes(job, db), media_type="image/png",
                    headers={"cache-control": "no-store"})


@router.post("/export-pdf", status_code=201)
def export_pdf(body: ExportPdfBody, request: Request,
               db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.write"))):
    """Explicit confirmation creates an immutable encrypted PDF document."""
    check_csrf(request, session)
    items = body.items or [ExportItem(document_id=d) for d in body.document_ids]
    if not items or len(items) > 100:
        raise ApiError(422, "scan.invalid_export", "Provide 1-100 documents")
    images = []
    for item in items:
        _doc, data = _image_bytes(db, item.document_id, session.workspace_id,
                                  item.version_id)
        images.append(data)
    pdf = processing.images_to_a4_pdf(images, body.margin_pt)
    document = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id, data=pdf,
        filename="scan-export.pdf", title=body.title, document_type="scan_export",
        storage_area=body.storage_area, retention_class="standard",
        metadata_json=json.dumps({
            "source_document_ids": [i.document_id for i in items],
            "source_version_ids": [i.version_id for i in items],
            "page_order": list(range(len(images)))}))
    audit(db, "scan.pdf_exported", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return doc_service.serialize(db, document)


@router.get("/presets")
def list_presets(db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    presets = db.scalars(select(ScanPreset).where(
        ScanPreset.workspace_id == session.workspace_id)).all()
    return {"presets": [{"id": p.id, "name": p.name,
                         "settings": json.loads(p.settings_json)} for p in presets]}


@router.post("/presets", status_code=201)
def create_preset(body: PresetBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    preset = ScanPreset(workspace_id=session.workspace_id, name=body.name[:120],
                        settings_json=json.dumps(body.settings),
                        created_by=session.user_id)
    db.add(preset)
    db.commit()
    return {"id": preset.id, "name": preset.name, "settings": body.settings}


@router.post("/regions/jobs/{job_id}/save/{index}", status_code=201)
def save_single_region(job_id: str, index: int, body: SaveBody,
                       request: Request, db: DbSession = Depends(get_db),
                       session=Depends(require_permission("documents.write"))):
    """Save one independently selected region; others remain pending."""
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id \
            or job.type != "scan_regions":
        raise ApiError(404, "scan.job_not_found", "Scan job not found")
    result = json.loads(job.result_json or "{}")
    if job.status != "succeeded" or not result.get("pending"):
        raise ApiError(409, "scan.job_not_ready", "Regions not ready")
    expires = result.get("expires_at")
    if expires and datetime.fromisoformat(expires) <= datetime.now(UTC):
        _discard_pending(db, job, "expired")
        raise ApiError(410, "scan.pending_expired", "Pending result expired")
    _check_pending_source(db, job)
    if index >= len(result["regions"]) or result["regions"][index].get("saved"):
        raise ApiError(404, "scan.region_not_found", "Region not found or saved")
    source = doc_service.get_scoped(db, result["document_id"], session.workspace_id)
    region = result["regions"][index]
    payload = dict(region["encryption"])
    path = Path(settings.data_dir) / "scan-pending" / f"{job.id}-{index}.enc"
    payload["ciphertext"] = base64.b64encode(path.read_bytes()).decode()
    data = decrypt_bytes(get_master_key(settings), payload)
    document = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=data, filename=f"region-{index + 1}.png",
        title=f"{source.title} region {index + 1}",
        document_type=source.document_type, storage_area=body.storage_area,
        retention_class=source.retention_class,
        metadata_json=json.dumps({"source_document_id": source.id,
                                  "source_version_id": source.current_version_id,
                                  "region_index": index}))
    path.unlink()
    region["saved"] = document.id
    region.pop("encryption", None)
    if all(r.get("saved") for r in result["regions"]):
        result["pending"] = False
    job.result_json = json.dumps(result)
    audit(db, "scan.region_saved", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return {"document_id": document.id, "region_index": index}


@router.post("/a4/jobs/{job_id}/save", status_code=201)
def save_a4(job_id: str, body: SaveBody, request: Request,
            db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id or job.type != "scan_a4":
        raise ApiError(404, "scan.job_not_found", "Scan job not found")
    if job.status != "succeeded":
        raise ApiError(409, "scan.job_not_ready", f"Job is {job.status}")
    data = _pending_bytes(job, db)
    payload = json.loads(job.payload_json)
    document = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id, data=data,
        filename="a4-layout.png", title=body.title or "Front/back A4 layout",
        document_type="a4_layout", storage_area=body.storage_area,
        retention_class="standard",
        metadata_json=json.dumps({
            "front_document_id": payload["front_document_id"],
            "front_version_id": payload.get("front_version_id", ""),
            "back_document_id": payload.get("back_document_id", ""),
            "back_version_id": payload.get("back_version_id", ""),
            "margin_mm": payload.get("margin_mm"), "spacing_mm": payload.get("spacing_mm"),
            "scale_percent": payload.get("scale_percent"),
            "placement": payload.get("placement"),
            "orientation": payload.get("orientation")}))
    _discard_pending(db, job, "saved")
    audit(db, "scan.a4_saved", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return doc_service.serialize(db, document)


@router.post("/a4/jobs/{job_id}/export-pdf", status_code=201)
def export_a4_pdf(job_id: str, body: SaveBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id or job.type != "scan_a4":
        raise ApiError(404, "scan.job_not_found", "Scan job not found")
    if job.status != "succeeded":
        raise ApiError(409, "scan.job_not_ready", f"Job is {job.status}")
    data = _pending_bytes(job, db)
    pdf = processing.images_to_a4_pdf([data], margin_pt=0)
    payload = json.loads(job.payload_json)
    document = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id, data=pdf,
        filename="a4-layout.pdf", title=body.title or "Front/back A4 layout",
        document_type="a4_layout", storage_area=body.storage_area,
        retention_class="standard",
        metadata_json=json.dumps({"front_document_id": payload["front_document_id"],
                                  "front_version_id": payload.get("front_version_id", ""),
                                  "back_document_id": payload.get("back_document_id", ""),
                                  "back_version_id": payload.get("back_version_id", "")}))
    _discard_pending(db, job, "saved")
    db.commit()
    return doc_service.serialize(db, document)
