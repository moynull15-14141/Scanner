"""C37 — processing metrics and reporting, measured from job history.

Why this exists
---------------
C37 ("search observability and reporting") stood at 0.50 with "add processing
metrics and reporting views" outstanding. The existing endpoints list jobs and
audit records; neither answers the questions an operator actually has:

* how often does processing fail, and at what?
* how long does a document take to get through a stage?
* what is failing right now, and is it the same thing failing repeatedly?

Those are the questions that turn "something is wrong" into a decision.

What is counted, and what is not
--------------------------------
Everything is derived from the workspace's own `jobs` and `job_events` rows.
Nothing is sampled, estimated or smoothed. A window with no jobs reports no
jobs rather than a zero rate, because a 0% failure rate over no work reads as
reassurance and is not.

Durations are measured from the job's "started" event to its terminal event,
so a job that waited in the queue is not charged for the wait. Jobs without
both events are counted as unmeasurable and reported as such, not dropped:
silently excluding the awkward rows is how a metric starts lying.

No document content, filename or field value appears in any metric. A job's
type and status are structural; its payload is not read.
"""
from __future__ import annotations

import datetime as dt
import json

from sqlalchemy import select

#: Windows offered for reporting. Anything else is refused rather than
#: silently clamped, so a caller asking for 90 days learns it is not
#: supported instead of receiving 30 days labelled as 90.
WINDOWS = {"24h": 1, "7d": 7, "30d": 30}

TERMINAL = ("succeeded", "failed", "cancelled")


def _percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile. No interpolation: with a handful of jobs an
    interpolated p95 invents a number no job ever took."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1,
                       int(round(fraction * len(ordered) + 0.5)) - 1))
    return round(ordered[index], 3)


def _durations(db, job_ids: list[str]) -> dict[str, float]:
    """Seconds from "started" to the terminal event, per job."""
    from scaner.db.models import JobEvent

    if not job_ids:
        return {}
    started: dict[str, dt.datetime] = {}
    ended: dict[str, dt.datetime] = {}
    rows = db.scalars(select(JobEvent).where(JobEvent.job_id.in_(job_ids))).all()
    for row in rows:
        if row.created_at is None:
            continue
        if row.event == "started":
            # A retried job starts more than once; the first start is when
            # the work actually began from the operator's point of view.
            if row.job_id not in started or row.created_at < started[row.job_id]:
                started[row.job_id] = row.created_at
        elif row.event in TERMINAL:
            if row.job_id not in ended or row.created_at > ended[row.job_id]:
                ended[row.job_id] = row.created_at
    out: dict[str, float] = {}
    for job_id, begin in started.items():
        finish = ended.get(job_id)
        if finish is None or finish < begin:
            continue
        out[job_id] = (finish - begin).total_seconds()
    return out


def _failure_detail(db, job_ids: list[str]) -> dict[str, bool]:
    """Which failed jobs were deterministic refusals rather than faults.

    A document the system correctly refused is not the same event as a
    document it tried and failed to process, and an operator who cannot tell
    them apart will either chase phantom faults or ignore real ones.
    """
    from scaner.db.models import JobEvent

    if not job_ids:
        return {}
    retryable: dict[str, bool] = {}
    rows = db.scalars(select(JobEvent).where(
        JobEvent.job_id.in_(job_ids), JobEvent.event == "failed")).all()
    for row in rows:
        try:
            detail = json.loads(row.detail_json or "{}")
        except ValueError:
            continue
        if "retryable" in detail:
            retryable[row.job_id] = bool(detail["retryable"])
    return retryable


