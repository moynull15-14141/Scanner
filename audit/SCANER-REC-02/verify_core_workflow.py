#!/usr/bin/env python3
"""SCANER core synthetic workflow verification (REC-02 section 5).

Drives the required chain against a LIVE local HTTP server, not an in-process
test client, so the evidence reflects the service as an operator would use it:

    Import -> Scan correction -> OCR -> Field review -> Profile
           -> PDF operation -> Form filling

Synthetic fixtures only. No real document, no network destination, no
customer data. Intended to be re-runnable against an isolated data directory.

Usage:
    python verify_core_workflow.py [--base http://127.0.0.1:8765]

Exit code 0 when every step passes; 1 otherwise. Each step prints its own
PASS/FAIL line so a partial run is still legible evidence.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "src" / "feasibility" / "fixtures"
PASSWORD = "SyntheticWorkflowPassphrase!2026"  # synthetic, local-only
USERNAME = "rec02_workflow"

results: list[tuple[str, bool, str]] = []


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.csrf = ""
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(self, method: str, path: str, *, body=None, raw: bytes | None = None,
             expect=(200, 201, 202)):
        url = self.base + path
        headers = {}
        if self.csrf:
            headers["x-csrf-token"] = self.csrf
        if raw is not None:
            data, headers["Content-Type"] = raw, "application/octet-stream"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        else:
            data = None
        request = urllib.request.Request(url, data=data, headers=headers,
                                         method=method)
        try:
            with self.opener.open(request, timeout=120) as response:
                payload = response.read()
                status = response.status
        except urllib.error.HTTPError as exc:
            payload, status = exc.read(), exc.code
        if status not in expect:
            raise RuntimeError(
                f"{method} {path} -> {status}: {payload[:400].decode(errors='replace')}")
        if not payload:
            return {}
        try:
            return json.loads(payload)
        except ValueError:
            return {"_bytes": payload}

    def get(self, p, **kw):
        return self.call("GET", p, **kw)

    def post(self, p, **kw):
        return self.call("POST", p, **kw)

    def put(self, p, **kw):
        return self.call("PUT", p, **kw)

    def wait_job(self, job_id: str, timeout: float = 180) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.get(f"/api/v1/jobs/{job_id}")
            if job["status"] in ("succeeded", "failed"):
                return job
            time.sleep(0.4)
        raise RuntimeError(f"job {job_id} did not finish within {timeout}s")


def step(name: str):
    def decorator(fn):
        def wrapper(*a, **kw):
            started = time.time()
            try:
                detail = fn(*a, **kw) or ""
                took = time.time() - started
                print(f"PASS  {name}  ({took:.1f}s) {detail}")
                results.append((name, True, detail))
                return detail
            except Exception as exc:  # noqa: BLE001
                took = time.time() - started
                print(f"FAIL  {name}  ({took:.1f}s) {exc}")
                results.append((name, False, str(exc)))
                raise
        return wrapper
    return decorator


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8765")
    args = parser.parse_args()
    api = Api(args.base)

    if not FIXTURES.exists():
        print(f"FAIL  fixtures missing at {FIXTURES}")
        return 1

    print(f"SCANER core workflow verification against {args.base}")
    print(f"Fixtures: {FIXTURES}\n")

    state: dict = {}

    @step("0. authenticate")
    def authenticate():
        if api.get("/api/v1/auth/setup-status")["needs_setup"]:
            api.post("/api/v1/auth/setup", body={
                "username": USERNAME, "display_name": "REC-02 Workflow",
                "password": PASSWORD,
                "workspace_name": "REC-02 Synthetic Workspace"})
        login = api.post("/api/v1/auth/login", body={
            "username": USERNAME, "password": PASSWORD})
        api.csrf = login["csrf_token"]
        return f"role={login.get('role', '?')}"

    @step("1. import (immutable original)")
    def import_document():
        source = FIXTURES / "identity-synthetic/01_passport_clean.png"
        doc = api.post("/api/v1/documents", raw=source.read_bytes())
        state["passport"] = doc["id"]
        integrity = api.get(f"/api/v1/documents/{doc['id']}/integrity")
        return (f"document={doc['id'][:8]} "
                f"sha256={str(integrity.get('sha256_plaintext', ''))[:12]}...")

    @step("2. scan correction (detect -> job -> save)")
    def scan_correction():
        detect = api.post("/api/v1/scan/detect",
                          body={"document_id": state["passport"]})
        job = api.post("/api/v1/scan/jobs",
                       body={"document_id": state["passport"]})
        finished = api.wait_job(job["id"])
        if finished["status"] != "succeeded":
            raise RuntimeError(f"scan job failed: {finished}")
        saved = api.post(f"/api/v1/scan/jobs/{job['id']}/save",
                         body={"storage_area": "persistent"})
        state["corrected"] = saved.get("document_id", state["passport"])
        corners = detect.get("corners") or detect.get("quad") or "n/a"
        return f"corrected={str(state['corrected'])[:8]} corners={corners}"

    @step("3. OCR (ben+eng, local Tesseract)")
    def run_ocr():
        job = api.post("/api/v1/ocr/jobs", body={
            "document_id": state["passport"], "language": "ben+eng"})
        finished = api.wait_job(job["id"])
        if finished["status"] != "succeeded":
            raise RuntimeError(f"ocr job failed: {finished}")
        result = json.loads(finished.get("result_json") or "{}") \
            if isinstance(finished.get("result_json"), str) else finished
        ocr_id = (result.get("ocr_result_id")
                  or finished.get("result", {}).get("ocr_result_id"))
        if not ocr_id:
            detail = api.get("/api/v1/ocr/results")
            ocr_id = detail["results"][0]["id"]
        state["ocr"] = ocr_id
        text = api.get(f"/api/v1/ocr/results/{ocr_id}")
        words = text.get("words") or []
        return f"ocr_result={str(ocr_id)[:8]} words={len(words)}"

    @step("4. field review (identity resolve -> human verify)")
    def field_review():
        job = api.post("/api/v1/identity/jobs", body={
            "document_type": "passport_like", "ocr_result_id": state["ocr"]})
        finished = api.wait_job(job["id"])
        if finished["status"] != "succeeded":
            raise RuntimeError(f"identity job failed: {finished}")
        listing = api.get("/api/v1/identity/results")
        identity_id = listing["results"][0]["id"]
        identity = api.get(f"/api/v1/identity/results/{identity_id}")
        verifications = []
        for key, field in identity["fields"].items():
            value = field.get("resolved_value") or field.get("resolved") or (
                field["alternatives"][0] if field.get("alternatives") else None)
            if value:
                verifications.append({"field_id": key, "action": "verified",
                                      "value": str(value)})
        api.put(f"/api/v1/identity/results/{identity_id}/verify",
                body={"verifications": verifications})
        state["identity"] = identity_id
        state["verifications"] = verifications
        return f"identity={identity_id[:8]} verified_fields={len(verifications)}"

    @step("5. profile from verified identity + readiness")
    def build_profile():
        profile = api.post("/api/v1/profiles/from-identity", body={
            "identity_result_id": state["identity"],
            "justifications": {v["field_id"]: "REC-02 synthetic verification"
                               for v in state["verifications"]}})
        state["profile"] = profile["id"]
        readiness = api.get(f"/api/v1/profiles/{profile['id']}/readiness")
        eligible = sum(1 for f in readiness.get("fields", [])
                       if f.get("eligible"))
        return (f"profile={profile['id'][:8]} "
                f"eligible={eligible}/{len(readiness.get('fields', []))}")

    @step("6. PDF operation (image_to_pdf)")
    def pdf_operation():
        job = api.post("/api/v1/pdf/jobs", body={
            "operation": "image_to_pdf",
            "sources": [{"document_id": state["passport"]}],
            "title": "REC-02 synthetic PDF",
            "storage_area": "persistent"})
        finished = api.wait_job(job["id"])
        if finished["status"] != "succeeded":
            raise RuntimeError(f"pdf job failed: {finished}")
        pending = api.call("GET", f"/api/v1/pdf/jobs/{job['id']}/pending-preview",
                           expect=(200, 404, 409))
        document_id = None
        if "_bytes" in pending or pending:
            confirmed = api.call("POST", f"/api/v1/pdf/jobs/{job['id']}/confirm",
                                 expect=(200, 404, 409))
            document_id = confirmed.get("document_id")
        state["pdf"] = document_id
        return f"pdf_document={str(document_id)[:8] if document_id else 'inline'}"

    @step("7. form filling (verified-only, preview -> confirm)")
    def form_filling():
        for key, value in (("full_name", "ARIF CHOWDHURY"),
                           ("date_of_birth", "1990-01-15"),
                           ("service_choice", "travel"),
                           ("consent_given", "yes"),
                           ("unverified_note", "must not be filled")):
            api.post(f"/api/v1/profiles/{state['profile']}/fields",
                     body={"field_key": key, "value": value, "scope": "person"})
        detail = api.get(f"/api/v1/profiles/{state['profile']}")
        for field in detail["fields"]:
            if field["field_key"] != "unverified_note":
                api.post(
                    f"/api/v1/profiles/{state['profile']}/fields/"
                    f"{field['id']}/verify",
                    body={"justification": "REC-02 synthetic verification"})
        form = api.post("/api/v1/documents", raw=(
            FIXTURES / "pdf-synthetic/acroform_synthetic.pdf").read_bytes())
        discovered = api.get(f"/api/v1/forms/discover/{form['id']}")
        template = api.post("/api/v1/forms/templates", body={
            "name": "REC-02 synthetic service form",
            "mappings": [
                {"target": "full_name", "source_key": "full_name"},
                {"target": "date_of_birth", "source_key": "date_of_birth",
                 "transform": "date_dmy"},
                {"target": "service", "source_key": "service_choice",
                 "transform": "option"},
                {"target": "consent", "source_key": "consent_given",
                 "transform": "checkbox"},
                {"target": "notes", "source_key": "unverified_note"},
            ]})
        body = {"profile_id": state["profile"], "template_id": template["id"],
                "document_id": form["id"]}
        preview = api.post("/api/v1/forms/preview", body=body)
        # Unverified data must never be proposed.
        if "notes" in preview.get("proposed", {}):
            raise RuntimeError("unverified field was proposed for filling")
        stale = api.call("POST", "/api/v1/forms/confirm",
                         body={**body, "binding": "stale"},
                         expect=(409,))
        confirmed = api.post("/api/v1/forms/confirm",
                             body={**body, "binding": preview["binding"]})
        filled = api.call(
            "GET", f"/api/v1/documents/{confirmed['document_id']}/download",
            expect=(200,))
        size = len(filled.get("_bytes", b""))
        return (f"fields={len(discovered.get('fields', []))} "
                f"proposed={len(preview.get('proposed', {}))} "
                f"blocked={len(preview.get('blocked', []))} "
                f"stale_rejected=409 output_bytes={size}")

    steps = [authenticate, import_document, scan_correction, run_ocr,
             field_review, build_profile, pdf_operation, form_filling]
    for fn in steps:
        try:
            fn()
        except Exception:
            break

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(steps)} steps passed "
          f"({len(results)} attempted)")
    return 0 if passed == len(steps) else 1


if __name__ == "__main__":
    sys.exit(main())
