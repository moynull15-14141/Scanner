import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base, Job  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402

FIX = Path(__file__).resolve().parents[3] / "feasibility/fixtures"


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


def wait(client, job_id):
    for _ in range(80):
        if client.get(f"/api/v1/jobs/{job_id}").json()["status"] in (
                "succeeded", "failed"):
            break
        time.sleep(0.3)
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        return job.status, json.loads(job.result_json or "{}")


def test_end_to_end(client):
    # import -> OCR -> identity -> profile -> case -> PDF fill -> extension
    passport = client.post(
        "/api/v1/documents",
        content=(FIX / "identity-synthetic/01_passport_clean.png").read_bytes(),
        params={"filename": "passport.png", "title": "Synthetic passport"}
    ).json()
    job_id = client.post("/api/v1/ocr/jobs", json={
        "document_id": passport["id"], "language": "ben+eng"}).json()["id"]
    status, result = wait(client, job_id)
    assert status == "succeeded"
    job_id = client.post("/api/v1/identity/jobs", json={
        "document_type": "passport_like",
        "ocr_result_id": result["ocr_result_id"]}).json()["id"]
    status, result = wait(client, job_id)
    assert status == "succeeded"
    identity = client.get(
        f"/api/v1/identity/results/{result['identity_result_id']}").json()
    verifications = []
    for key, field in identity["fields"].items():
        value = field.get("resolved_value") or field.get("resolved") or (
            field["alternatives"][0] if field.get("alternatives") else None)
        if value:
            verifications.append({"field_id": key, "action": "verified",
                                  "value": str(value)})
    client.put(
        f"/api/v1/identity/results/{result['identity_result_id']}/verify",
        json={"verifications": verifications})
    profile = client.post("/api/v1/profiles/from-identity", json={
        "identity_result_id": result["identity_result_id"],
        "justifications": {v["field_id"]: "synthetic e2e" for v in verifications}})
    assert profile.status_code in (200, 201), profile.text
    profile = profile.json()
    # case grouping + checklist
    case = client.post("/api/v1/cases", json={
        "title": "Synthetic case", "profile_id": profile["id"],
        "document_ids": [passport["id"]],
        "checklist": [{"item": "passport", "done": True},
                      {"item": "form", "done": False}]})
    assert case.status_code == 201, case.text
    assert client.get("/api/v1/cases").json()["cases"]
    # scoped extension token issue/revoke
    token = client.post("/api/v1/forms/extension/token").json()
    # Scopes are now the shared autofill scopes used by every integration
    # client, not an extension-private namespace.
    assert set(token["scope"].split(",")) == {
        "autofill:confirm", "autofill:discover", "autofill:preview"}
    assert token["token_id"]
    assert client.post(
        "/api/v1/forms/extension/token/revoke").json()["revoked"] >= 1
    # unauthorized request blocked
    with TestClient(app) as anon:
        assert anon.get("/api/v1/cases").status_code in (401, 403)


def test_native_host_protocol():
    """The host frames its replies, and names the real cause of a refusal.

    This test used to accept only ``not_authenticated``. That was the answer
    the prototype gave to *every* unroutable action, which is F-BRW-003: the
    worker sent actions the endpoint table did not know, each came back as an
    authentication problem, and anybody debugging it went looking at tokens.
    Accepting that string kept the wrong diagnosis pinned in place.

    Two things are asserted now. The framing still works -- a length-prefixed
    message in, a length-prefixed JSON reply out, nothing else on stdout. And
    the refusal names what is actually wrong: run with no caller origin, the
    host declines the caller; told to do something it does not route, it says
    so.
    """
    host = Path(__file__).resolve().parents[2] / \
        "extension/native-host/scaner_host.py"

    def ask(message, argv=(), env=None):
        payload = json.dumps(message).encode()
        proc = subprocess.run(
            [sys.executable, str(host), *argv],
            input=struct.pack("=I", len(payload)) + payload,
            capture_output=True, timeout=30,
            env={**os.environ, **(env or {})})
        assert len(proc.stdout) >= 4, proc.stderr[:400]
        length = struct.unpack("=I", proc.stdout[:4])[0]
        body = proc.stdout[4:4 + length]
        # Nothing may follow the framed message: stray output on stdout
        # corrupts the channel for every later message.
        assert len(proc.stdout) == 4 + length
        return json.loads(body)

    # No caller origin at all: the host must refuse to serve an unverified
    # caller, and say that is why.
    refusal = ask({"action": "status"})
    assert refusal["error"] in ("caller_origin_missing", "caller_not_allowed",
                               "host_manifest_unreadable",
                               "host_manifest_wildcard_origin")
    assert refusal.get("hint"), "a refusal must tell the operator what to do"

    # With the caller check stood down, an action it does not route is
    # reported as exactly that -- not as an authentication failure.
    unknown = ask({"action": "definitely-not-an-action"},
                  env={"SCANER_HOST_ALLOW_NO_CALLER": "1"})
    assert unknown["error"] == "unknown_action"
