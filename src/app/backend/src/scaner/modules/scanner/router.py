"""Scanner integration (REC-07 section 5).

Discovery, capabilities and acquisition, the last of which runs as a job
rather than inside the request that asked for it. Section 5.4 forbids
blocking the HTTP worker on a physical scan, and a flatbed page at 600 dpi
is tens of seconds of hardware time: long enough that holding a worker open
for it would be a denial of service against the rest of the application.

The adapters live in ``adapters.py``. This module is the boundary between
them and HTTP, and it holds no acquisition logic of its own.
"""
import json

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import Job
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

from . import adapters
from .adapters import ADAPTERS, Settings, adapter_for

router = APIRouter(prefix="/api/v1/scanner", tags=["scanner"])


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

@router.get("/devices")
def devices(session=Depends(require_permission("documents.read"))):
    """Every selectable device, plus why an adapter produced none.

    F-SCAN-006: discovery caught only ``ApiError``, and a COM failure is not
    an ApiError, so a stopped Windows Image Acquisition service or a driver
    fault left the endpoint raising an unhandled 500. Every adapter is now
    asked inside its own guard and reports its own state, because "WIA found
    nothing" and "WIA could not be reached" are different answers and the
    operator needs to be told which one they got.
    """
    found: list[dict] = []
    states: list[dict] = []

    for name, adapter in ADAPTERS.items():
        state = {"adapter": name, "available": True, "detail": "",
                 "devices": 0}
        check = getattr(adapter, "available", None)
        if check is not None:
            ok, why = check()
            if not ok:
                state.update(available=False, detail=why,
                             status="environment_blocked"
                             if name != "twain" else "unsupported")
                states.append(state)
                continue
        try:
            discovered = adapter.discover()
        except ApiError as exc:
            state.update(available=False, detail=exc.title,
                         status="environment_blocked", error_code=exc.code)
            states.append(state)
            continue
        except Exception as exc:  # noqa: BLE001 -- never a 500 from discovery
            state.update(available=False, status="environment_blocked",
                         detail=f"{type(exc).__name__} while enumerating "
                                f"devices", error_code="scanner.discovery_failed")
            states.append(state)
            continue
        state["devices"] = len(discovered)
        state["status"] = "connected" if discovered else "not_configured"
        if not discovered and name == "wia":
            state["detail"] = ("Windows Image Acquisition is reachable but "
                               "reports no scanner. Connect a scanner and "
                               "refresh.")
        states.append(state)
        found.extend(d.as_dict() for d in discovered)

    return {"devices": found, "adapters": states,
            "hardware_present": any(d["hardware"] for d in found),
            "twain": adapters.TWAIN.available()[1]}


@router.get("/capabilities")
def capabilities(device_id: str = Query(..., min_length=3, max_length=200),
                 session=Depends(require_permission("documents.read"))):
    """What the selected device reports it can do.

    ``device_id`` is a query parameter rather than a path segment because a
    WIA identifier is a brace-wrapped GUID, and those do not belong in a
    path without encoding that every client would have to get right.
    """
    adapter = adapter_for(device_id)
    try:
        caps = adapter.capabilities(device_id)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(502, "scanner.capability_read_failed",
                       f"The device did not answer a capability query "
                       f"({type(exc).__name__}).") from exc
    offered = {"resolutions_dpi": list(adapters.OFFERED_DPI),
               "color_modes": list(adapters.OFFERED_COLOR_MODES),
               "paper_sizes": list(adapters.OFFERED_PAPER_SIZES),
               "sources": list(adapters.OFFERED_SOURCES)}
    return {"device_id": device_id, "capabilities": caps.as_dict(),
            "offered_by_scaner": offered}


# ---------------------------------------------------------------------------
# Acquisition
# ---------------------------------------------------------------------------

class AcquireBody(BaseModel):
    device_id: str = Field(min_length=3, max_length=200)
    dpi: int = 300
    color_mode: str = "color"
    paper_size: str = "A4"
    source: str = "flatbed"
    duplex: bool = False
    pages: int = Field(default=1, ge=1, le=200)


