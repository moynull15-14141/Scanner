import json
import logging
import threading
import time
from datetime import UTC, datetime

from sqlalchemy import select

from scaner.core.errors import ApiError
from scaner.db.models import Job, JobEvent
from scaner.db.session import SessionLocal

log = logging.getLogger("scaner.jobs")
_stop = threading.Event()


def _event(db, job, event, detail=None):
    db.add(JobEvent(job_id=job.id, event=event,
                    detail_json=json.dumps(detail or {})))


def run_demo_job(db, job: Job) -> None:
    """Demonstration job: proves queue, progress, events, completion."""
    steps = 10
    for i in range(1, steps + 1):
        time.sleep(0.25)
        job.progress = i * 100 // steps
        job.heartbeat_at = datetime.now(UTC)
        _event(db, job, "progress", {"progress": job.progress})
        db.commit()


def _scan_handler(db, job):
    from scaner.modules.scan.router import run_scan_job
    run_scan_job(db, job)


def _regions_handler(db, job):
    from scaner.modules.scan.router import run_regions_job
    run_regions_job(db, job)


def _a4_handler(db, job):
    from scaner.modules.scan.router import run_a4_job
    run_a4_job(db, job)


def _ocr_handler(db, job):
    from scaner.modules.ocr.router import run_ocr_job
    run_ocr_job(db, job)


def _extraction_handler(db, job):
    from scaner.modules.extraction.router import run_extraction_job
    run_extraction_job(db, job)


def _identity_handler(db, job):
    from scaner.modules.identity.router import run_identity_job
    run_identity_job(db, job)


def _pdf_handler(db, job):
    from scaner.modules.pdf.router import run_pdf_job
    run_pdf_job(db, job)


def _scanner_acquire_handler(db, job):
    from scaner.modules.scanner.router import run_acquisition_job
    run_acquisition_job(db, job)


HANDLERS = {"demo_progress": run_demo_job, "scan_process": _scan_handler,
            "scan_regions": _regions_handler, "scan_a4": _a4_handler,
            "ocr_extract": _ocr_handler, "extraction_run": _extraction_handler, "identity_extract": _identity_handler, "pdf_operation": _pdf_handler, "batch_recipe": lambda db, job: None,
            "scanner_acquire": _scanner_acquire_handler}


def recover_stale(db) -> int:
    """Re-queue jobs a dead worker left running; settle ones it left settling.

    A ``cancelling`` job whose worker died will never be settled by that
    worker, and re-queueing it would restart work the operator asked to
    stop. It settles as cancelled, keeping whatever partial result the
    handler had already committed (F-SCAN-010).
    """
    stale = db.scalars(select(Job).where(Job.status == "running")).all()
    for job in stale:
        job.status = "queued"
        job.progress = 0
        _event(db, job, "requeued_after_restart")
    settling = db.scalars(select(Job).where(Job.status == "cancelling")).all()
    for job in settling:
        job.status = "cancelled"
        _event(db, job, "cancelled", {"reason": "worker_restart"})
    if stale or settling:
        db.commit()
    return len(stale)


#: How often the retention sweep runs, in seconds (F-DATA-006).
SWEEP_INTERVAL_SECONDS = 300
_last_sweep = 0.0


def maybe_sweep(now: float | None = None) -> dict | None:
    """Run the expired-temporary sweep when the interval has elapsed.

    Resolves F-DATA-006: ``cleanup_expired_temporary`` existed but was reached
    only as a side effect of another document operation, so an expired
    temporary document that nobody touched persisted on disk indefinitely.
    """
    global _last_sweep
    now = time.monotonic() if now is None else now
    if now - _last_sweep < SWEEP_INTERVAL_SECONDS:
        return None
    _last_sweep = now
    try:
        from scaner.modules.admin.retention import sweep_expired_temporary
        with SessionLocal() as db:
            result = sweep_expired_temporary(db)
        if result["swept"]:
            log.info("temporary sweep removed %d document(s)", result["swept"])
        return result
    except Exception as exc:  # noqa: BLE001 - a sweep failure must not stop the worker
        log.warning("temporary sweep failed: %s", type(exc).__name__)
        return {"swept": 0, "error": type(exc).__name__}


def worker_loop() -> None:
    with SessionLocal() as db:
        recover_stale(db)
    while not _stop.is_set():
        maybe_sweep()
        with SessionLocal() as db:
            job = db.scalar(select(Job).where(Job.status == "queued")
                            .order_by(Job.created_at).limit(1))
            if job is None:
                _stop.wait(0.5)
                continue
            job.status = "running"
            job.attempts += 1
            job.heartbeat_at = datetime.now(UTC)
            _event(db, job, "started", {"attempt": job.attempts})
            db.commit()
            try:
                handler = HANDLERS.get(job.type)
                if handler is None:
                    raise ValueError(f"unknown job type {job.type}")
                handler(db, job)
                db.refresh(job)
                if job.status in ("cancelling", "cancelled"):
                    # The handler has returned and committed whatever it
                    # managed to produce, so the terminal status is written
                    # now and not by the cancel endpoint (F-SCAN-010). A
                    # reader that sees "cancelled" can therefore read the
                    # result in the same breath.
                    job.status = "cancelled"
                    _event(db, job, "cancelled")
                    db.commit()
                    continue
                job.status = "succeeded"
                job.progress = 100
                _event(db, job, "succeeded")
            except Exception as exc:  # noqa: BLE001 - recorded as error_code
                db.refresh(job)
                if job.status in ("cancelling", "cancelled"):
                    # Cancelled while the handler was raising. The handler
                    # has already written its partial result (the scanner
                    # handler does this before re-raising), so this settles
                    # as cancelled rather than being retried: a retry would
                    # restart work the operator asked to stop.
                    job.status = "cancelled"
                    _event(db, job, "cancelled",
                           {"raised": type(exc).__name__})
                    db.commit()
                    continue
                # A 4xx refusal is the handler's considered answer about this
                # input: retrying it cannot change the outcome. Retrying it
                # anyway burned three attempts on every rejected document and
                # buried the real reason behind a bare "ApiError".
                deterministic = isinstance(exc, ApiError) and \
                    400 <= getattr(exc, "status", 500) < 500
                job.error_code = (exc.code if deterministic
                                  else type(exc).__name__)
                if deterministic:
                    job.status = "failed"
                else:
                    job.status = ("queued" if job.attempts < job.max_attempts
                                  else "failed")
                _event(db, job, "failed",
                       {"error_code": job.error_code,
                        "retryable": not deterministic,
                        "message": getattr(exc, "title", "") if deterministic
                        else ""})
                log.warning("job failed", extra={"job_id": job.id})
            db.commit()


def start_worker() -> threading.Thread:
    _stop.clear()
    thread = threading.Thread(target=worker_loop, daemon=True, name="scaner-worker")
    thread.start()
    return thread


def stop_worker() -> None:
    _stop.set()
