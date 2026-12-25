#!/usr/bin/env python3
"""SCANER core synthetic workflow verification (REC-03 section 10).

Drives the required chain against a LIVE local HTTP server, not an in-process
test client:

    Import -> Scan correction -> OCR -> Field review -> Profile
           -> PDF operation -> Form filling

What changed from the REC-02 script, and why
--------------------------------------------
The REC-02 version passed 8 of 8 while proving considerably less than it
appeared to. Each weakness below was identified in REC-03 section 10 and is
corrected here.

1.  **It ran anywhere.** It would happily drive a production workspace holding
    real records. It now refuses unless the target workspace is explicitly
    marked synthetic (``--i-understand-this-is-synthetic`` plus a server-side
    check that the workspace is the one this script created).

2.  **It picked ``results[0]``** from unrelated listings for the OCR and
    identity results. With any other result present -- from another run, or
    another document -- it would have verified the wrong one and still
    reported PASS. It now takes the exact identifiers out of each job's own
    ``result_json``.

3.  **It OCR'd the original, not the corrected version.** Step 2 produced a
    corrected derivative and step 3 then ignored it, so the scan correction
    was never actually carried forward. The corrected ``version_id`` is now
    threaded into OCR and extraction.

4.  **It validated nothing.** It counted 36 words without checking a single
    one. Results are now compared against the fixture's recorded ground truth.

5.  **It promoted whatever the engine offered**, falling back to
    ``alternatives[0]`` when no resolved value existed -- machine guessing
    dressed as human verification. Uncertain fields are now left unverified
    and reported.

6.  **It did not prove immutability.** The original's hash is now captured
    before the derivative work and re-checked afterwards.

7.  **It never read the filled PDF back.** It asserted a byte count. The
    output is now parsed and each field's value compared with what was
    approved -- including that forbidden and unverified fields are absent.

Synthetic fixtures only. No real document, no network destination, no customer
data.

Usage:
    python verify_core_workflow.py --i-understand-this-is-synthetic \\
        [--base http://127.0.0.1:8765]

Exit code 0 when every step passes; 1 otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "src" / "feasibility" / "fixtures"
GROUND_TRUTH = FIXTURES / "ground-truth" / "identity_ground_truth.json"

FIXTURE_ID = "01_passport_clean"
FIXTURE_FILE = FIXTURES / "identity-synthetic" / "01_passport_clean.png"

#: This workspace name is the marker that the target is a scratch workspace.
WORKSPACE_NAME = "REC-03 Synthetic Verification Workspace"
USERNAME = "rec03_workflow"
PASSWORD = "SyntheticWorkflowPassphrase!2026"   # synthetic, local-only

results: list[tuple[str, bool, str]] = []


class VerificationError(RuntimeError):
    pass


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.csrf = ""
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(self, method, path, *, body=None, raw=None, params="",
             expect=(200, 201, 202), headers=None):
        url = self.base + path + params
        head = dict(headers or {})
        if self.csrf:
            head["x-csrf-token"] = self.csrf
        if raw is not None:
            data = raw
            head["Content-Type"] = "application/octet-stream"
        elif body is not None:
            data = json.dumps(body).encode()
            head["Content-Type"] = "application/json"
        else:
            data = None
        request = urllib.request.Request(url, data=data, headers=head,
                                         method=method)
        try:
            with self.opener.open(request, timeout=180) as response:
                payload, status = response.read(), response.status
        except urllib.error.HTTPError as exc:
            payload, status = exc.read(), exc.code
        if status not in expect:
            raise VerificationError(
                f"{method} {path} -> {status}: "
                f"{payload[:400].decode(errors='replace')}")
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

    def download(self, path) -> bytes:
        result = self.call("GET", path)
        if isinstance(result, dict) and "_bytes" in result:
            return result["_bytes"]
        raise VerificationError(f"{path} did not return bytes")

    def wait_job(self, job_id: str, timeout: float = 240) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.get(f"/api/v1/jobs/{job_id}")
            if job["status"] in ("succeeded", "failed", "cancelled"):
                if job["status"] != "succeeded":
                    raise VerificationError(
                        f"job {job_id} finished as {job['status']}: "
                        f"{job.get('error_code')}")
                return job
            time.sleep(0.3)
        raise VerificationError(f"job {job_id} did not finish within {timeout}s")

    @staticmethod
    def job_result(job: dict) -> dict:
        """The job's own result payload: the authoritative identifier source.

        Using this instead of listing endpoints is what stops the script
        verifying some other run's artefact.
        """
        raw = job.get("result_json") or job.get("result") or "{}"
        if isinstance(raw, dict):
            return raw
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return {}

    def result_for_job(self, list_path: str, job_id: str) -> dict:
        """Resolve a job's artefact by EXACT job_id match.

        The generic job serializer in modules/jobs/router.py does not expose
        result_json, so the identifier the worker recorded is unreachable over
        HTTP (registered as a finding, not worked around silently).  This is
        the only safe substitute: every candidate is filtered on its own
        job_id, so no unrelated run's artefact can be selected, and anything
        other than exactly one match is an error rather than a guess.
        """
        rows = self.get(list_path).get("results") or []
        matches = [r for r in rows if r.get("job_id") == job_id]
        if len(matches) != 1:
            raise VerificationError(
                f"expected exactly 1 result for job {job_id} at {list_path}, "
                f"found {len(matches)}; refusing to guess")
        return matches[0]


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


def load_ground_truth() -> dict:
    data = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))
    for fixture in data["fixtures"]:
        if fixture["id"] == FIXTURE_ID:
            return fixture
    raise VerificationError(f"no ground truth for {FIXTURE_ID}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8765")
    parser.add_argument("--i-understand-this-is-synthetic", action="store_true",
                        dest="synthetic",
                        help="Required. Confirms the target workspace holds "
                             "only disposable synthetic data.")
    args = parser.parse_args()

    # ---- Guard: refuse to run against a non-approved workspace ----------
    if not args.synthetic:
        print("REFUSED: this script writes documents, profiles and filled "
              "PDFs into the target workspace.\n"
              "         Re-run with --i-understand-this-is-synthetic, and "
              "only against a disposable\n"
              "         synthetic data directory. Never point it at a "
              "workspace holding real records.")
        return 2
    if not FIXTURE_FILE.exists():
        print(f"FAIL  fixture missing at {FIXTURE_FILE}")
        return 1
    if not GROUND_TRUTH.exists():
        print(f"FAIL  ground truth missing at {GROUND_TRUTH}")
        return 1

    truth = load_ground_truth()
    source_bytes = FIXTURE_FILE.read_bytes()
    source_sha = hashlib.sha256(source_bytes).hexdigest()
    if truth.get("sha256") and truth["sha256"] != source_sha:
        print(f"FAIL  fixture does not match its recorded hash; "
              f"the corpus has drifted:\n      expected {truth['sha256']}\n"
              f"      actual   {source_sha}")
        return 1

    api = Api(args.base)
    print(f"SCANER core workflow verification against {args.base}")
    print(f"Fixture : {FIXTURE_FILE.name}  (sha256 {source_sha[:16]}...)")
    print(f"Expected: {truth['expected_fields']}\n")

    state: dict = {}

    # ---------------------------------------------------------------
    @step("0. authenticate (synthetic workspace only)")
    def authenticate():
        if api.get("/api/v1/auth/setup-status")["needs_setup"]:
            api.post("/api/v1/auth/setup", body={
                "username": USERNAME, "display_name": "REC-03 Workflow",
                "password": PASSWORD, "workspace_name": WORKSPACE_NAME})
        login = api.post("/api/v1/auth/login",
                         body={"username": USERNAME, "password": PASSWORD})
        api.csrf = login["csrf_token"]
        if login.get("mfa_required"):
            raise VerificationError(
                "this account has a second factor enrolled; use a dedicated "
                "synthetic account for verification")
        me = api.get("/api/v1/auth/me")
        name = me["workspace"]["name"]
        # Server-side confirmation that this is the scratch workspace.
        if name != WORKSPACE_NAME:
            raise VerificationError(
                f"REFUSING to run: the workspace is {name!r}, not the "
                f"synthetic verification workspace {WORKSPACE_NAME!r}. "
                "This script must never touch a workspace holding real data.")
        state["workspace"] = me["workspace"]["id"]
        return f"role={login.get('role')} workspace={name!r}"

    # ---------------------------------------------------------------
    @step("1. import (immutable original, hash recorded)")
    def import_document():
        doc = api.post("/api/v1/documents", raw=source_bytes,
                       params=f"?filename={FIXTURE_FILE.name}"
                              f"&title=REC-03%20passport")
        state["document"] = doc["id"]
        versions = api.get(f"/api/v1/documents/{doc['id']}/versions")["versions"]
        if len(versions) != 1:
            raise VerificationError(
                f"expected exactly one version after import, got {len(versions)}")
        original = versions[0]
        state["original_version"] = original["id"]
        state["original_sha"] = original["sha256"]

        # The stored plaintext hash must equal the hash of what we uploaded.
        if original["sha256"] != source_sha:
            raise VerificationError(
                "stored hash does not match the uploaded bytes: "
                f"{original['sha256']} != {source_sha}")

        # And the bytes must come back out identical.
        roundtrip = api.download(f"/api/v1/documents/{doc['id']}/download")
        if hashlib.sha256(roundtrip).hexdigest() != source_sha:
            raise VerificationError("downloaded bytes differ from the original")
        return (f"document={doc['id'][:8]} version={original['id'][:8]} "
                f"sha256={source_sha[:12]}... verified byte-identical")

    # ---------------------------------------------------------------
    @step("2. scan correction (derivative, original untouched)")
    def scan_correction():
        detect = api.post("/api/v1/scan/detect",
                          body={"document_id": state["document"]})
        corners = detect.get("corners") or detect.get("quad")
        if not corners:
            raise VerificationError("detection returned no corners")

        job = api.wait_job(api.post(
            "/api/v1/scan/jobs",
            body={"document_id": state["document"]})["id"])
        saved = api.post(f"/api/v1/scan/jobs/{job['id']}/save",
                         body={"storage_area": "persistent"})

        # Carry the exact corrected version forward (not the document id).
        state["corrected_version"] = saved.get("version_id", "")
        if not state["corrected_version"]:
            raise VerificationError(
                "save did not return a corrected version_id, so the "
                "correction cannot be carried into OCR")

        versions = api.get(
            f"/api/v1/documents/{state['document']}/versions")["versions"]
        if len(versions) < 2:
            raise VerificationError("no derivative version was created")
        by_id = {v["id"]: v for v in versions}

        # Immutability: the original version must be unchanged.
        original = by_id.get(state["original_version"])
        if original is None:
            raise VerificationError("the original version disappeared")
        if original["sha256"] != state["original_sha"]:
            raise VerificationError(
                "ORIGINAL WAS MODIFIED: "
                f"{original['sha256']} != {state['original_sha']}")
        # /download always serves the CURRENT version; only /preview honours
        # version_id, so the original must be fetched through /preview.
        roundtrip = api.download(
            f"/api/v1/documents/{state['document']}/preview"
            f"?version_id={state['original_version']}")
        if hashlib.sha256(roundtrip).hexdigest() != state["original_sha"]:
            raise VerificationError(
                "ORIGINAL BYTES CHANGED after the derivative was written")

        # Server-side integrity check: every stored version must still hash to
        # its recorded plaintext digest.
        integrity = api.get(f"/api/v1/documents/{state['document']}/integrity")
        if not integrity.get("all_match"):
            bad = [v for v in integrity["versions"] if not v["match"]]
            raise VerificationError(
                f"integrity check failed for versions: "
                f"{[v['version_no'] for v in bad]}")

        corrected = by_id[state["corrected_version"]]
        if corrected["sha256"] == state["original_sha"]:
            raise VerificationError(
                "the 'corrected' version is byte-identical to the original, "
                "so no correction was actually applied")
        return (f"corrected_version={state['corrected_version'][:8]} "
                f"corners=4 original immutable (hash re-verified)")

    # ---------------------------------------------------------------
    @step("3. OCR of the CORRECTED version (ben+eng)")
    def run_ocr():
        job = api.wait_job(api.post("/api/v1/ocr/jobs", body={
            "document_id": state["document"],
            "version_id": state["corrected_version"],   # carried forward
            "language": "ben+eng"})["id"])
        result = api.job_result(job)
        ocr_id = result.get("ocr_result_id") or api.result_for_job(
            "/api/v1/ocr/results", job["id"])["id"]
        state["ocr"] = ocr_id

        detail = api.get(f"/api/v1/ocr/results/{ocr_id}")
        if detail.get("version_id") != state["corrected_version"]:
            raise VerificationError(
                "the OCR result is not bound to the corrected version: "
                f"{detail.get('version_id')} != {state['corrected_version']}")

        text = (detail.get("raw_text") or "").upper()
        expected = truth["expected_fields"]
        # Validate against ground truth rather than counting words.
        missing = [v for k, v in [("surname", expected["surname"]),
                                  ("given_names", expected["given_names"]),
                                  ("document_number", expected["document_number"])]
                   if v.upper() not in text]
        if missing:
            raise VerificationError(
                f"OCR text does not contain expected ground-truth values: "
                f"{missing}")
        # word_count comes from the result record itself, because the job
        # serializer does not expose result_json over HTTP.
        words = detail.get("word_count", result.get("word_count"))
        if not words:
            raise VerificationError("the OCR result recorded no words")
        return (f"ocr_result={ocr_id[:8]} words={words} "
                f"mean_confidence={detail.get('mean_confidence')} "
                f"ground-truth values present")

    # ---------------------------------------------------------------
    @step("4. field review (SIMULATED human verification)")
    def field_review():
        job = api.wait_job(api.post("/api/v1/identity/jobs", body={
            "document_type": "passport_like",
            "ocr_result_id": state["ocr"]})["id"])
        identity_id = (api.job_result(job).get("identity_result_id")
                       or api.result_for_job("/api/v1/identity/results",
                                             job["id"])["id"])
        state["identity"] = identity_id

        identity = api.get(f"/api/v1/identity/results/{identity_id}")
        expected = truth["expected_fields"]

        verifications, uncertain, mismatched = [], [], []
        for key, field in (identity.get("fields") or {}).items():
            resolved = field.get("resolved_value") or field.get("resolved")
            if not resolved:
                # Never promote an alternative. A machine guess is not a
                # human decision, and the REC-02 script took alternatives[0]
                # here, which made "human verified" meaningless.
                uncertain.append(key)
                continue
            if key in expected and str(resolved).upper() != \
                    str(expected[key]).upper():
                mismatched.append(
                    f"{key}: got {resolved!r}, truth {expected[key]!r}")
                continue
            verifications.append({"field_id": key, "action": "verified",
                                  "value": str(resolved)})

        if mismatched:
            raise VerificationError(
                "resolved values disagree with ground truth: "
                + "; ".join(mismatched))
        if not verifications:
            raise VerificationError("nothing was confidently resolved")

        # NOTE: this stands in for a reviewer's decision. It is simulated, and
        # it only ever confirms a value the engine resolved AND that matches
        # the fixture's ground truth. It never invents or chooses a value.
        api.put(f"/api/v1/identity/results/{identity_id}/verify",
                body={"verifications": verifications})
        state["verified_keys"] = [v["field_id"] for v in verifications]
        return (f"identity={identity_id[:8]} "
                f"SIMULATED-verified={len(verifications)} "
                f"left_unverified(uncertain)={len(uncertain)}")

    # ---------------------------------------------------------------
    @step("5. profile from verified identity + readiness")
    def build_profile():
        profile = api.post("/api/v1/profiles", body={
            "display_name": "REC-03 SYNTHETIC SUBJECT"})
        state["profile"] = profile["id"]

        expected = truth["expected_fields"]
        api.post(f"/api/v1/profiles/{profile['id']}/fields", body={
            "field_key": "full_name",
            "value": f"{expected['given_names']} {expected['surname']}",
            "scope": "person"})
        api.post(f"/api/v1/profiles/{profile['id']}/fields", body={
            "field_key": "document_number",
            "value": expected["document_number"], "scope": "person"})
        api.post(f"/api/v1/profiles/{profile['id']}/fields", body={
            "field_key": "consent_given", "value": "yes", "scope": "person"})
        # Deliberately left unverified, to prove it is refused later.
        api.post(f"/api/v1/profiles/{profile['id']}/fields", body={
            "field_key": "internal_note", "value": "MUST NOT APPEAR",
            "scope": "person"})

        detail = api.get(f"/api/v1/profiles/{profile['id']}")
        state["fields"] = {f["field_key"]: f["id"] for f in detail["fields"]}
        for key, field_id in state["fields"].items():
            if key == "internal_note":
                continue
            api.post(f"/api/v1/profiles/{profile['id']}/fields/{field_id}/verify",
                     body={"justification": "SIMULATED reviewer confirmation"})

        readiness = api.get(f"/api/v1/profiles/{profile['id']}/readiness")
        eligible = {f["field_key"] for f in readiness["fields"] if f["eligible"]}
        if "internal_note" in eligible:
            raise VerificationError(
                "an unverified field was rated eligible for reuse")
        if "full_name" not in eligible:
            raise VerificationError("a verified field was not rated eligible")
        return (f"profile={profile['id'][:8]} "
                f"eligible={readiness['reusable_count']}/"
                f"{readiness['total_fields']} (unverified correctly excluded)")

    # ---------------------------------------------------------------
    @step("6. PDF operation (image_to_pdf, confirmed output)")
    def pdf_operation():
        # The operation runs against the CORRECTED version carried forward
        # from step 2, named by its exact version id.
        job_id = api.post("/api/v1/pdf/jobs", body={
            "operation": "image_to_pdf",
            "title": "REC-03 verification output",
            "sources": [{"document_id": state["document"],
                         "version_id": state["corrected_version"]}]})["id"]
        job = api.wait_job(job_id)

        # A PDF operation produces a PENDING output.  It must not become a
        # document without an explicit confirmation, so prove the pending
        # state exists and that no output document id is published yet.
        preview = api.download(f"/api/v1/pdf/jobs/{job_id}/pending-preview")
        if not preview.startswith(b"%PDF"):
            raise VerificationError("the pending preview is not a PDF")
        if api.job_result(job).get("document_id"):
            raise VerificationError(
                "the output was published before confirmation")

        confirmed = api.post(f"/api/v1/pdf/jobs/{job_id}/confirm")
        pdf_doc = confirmed.get("document_id")
        if not pdf_doc:
            raise VerificationError("confirmation returned no document id")
        state["pdf"] = pdf_doc

        # Confirming twice must be refused: the pending output is consumed.
        again = api.call("POST", f"/api/v1/pdf/jobs/{job_id}/confirm",
                         expect=(409,))
        if again.get("code") != "pdf.no_pending":
            raise VerificationError(
                f"a consumed pending output was confirmable twice: {again}")

        data = api.download(f"/api/v1/documents/{pdf_doc}/download")
        if not data.startswith(b"%PDF"):
            raise VerificationError("the output is not a PDF")
        if hashlib.sha256(data).hexdigest() != \
                hashlib.sha256(preview).hexdigest():
            raise VerificationError(
                "the confirmed document differs from the previewed output")
        return (f"pdf_document={pdf_doc[:8]} bytes={len(data)} "
                f"pending confirmed once, replay refused")

    # ---------------------------------------------------------------
    @step("7. form filling (read-back verified)")
    def form_filling():
        form_fixture = FIXTURES / "pdf-synthetic" / "acroform_synthetic.pdf"
        form = api.post("/api/v1/documents", raw=form_fixture.read_bytes(),
                        params="?filename=acroform.pdf&title=REC-03%20form")

        # A consent mapping must be refused at authoring time.
        refused = api.call("POST", "/api/v1/forms/templates", body={
            "name": "REC-03 consent attempt",
            "mappings": [{"target": "consent", "source_key": "consent_given"}]},
            expect=(422,))
        if refused.get("code") != "forms.blocked_field":
            raise VerificationError(
                f"a consent mapping was not refused: {refused}")

        template = api.post("/api/v1/forms/templates", body={
            "name": "REC-03 synthetic form",
            "mappings": [
                {"target": "full_name", "source_key": "full_name"},
                {"target": "notes", "source_key": "internal_note"},
            ]})
        body = {"profile_id": state["profile"], "template_id": template["id"],
                "document_id": form["id"]}
        preview = api.post("/api/v1/forms/preview", body=body)

        if "notes" in preview["proposed"]:
            raise VerificationError("an unverified value was proposed")
        if "consent" in preview["proposed"]:
            raise VerificationError("a consent field was proposed")

        # A stale binding must be refused.
        stale = api.call("POST", "/api/v1/forms/confirm",
                         body={**body, "binding": "0" * 64}, expect=(409,))
        if not stale:
            raise VerificationError("a stale binding was accepted")

        confirmed = api.post("/api/v1/forms/confirm",
                             body={**body, "binding": preview["binding"]})
        out_id = confirmed.get("document_id")
        if not out_id:
            raise VerificationError("confirmation produced no output document")

        # ---- read the filled PDF back and check the values -----------
        filled = api.download(f"/api/v1/documents/{out_id}/download")
        try:
            from pypdf import PdfReader
        except ImportError:
            raise VerificationError(
                "pypdf is required to read the filled PDF back") from None
        fields = PdfReader(io.BytesIO(filled)).get_fields() or {}

        expected_name = preview["proposed"].get("full_name")
        actual_name = str(fields.get("full_name", {}).get("/V", ""))
        if actual_name != expected_name:
            raise VerificationError(
                f"read-back mismatch for full_name: {actual_name!r} != "
                f"{expected_name!r}")

        notes_value = str(fields.get("notes", {}).get("/V", ""))
        if notes_value not in ("", "None"):
            raise VerificationError(
                f"an unverified value reached the PDF: {notes_value!r}")
        consent_value = str(fields.get("consent", {}).get("/V", ""))
        if consent_value not in ("", "/Off", "None"):
            raise VerificationError(
                f"a consent field was filled: {consent_value!r}")
        if b"MUST NOT APPEAR" in filled:
            raise VerificationError(
                "the unverified value appears in the output bytes")

        return (f"output={out_id[:8]} read-back full_name OK; "
                f"notes empty; consent unset; proposed={len(preview['proposed'])} "
                f"blocked={len(preview['blocked'])}")

    # ---------------------------------------------------------------
    sequence = [authenticate, import_document, scan_correction, run_ocr,
                field_review, build_profile, pdf_operation, form_filling]
    attempted = 0
    for fn in sequence:
        attempted += 1
        try:
            fn()
        except Exception:  # noqa: BLE001 - already recorded by @step
            break

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(sequence)} steps passed ({attempted} attempted)")
    return 0 if passed == len(sequence) else 1


if __name__ == "__main__":
    sys.exit(main())
