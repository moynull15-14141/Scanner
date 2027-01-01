"""The second factor is reachable and reports itself (REC-08 Phase M).

Section 17 of the brief says: "Audit the existing MFA capability and release
gate. Do not mark it closed without policy and runtime evidence."

The audit found the capability complete on the server since REC-03 and
entirely absent from the interface: ``grep -rn mfa src/app/frontend/src``
matched nothing. Two consequences were provable rather than theoretical:

* ``GET /auth/me`` did not report that the session still owed a second
  factor, so the interface could not know to ask for one.
* Because the interface then rendered the full shell and immediately called
  ``/system/info`` -- which ``require_permission`` refuses with
  ``auth.mfa_required`` -- a correct password returned the operator to the
  login form, for ever. That is F-MFA-001.

These tests pin the contract the interface now depends on. They do not claim
that MFA is *required*: no workspace or role policy in SCANER can compel
enrolment, which is asserted here as the fact it is, so that a later change
making it mandatory has to change this test deliberately.
"""
import os

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base  # noqa: E402
from scaner.db.session import engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.identity_access import mfa  # noqa: E402

PASSWORD = "synthetic-test-password"


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": PASSWORD,
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": PASSWORD})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


@pytest.fixture
def clean_mfa(client):
    """This account starts and ends this test with no second factor."""
    me = client.get("/api/v1/auth/me").json()
    client.post("/api/v1/auth/mfa/reset", json={"user_id": me["user"]["id"]})
    yield me
    client.post("/api/v1/auth/mfa/reset", json={"user_id": me["user"]["id"]})


def test_me_reports_no_outstanding_factor_when_none_is_enrolled(
        client, clean_mfa):
    me = client.get("/api/v1/auth/me").json()
    assert me["mfa_required"] is False
    # The interface needs the account's own id to call the reset endpoint,
    # and it was not in this payload either.
    assert me["user"]["id"]


def test_me_reports_the_outstanding_factor_and_then_its_satisfaction(
        client, clean_mfa):
    secret = client.post("/api/v1/auth/mfa/enroll").json()["secret"]
    assert client.post("/api/v1/auth/mfa/confirm",
                       json={"code": mfa.totp_at(secret)}).status_code == 200

    with TestClient(app) as second:
        login = second.post("/api/v1/auth/login", json={
            "username": "admin", "password": PASSWORD}).json()
        second.headers["x-csrf-token"] = login["csrf_token"]
        assert login["mfa_required"] is True

        # The contract the challenge screen rests on: /auth/me answers, and
        # says the factor is outstanding.
        me = second.get("/api/v1/auth/me")
        assert me.status_code == 200, me.text
        assert me.json()["mfa_required"] is True

        # And the reason the interface must not call anything else first.
        info = second.get("/api/v1/system/info")
        assert info.status_code == 401
        assert info.json()["code"] == "auth.mfa_required"

        import time
        ok = second.post("/api/v1/auth/mfa/verify", json={
            "code": mfa.totp_at(secret, time.time() + mfa.STEP_SECONDS)})
        assert ok.status_code == 200, ok.text

        assert second.get("/api/v1/auth/me").json()["mfa_required"] is False
        assert second.get("/api/v1/system/info").status_code == 200


def test_status_endpoint_carries_what_the_panel_displays(client, clean_mfa):
    before = client.get("/api/v1/auth/mfa/status").json()
    assert before["state"] == "not_enrolled"
    assert before["enabled"] is False

    secret = client.post("/api/v1/auth/mfa/enroll").json()["secret"]
    pending = client.get("/api/v1/auth/mfa/status").json()
    assert pending["state"] == "pending"
    assert pending["enabled"] is False

    codes = client.post("/api/v1/auth/mfa/confirm",
                        json={"code": mfa.totp_at(secret)}
                        ).json()["recovery_codes"]
    after = client.get("/api/v1/auth/mfa/status").json()
    assert after["enabled"] is True
    assert after["state"] == "active"
    assert after["recovery_codes_remaining"] == len(codes)
    assert after["confirmed_at"]
    assert after["locked_out"] is False


def test_enrolment_is_opt_in_and_nothing_requires_it(client, clean_mfa):
    """The release gate, stated as a test rather than as a claim.

    REC-08 does not close F-SEC-003's gate. There is no setting, role rule
    or workspace policy that makes a second factor mandatory: an account
    with none signs in on a password alone. If that changes, this test must
    be changed with it, deliberately.
    """
    settings = client.get("/api/v1/admin/settings").json()["settings"]
    assert not [k for k in settings if "mfa" in k or "factor" in k]

    with TestClient(app) as fresh:
        login = fresh.post("/api/v1/auth/login", json={
            "username": "admin", "password": PASSWORD})
        assert login.status_code == 200
        assert login.json()["mfa_required"] is False
        fresh.headers["x-csrf-token"] = login.json()["csrf_token"]
        # Full authorisation, with no second factor anywhere in the picture.
        assert fresh.get("/api/v1/system/info").status_code == 200


def test_job_actions_are_authorized_server_side(client):
    """The Jobs workspace offers cancel and retry to admin and operator.

    Section 17 asks for authorized actions. The interface hides the controls
    from a viewer; this asserts the part that matters -- that hiding them is
    not what enforces it.
    """
    created = client.post("/api/v1/admin/users", json={
        "username": "viewer-jobs", "display_name": "Viewer",
        "password": PASSWORD, "role": "viewer"})
    assert created.status_code in (201, 409), created.text

    job = client.post("/api/v1/jobs",
                      json={"type": "demo_progress", "payload": {}})
    assert job.status_code in (202, 201), job.text
    job_id = job.json()["id"]

    with TestClient(app) as viewer:
        r = viewer.post("/api/v1/auth/login", json={
            "username": "viewer-jobs", "password": PASSWORD})
        assert r.status_code == 200, r.text
        viewer.headers["x-csrf-token"] = r.json()["csrf_token"]

        # It can see the list -- that is what "viewer" means.
        assert viewer.get("/api/v1/system/jobs").status_code == 200
        for action in ("cancel", "retry"):
            refused = viewer.post(f"/api/v1/jobs/{job_id}/{action}")
            assert refused.status_code == 403, (action, refused.text)
            assert refused.json()["code"] == "auth.forbidden"