@router.post("/acquisitions", status_code=202)
def start_acquisition(body: AcquireBody, request: Request,
                      db: DbSession = Depends(get_db),
                      session=Depends(require_permission("documents.write"))):
    """Queue an acquisition and return the job that will run it.

    The settings are validated against the selected device *here*, before a
    job exists, so an unsupported setting is a 422 the operator sees
    immediately rather than a job that fails a second later. Section 5.3:
    visibly rejected, not silently accepted.
    """
    check_csrf(request, session)
    adapter = adapter_for(body.device_id)
    settings = Settings(dpi=body.dpi, color_mode=body.color_mode,
                        paper_size=body.paper_size, source=body.source,
                        duplex=body.duplex, pages=body.pages)
    try:
        caps = adapter.capabilities(body.device_id)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(502, "scanner.capability_read_failed",
                       "The device did not answer a capability query before "
                       "acquisition.") from exc
    rejected = adapters.check_settings(settings, caps)
    if rejected:
        raise adapters.UnsupportedSetting(rejected)

    job = Job(workspace_id=session.workspace_id, type="scanner_acquire",
              created_by=session.user_id,
              payload_json=json.dumps({"device_id": body.device_id,
                                       "settings": settings.as_dict()}))
    db.add(job)
    db.flush()
    audit(db, "scanner.acquisition_queued", session.workspace_id,
          session.user_id, "job", job.id)
    db.commit()
    return {"job_id": job.id, "status": job.status,
            "device_id": body.device_id, "requested": settings.as_dict(),
            "hardware": any(d.device_id == body.device_id and d.hardware
                            for d in _safe_discover(adapter))}


def _safe_discover(adapter) -> list:
    try:
        return adapter.discover()
    except Exception:  # noqa: BLE001
        return []


# ---------------------------------------------------------------------------
# The job handler
# ---------------------------------------------------------------------------

def run_acquisition_job(db: DbSession, job: Job) -> None:
    """Acquire pages and store each one as it arrives.

    Pages are committed page by page rather than in one batch at the end.
    A twenty-page feeder run that fails on page nineteen should leave
    eighteen usable pages in the vault, not nothing -- which is what section
    5.4 means by partial-result handling.
    """
    from scaner.db.models import JobEvent

    payload = json.loads(job.payload_json or "{}")
    device_id = payload.get("device_id", "")
    settings = Settings(**payload.get("settings", {}))
    adapter = adapter_for(device_id)

    device_name = device_id
    hardware = False
    for candidate in _safe_discover(adapter):
        if candidate.device_id == device_id:
            device_name = candidate.name
            hardware = candidate.hardware
            break

    stored: list[str] = []
    page_records: list[dict] = []

    def event(name, detail):
        db.add(JobEvent(job_id=job.id, event=name,
                        detail_json=json.dumps(detail)))

    def cancelled() -> bool:
        # The operator cancels through the existing jobs API, which sets the
        # status. Re-reading it is how a running handler finds out.
        # "cancelling" is the request; "cancelled" is the settled state the
        # worker writes once this handler has returned (F-SCAN-010). Both
        # mean stop.
        db.refresh(job)
        return job.status in ("cancelling", "cancelled")

    def emit(page):
        document = doc_service.create_document(
            db, workspace_id=job.workspace_id, user_id=job.created_by,
            data=page.data,
            # The extension comes from the bytes, never from the format we
            # asked the driver for (F-SCAN-003).
            filename=f"scan-page-{page.page_no:03d}{page.extension}",
            title=f"Scanned page {page.page_no}",
            document_type="scan", storage_area="persistent",
            retention_class="standard",
            metadata_json=json.dumps({
                "source": "scanner",
                "device_id": device_id,
                "device_name": device_name,
                "hardware": hardware,
                "adapter": adapter.name,
                "page": page.page_no,
                "mime_type": page.mime_type,
                "device_format": page.device_format,
                "width": page.width, "height": page.height,
                "requested_settings": settings.as_dict(),
                # Deliberately not "verified": an acquisition is a capture,
                # and section 3 forbids a capture implying verification.
                "review_status": "pending",
            }))
        stored.append(document.id)
        page_records.append(dict(page.summary(), document_id=document.id))
        job.progress = min(99, page.page_no * 100 // max(1, settings.pages))
        event("page_acquired", {"page_no": page.page_no,
                                "document_id": document.id,
                                "mime_type": page.mime_type})
        db.commit()

    try:
        result = adapter.acquire(device_id, settings, emit=emit,
                                 cancelled=cancelled)
    except ApiError as exc:
        # Pages already stored stay stored; the job records why it stopped.
        job.result_json = json.dumps({
            "document_ids": stored, "pages": page_records,
            "acquisition": {"device_id": device_id,
                            "device_name": device_name,
                            "hardware": hardware,
                            "adapter": adapter.name,
                            "requested": settings.as_dict(),
                            "applied": {},
                            "partial_reason": exc.code,
                            "pages_acquired": len(stored),
                            "pages_requested": settings.pages,
                            "review_status": "pending"}})
        db.commit()
        raise

    job.result_json = json.dumps({
        "document_ids": stored,
        "pages": page_records,
        "acquisition": {
            "device_id": device_id, "device_name": device_name,
            "hardware": hardware, "adapter": adapter.name,
            "requested": result.requested, "applied": result.applied,
            "cancelled": result.cancelled,
            "partial_reason": result.partial_reason,
            "pages_acquired": len(stored),
            "pages_requested": settings.pages,
            "review_status": "pending",
        }})
    audit(db, "scanner.acquisition_completed", job.workspace_id,
          job.created_by, "job", job.id)
    db.commit()
