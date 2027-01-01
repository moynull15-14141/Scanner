"""A cancelled job has its result (REC-08, F-SCAN-010).

The defect was registered in REC-07 and not fixed there. The cancel
endpoint wrote ``cancelled`` -- a terminal status -- over a running job and
committed, while the handler was still inside its own work and had not yet
written ``result_json``. For as long as that took, the API reported a job
that was finished and had no result; the next read showed every acquired
page. The pages were never lost, but a caller that believed the first read
would have concluded they were, which is exactly what section 16 forbids.

These tests assert the shape of the fix rather than its timing: a terminal
``cancelled`` always carries a stable result, and the settling window is
visible as a distinct, explicitly non-terminal ``cancelling`` status.
"""
import os
import time

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.scanner import adapters  # noqa: E402

TERMINAL = ("succeeded", "failed", "cancelled")


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": "synthetic-test-password",
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


def _workspace_id(db):
    from sqlalchemy import select

    from scaner.db.models import Workspace

    workspace = db.scalar(select(Workspace))
    assert workspace is not None, "setup created a workspace"
    return workspace.id


def _published(client):
    devices = client.get("/api/v1/scanner/devices").json()
    synthetic = [d for d in devices["devices"]
                 if d["device_id"] == adapters.SyntheticAdapter.DEVICE_ID]
    assert synthetic, "the built-in test device is always present"
    caps = client.get("/api/v1/scanner/capabilities",
                      params={"device_id": synthetic[0]["device_id"]}).json()
    return dict(synthetic[0], max_pages=caps.get("max_pages"))


def test_cancelling_is_not_terminal_and_settles_with_a_result(client):
    device = _published(client)
    started = client.post("/api/v1/scanner/acquisitions", json={
        "device_id": device["device_id"], "source": "adf",
        "pages": int(device.get("max_pages") or 5)})
    assert started.status_code == 202, started.text
    job_id = started.json()["job_id"]

    # Cancel only once the handler is genuinely inside its work. Cancelling
    # a queued job is a different path, covered below.
    deadline = time.time() + 30
    while time.time() < deadline:
        body = client.get(f"/api/v1/jobs/{job_id}").json()
        if body["status"] == "running" and body["progress"] > 0:
            break
        if body["status"] in TERMINAL:
            pytest.skip("acquisition finished before it could be cancelled")
        time.sleep(0.02)
    else:
        raise AssertionError("acquisition never started running")

    cancelled = client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    # The request is acknowledged as a request, not as a finished job.
    assert cancelled.json()["status"] == "cancelling"
    assert cancelled.json()["status"] not in TERMINAL

    # Every read from here either shows the settling state, or shows a
    # terminal state that already has its result. There is no read that
    # shows a finished job with nothing in it -- which is the defect.
    settled = None
    deadline = time.time() + 30
    while time.time() < deadline:
        body = client.get(f"/api/v1/jobs/{job_id}").json()
        if body["status"] in TERMINAL:
            assert body["result"], (
                "a terminal status was published before its result existed: "
                f"{body}")
            settled = body
            break
        assert body["status"] == "cancelling", body
        time.sleep(0.02)
    assert settled is not None, "the cancelled job never settled"
    assert settled["status"] == "cancelled"

    acquisition = settled["result"]["acquisition"]
    assert acquisition["cancelled"] is True
    assert acquisition["partial_reason"] == "cancelled_by_operator"
    # The pages that were acquired before the operator stopped it are still
    # there, and the count agrees with the documents actually stored.
    assert acquisition["pages_acquired"] == len(settled["result"]["document_ids"])
    assert acquisition["pages_acquired"] >= 1
    assert acquisition["pages_acquired"] < acquisition["pages_requested"]
    for document_id in settled["result"]["document_ids"]:
        assert client.get(f"/api/v1/documents/{document_id}").status_code == 200


def test_a_queued_job_cancels_straight_to_terminal(client):
    """No handler is running, so there is nothing to settle.

    This is why the fix is not simply "never write cancelled from the
    endpoint": a queued job that entered ``cancelling`` would wait for a
    worker that is never going to pick it up.
    """
    from scaner.db.models import Job
    from scaner.db.session import SessionLocal

    db = SessionLocal()
    try:
        workspace = _workspace_id(db)
        job = Job(workspace_id=workspace, type="ocr_extract",
                  payload_json="{}", status="queued")
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()

    body = client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert body.status_code == 200, body.text
    assert body.json()["status"] == "cancelled"


def test_cancelling_twice_is_not_an_error(client):
    from scaner.db.models import Job
    from scaner.db.session import SessionLocal

    db = SessionLocal()
    try:
        workspace = _workspace_id(db)
        job = Job(workspace_id=workspace, type="ocr_extract",
                  payload_json="{}", status="queued")
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()

    assert client.post(f"/api/v1/jobs/{job_id}/cancel").json()["status"] \
        == "cancelled"
    again = client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert again.status_code == 200
    assert again.json()["status"] == "cancelled"


def test_a_settling_job_cannot_be_retried(client):
    """Retrying a job whose result has not settled has nothing to retry from."""
    from scaner.db.models import Job
    from scaner.db.session import SessionLocal

    db = SessionLocal()
    try:
        workspace = _workspace_id(db)
        job = Job(workspace_id=workspace, type="ocr_extract",
                  payload_json="{}", status="cancelling")
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()

    refused = client.post(f"/api/v1/jobs/{job_id}/retry")
    assert refused.status_code == 409
    assert refused.json()["code"] == "job.not_retryable"


def test_a_worker_restart_settles_a_job_left_cancelling(client):
    """A dead worker must not leave a cancellation suspended for ever.

    Re-queueing it would restart work the operator asked to stop, so it
    settles as cancelled and keeps whatever the handler had committed.
    """
    import json

    from scaner.db.models import Job
    from scaner.db.session import SessionLocal
    from scaner.modules.jobs.worker import recover_stale

    db = SessionLocal()
    try:
        workspace = _workspace_id(db)
        job = Job(workspace_id=workspace, type="scanner_acquire",
                  payload_json="{}", status="cancelling",
                  result_json=json.dumps({"document_ids": ["x"]}))
        db.add(job)
        db.commit()
        job_id = job.id

        recover_stale(db)
        db.expire_all()
        settled = db.get(Job, job_id)
        assert settled.status == "cancelled"
        # The partial result survived the restart.
        assert json.loads(settled.result_json)["document_ids"] == ["x"]
    finally:
        db.close()
