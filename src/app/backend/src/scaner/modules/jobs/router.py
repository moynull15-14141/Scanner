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


def serialize(job: Job) -> dict:
    return {"id": job.id, "type": job.type, "status": job.status,
            "progress": job.progress, "attempts": job.attempts,
            "error_code": job.error_code,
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
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id:
        raise ApiError(404, "job.not_found", "Job not found")
    if job.status in ("queued", "running"):
        job.status = "cancelled"
        audit(db, "job.cancelled", session.workspace_id, session.user_id,
              "job", job.id)
        db.commit()
    return serialize(job)


@router.post("/{job_id}/retry", status_code=202)
def retry_job(job_id: str, request: Request, db: DbSession = Depends(get_db),
              session=Depends(require_permission("jobs.create"))):
    check_csrf(request, session)
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id:
        raise ApiError(404, "job.not_found", "Job not found")
    if job.status not in ("failed", "cancelled"):
        raise ApiError(409, "job.not_retryable", f"Job is {job.status}")
    retry = Job(workspace_id=job.workspace_id, type=job.type,
                payload_json=job.payload_json, created_by=session.user_id)
    db.add(retry)
    db.flush()
    audit(db, "job.retried", session.workspace_id, session.user_id, "job", retry.id)
    db.commit()
    return serialize(retry)