def processing_metrics(db, workspace_id: str, window: str = "7d") -> dict:
    """Processing health for one workspace over one window."""
    from scaner.core.errors import ApiError
    from scaner.db.models import Job

    if window not in WINDOWS:
        raise ApiError(
            422, "metrics.unsupported_window",
            f"Window must be one of {sorted(WINDOWS)}; got {window!r}. "
            f"A longer window is not silently substituted.")

    now = dt.datetime.now(dt.UTC)
    since = now - dt.timedelta(days=WINDOWS[window])
    # Stored timestamps are naive UTC in this schema.
    since_naive = since.replace(tzinfo=None)

    jobs = db.scalars(select(Job).where(
        Job.workspace_id == workspace_id,
        Job.created_at >= since_naive)).all()

    if not jobs:
        return {
            "window": window, "since": since.isoformat(),
            "measured_at": now.isoformat(),
            "total": 0,
            "note": ("No jobs were created in this window. A failure rate is "
                     "not reported for no work, because 0% over nothing "
                     "reads as reassurance and is not."),
            "by_status": {}, "by_type": [], "failures": [],
            "duration_seconds": None,
        }

    by_status: dict[str, int] = {}
    for job in jobs:
        by_status[job.status] = by_status.get(job.status, 0) + 1

    ids = [job.id for job in jobs]
    durations = _durations(db, ids)
    retryable = _failure_detail(db, ids)

    # --- per type -----------------------------------------------------
    types: dict[str, dict] = {}
    for job in jobs:
        bucket = types.setdefault(job.type, {
            "type": job.type, "total": 0, "succeeded": 0, "failed": 0,
            "cancelled": 0, "in_flight": 0, "retried": 0,
            "_durations": [],
        })
        bucket["total"] += 1
        if job.status in ("succeeded", "failed", "cancelled"):
            bucket[job.status] += 1
        else:
            bucket["in_flight"] += 1
        if (job.attempts or 0) > 1:
            bucket["retried"] += 1
        if job.id in durations:
            bucket["_durations"].append(durations[job.id])

    per_type = []
    for bucket in types.values():
        measured = bucket.pop("_durations")
        settled = bucket["succeeded"] + bucket["failed"] + bucket["cancelled"]
        bucket["failure_rate"] = (round(bucket["failed"] / settled, 4)
                                  if settled else None)
        bucket["measured_jobs"] = len(measured)
        bucket["unmeasurable_jobs"] = bucket["total"] - len(measured)
        bucket["median_seconds"] = _percentile(measured, 0.5)
        bucket["p95_seconds"] = _percentile(measured, 0.95)
        bucket["slowest_seconds"] = round(max(measured), 3) if measured else None
        per_type.append(bucket)
    per_type.sort(key=lambda item: (-item["total"], item["type"]))

    # --- failures, grouped by what actually went wrong ------------------
    failures: dict[tuple, dict] = {}
    for job in jobs:
        if job.status != "failed":
            continue
        code = job.error_code or "unknown"
        key = (job.type, code)
        entry = failures.setdefault(key, {
            "type": job.type, "error_code": code, "count": 0,
            "attempts_spent": 0,
            "deterministic_refusal": retryable.get(job.id) is False,
        })
        entry["count"] += 1
        entry["attempts_spent"] += (job.attempts or 0)
    ranked = sorted(failures.values(),
                    key=lambda item: (-item["count"], item["error_code"]))

    settled_total = sum(by_status.get(status, 0) for status in TERMINAL)
    all_measured = list(durations.values())

    return {
        "window": window,
        "since": since.isoformat(),
        "measured_at": now.isoformat(),
        "total": len(jobs),
        "settled": settled_total,
        "in_flight": len(jobs) - settled_total,
        "by_status": by_status,
        "failure_rate": (round(by_status.get("failed", 0) / settled_total, 4)
                         if settled_total else None),
        "retry_rate": (round(sum(1 for j in jobs if (j.attempts or 0) > 1)
                             / len(jobs), 4)),
        "duration_seconds": {
            "measured_jobs": len(all_measured),
            "unmeasurable_jobs": len(jobs) - len(all_measured),
            "median": _percentile(all_measured, 0.5),
            "p95": _percentile(all_measured, 0.95),
            "slowest": round(max(all_measured), 3) if all_measured else None,
            "note": ("Measured from the job's first 'started' event to its "
                     "terminal event, so queue wait is excluded. Jobs "
                     "missing either event are counted as unmeasurable "
                     "rather than dropped."),
        },
        "by_type": per_type,
        "failures": ranked,
        "scope": {
            "workspace_scoped": True,
            "content_excluded": ("Job type, status, attempts and error code "
                                 "only. No payload, filename, field value or "
                                 "document content is read."),
        },
    }
