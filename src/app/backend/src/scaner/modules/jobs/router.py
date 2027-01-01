import asyncio
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import Job
from scaner.db.session import SessionLocal, get_db
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


class CreateJobBody(BaseModel):
    type: str = "demo_progress"


#: Keys of ``Job.result_json`` that may be published, and nothing else.
#:
#: F-API-001: workers record the artefact they produced -- ocr_result_id,
#: identity_result_id, extraction_result_id -- but the serializer omitted
#: result_json and no module exposed it, so a client had to list every result
#: and guess which one belonged to its job. That pushed every caller towards
#: picking an item out of an unrelated list, the exact pattern that made the
#: REC-02 verification script unreliable.
#:
#: An allow-list rather than a deny-list, because result_json also carries
#: things that must never be published: ``pending_storage_key`` and
#: ``pending_encryption_json`` would hand out the location and the unwrapping
#: payload of an output awaiting confirmation. A key not named here is not
#: returned, so a future worker cannot leak by default.
RESULT_PUBLIC_KEYS = (
    # Artefact identifiers -- the point of the fix.
    "ocr_result_id", "identity_result_id", "extraction_result_id",
    "classification_id", "document_id", "version_id", "profile_id",
    # Descriptive, non-sensitive.
    "operation", "format", "page_count", "page_numbers", "word_count",
    "mean_confidence", "language", "engine", "sources", "title",
    "storage_area", "pending", "output_sha256",
    # Scanner acquisition (REC-07). document_ids is plural because one
    # acquisition produces one document per page.
    "document_ids", "pages",
)

#: Nested blocks published whole. Each is an operator-facing report with no
#: document content and no secrets in it. "redaction" is here because its
#: fidelity disclosure is useless if the operator cannot see it: they are
#: deciding whether the output is safe to hand over.
RESULT_PUBLIC_BLOCKS = ("redaction", "acquisition")

#: Keys allowed inside a published block, so a later change to a report
#: cannot quietly start publishing something else.
BLOCK_KEYS = {
    "redaction": ("pages", "pages_redacted", "regions", "words_removed",
                  "paths", "per_page", "method", "irreversible", "note"),
    # Requested and applied are both published because the difference
    # between them is the operator's answer to "did the scanner do what I
    # asked?" (F-SCAN-004). Neither contains document content.
    "acquisition": ("device_id", "device_name", "hardware", "adapter",
                    "requested", "applied", "cancelled", "partial_reason",
                    "pages_acquired", "pages_requested", "review_status"),
}


def job_result_view(job: Job) -> dict:
    """The publishable part of a job's result. See RESULT_PUBLIC_KEYS."""
    import json as _json
    try:
        raw = _json.loads(job.result_json or "{}")
    except ValueError:
        return {}
    if not isinstance(raw, dict):
        return {}
    view = {key: raw[key] for key in RESULT_PUBLIC_KEYS if key in raw}
    for name in RESULT_PUBLIC_BLOCKS:
        block = raw.get(name)
        if isinstance(block, dict):
            allowed = BLOCK_KEYS.get(name, ())
            view[name] = {k: block[k] for k in allowed if k in block}
    return view


def serialize(job: Job) -> dict:
    return {"id": job.id, "type": job.type, "status": job.status,
            "progress": job.progress, "attempts": job.attempts,
            "error_code": job.error_code,
            # The artefact this job produced, reachable from the job itself.
            "result": job_result_view(job),
            "created_at": job.created_at.isoformat() if job.created_at else None}


@router.post("", status_code=202)
def create_job(body: CreateJobBody, request: Request,
               db: DbSession = Depends(get_db),
               session=Depends(require_permission("jobs.create"))):
    check_csrf(request, session)
    if body.type != "demo_progress":
        raise ApiError(422, "job.unsupported_type",
                       "Only demo_progress jobs exist in PH-04.01")
    idem = request.headers.get("idempotency-key")
    if idem:
        existing = db.scalar(select(Job).where(Job.idempotency_key == idem))
        if existing is not None:
            return serialize(existing)
    job = Job(workspace_id=session.workspace_id, type=body.type,
              idempotency_key=idem, created_by=session.user_id)
    db.add(job)
    db.flush()
    audit(db, "job.created", session.workspace_id, session.user_id, "job", job.id)
    db.commit()
    return serialize(job)


@router.get("/{job_id}")
def get_job(job_id: str, db: DbSession = Depends(get_db),
            session=Depends(require_permission("jobs.read"))):
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id:
        raise ApiError(404, "job.not_found", "Job not found")
    return serialize(job)


@router.get("/{job_id}/events")
async def job_events(job_id: str,
                     session=Depends(require_permission("jobs.read"))):
    async def stream():
        last = None
        for _ in range(120):
            with SessionLocal() as db:
                job = db.get(Job, job_id)
                if job is None or job.workspace_id != session.workspace_id:
                    yield 'event: error\ndata: {"code":"job.not_found"}\n\n'
                    return
                state = (job.status, job.progress)
                if state != last:
                    last = state
                    yield f"event: progress\ndata: {json.dumps(serialize(job))}\n\n"
                if job.status in ("succeeded", "failed", "cancelled"):
                    return
            await asyncio.sleep(0.5)
    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, request: Request, db: DbSession = Depends(get_db),
               session=Depends(require_permission("jobs.create"))):
    """Ask a job to stop. Resolves F-SCAN-010.

    This used to write ``cancelled`` -- a terminal status -- straight over a
    *running* job and commit. The handler was still inside its own work at
    that moment and had not yet written ``result_json``, so for as long as
    that took, the API reported a job that was finished and had no result.
    It was observed against scanner acquisition, where the very next read
    showed all five acquired pages: the pages were never lost, but a caller
    that believed the first read would have concluded they were.

    A running job therefore enters ``cancelling`` -- explicitly not
    terminal -- and only the worker writes ``cancelled``, after the handler
    has returned and its partial result has been committed. A queued job has
    no handler running and no result to settle, so it still goes straight to
    ``cancelled``.
    """
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id:
        raise ApiError(404, "job.not_found", "Job not found")
    if job.status == "queued":
        job.status = "cancelled"
        audit(db, "job.cancelled", session.workspace_id, session.user_id,
              "job", job.id)
        db.commit()
    elif job.status == "running":
        job.status = "cancelling"
        audit(db, "job.cancellation_requested", session.workspace_id,
              session.user_id, "job", job.id)
        db.commit()
    # Already cancelling, cancelled, succeeded or failed: nothing to do, and
    # saying so twice is not an error.
    return serialize(job)


@router.post("/{job_id}/retry", status_code=202)
def retry_job(job_id: str, request: Request, db: DbSession = Depends(get_db),
              session=Depends(require_permission("jobs.create"))):
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id:
        raise ApiError(404, "job.not_found", "Job not found")
    if job.status not in ("failed", "cancelled"):
        # "cancelling" lands here too: a job whose result has not settled
        # cannot be retried, because there is nothing stable to retry from.
        raise ApiError(409, "job.not_retryable", f"Job is {job.status}")
    retry = Job(workspace_id=job.workspace_id, type=job.type,
                payload_json=job.payload_json, created_by=session.user_id)
    db.add(retry)
    db.flush()
    audit(db, "job.retried", session.workspace_id, session.user_id, "job", retry.id)
    db.commit()
    return serialize(retry)
