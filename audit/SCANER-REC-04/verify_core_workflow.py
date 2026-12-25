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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _harness  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "src" / "feasibility" / "fixtures"
GROUND_TRUTH = FIXTURES / "ground-truth" / "identity_ground_truth.json"

FIXTURE_ID = "01_passport_clean"
FIXTURE_FILE = FIXTURES / "identity-synthetic" / "01_passport_clean.png"

#: This workspace name is the marker that the target is a scratch workspace.
WORKSPACE_NAME = "REC-04 Synthetic Verification Workspace"
USERNAME = "rec04_workflow"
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

    def fetch(self, path: str) -> dict:
        """Body AND response headers.

        The download endpoint names the version it served, so a check for
        "did I get the one I asked for?" can read the answer rather than
        infer it from the bytes.
        """
        url = self.base + path
        head = {"x-csrf-token": self.csrf} if self.csrf else {}
        request = urllib.request.Request(url, headers=head, method="GET")
        try:
            with self.opener.open(request, timeout=180) as response:
                return {"body": response.read(),
                        "status": response.status,
                        "headers": {k.lower(): v
                                    for k, v in response.headers.items()}}
        except urllib.error.HTTPError as exc:
            raise VerificationError(
                f"GET {path} -> {exc.code}: "
                f"{exc.read()[:300].decode(errors='replace')}") from None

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

    # Loopback only. A verification run that can be pointed at another host
    # can send synthetic identity data off the machine and can report PASS
    # against a build that is not the one under test.
    try:
        base = _harness.require_loopback(args.base)
    except _harness.UnsafePath as exc:
        print(f"REFUSED: {exc}")
        return 2

    api = Api(base)
    print(f"SCANER core workflow verification against {base}")
    print(f"Fixture : {FIXTURE_FILE.name}  (sha256 {source_sha[:16]}...)")
    print(f"Expected: {truth['expected_fields']}\n")

    state: dict = {}

    # ---------------------------------------------------------------
    @step("0. authenticate (synthetic workspace only)")
    def authenticate():
        if api.get("/api/v1/auth/setup-status")["needs_setup"]:
            api.post("/api/v1/auth/setup", body={
                "username": USERNAME, "display_name": "REC-04 Workflow",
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
                              f"&title=REC-04%20passport")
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

        # And the bytes must come back out identical, fetched by EXACT
        # version id. F-API-002 is fixed, so download honours it; the previous
        # script had to go through /preview because download silently served
        # whatever the current version happened to be.
        roundtrip = api.download(
            f"/api/v1/documents/{doc['id']}/download"
            f"?version_id={original['id']}")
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
        # Fetch the ORIGINAL by its exact version id, now that download
        # honours it (F-API-002). The response also names the version it
        # served, so a silent substitution cannot pass as a match.
        got = api.fetch(f"/api/v1/documents/{state['document']}/download"
                        f"?version_id={state['original_version']}")
        if got["headers"].get("x-scaner-version-id") != \
                state["original_version"]:
            raise VerificationError(
                "the download served a different version than the one asked "
                f"for: {got['headers'].get('x-scaner-version-id')!r}")
        if hashlib.sha256(got["body"]).hexdigest() != state["original_sha"]:
            raise VerificationError(
                "ORIGINAL BYTES CHANGED after the derivative was written")

        # And an unknown version must be an error, never a substitution.
        refused = api.call(
            "GET", f"/api/v1/documents/{state['document']}/download",
            params="?version_id=00000000-0000-0000-0000-000000000000",
            expect=(404,))
        if refused.get("code") != "document.version_not_found":
            raise VerificationError(
                f"an unknown version id did not produce a clear error: "
                f"{refused}")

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
        # F-API-001 is fixed: the job publishes the artefact it produced, so
        # the script no longer has to list every result and filter on job_id.
        # Taken from the job itself, with no list fallback -- a fallback would
        # hide a regression in exactly the thing that was fixed.
        result = api.job_result(job)
        ocr_id = result.get("ocr_result_id")
        if not ocr_id:
            raise VerificationError(
                "the OCR job did not publish ocr_result_id (F-API-001 has "
                f"regressed); job result was {result}")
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
    @step("4. classification and region-based extraction")
    def classify_and_extract():
        """The chain's missing link.

        The REC-03 script went straight from OCR to identity resolution, so
        classification and extraction were never exercised at all even though
        they sit between them in the approved workflow. Document type is left
        empty here so the classifier actually has to decide.
        """
        job = api.wait_job(api.post("/api/v1/extraction/jobs", body={
            "ocr_result_id": state["ocr"],
            "document_type": ""})["id"])          # empty => classify
        extraction_id = api.job_result(job).get("extraction_result_id")
        if not extraction_id:
            raise VerificationError(
                "the extraction job did not publish extraction_result_id "
                f"(F-API-001 has regressed); job result was "
                f"{api.job_result(job)}")
        state["extraction"] = extraction_id

        detail = api.get(f"/api/v1/extraction/results/{extraction_id}")

        # It must be bound to the exact OCR result and corrected version.
        if detail.get("ocr_result_id") != state["ocr"]:
            raise VerificationError(
                "the extraction result is not bound to this OCR result")
        if detail.get("version_id") != state["corrected_version"]:
            raise VerificationError(
                "the extraction result is not bound to the corrected version: "
                f"{detail.get('version_id')} != {state['corrected_version']}")

        document_type = detail.get("document_type", "")
        confidence = detail.get("classification_confidence")
        if not document_type or document_type == "unknown":
            raise VerificationError(
                f"the classifier did not identify the document: "
                f"{document_type!r} (confidence {confidence})")
        expected_type = truth.get("document_type") or "passport_like"
        if document_type != expected_type:
            raise VerificationError(
                f"classified as {document_type!r}, ground truth says "
                f"{expected_type!r}")

        candidates = detail.get("candidates") or detail.get("fields") or []
        if not detail.get("candidate_count") and not candidates:
            raise VerificationError(
                "extraction produced no candidates, so nothing was extracted")

        # Every candidate must carry evidence coordinates and the tokens it
        # was read from, or a reviewer cannot see WHERE a value came from and
        # the UI cannot show it on the page.
        if not isinstance(candidates, list) or not candidates:
            raise VerificationError(
                f"extraction returned no inspectable candidates: "
                f"{type(candidates).__name__}")
        located, untokened = [], []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            region = candidate.get("source_region") or {}
            if all(k in region for k in ("x", "y", "width", "height")) and \
                    region.get("width") and region.get("height"):
                located.append(candidate.get("field_id"))
            if not candidate.get("source_tokens"):
                untokened.append(candidate.get("field_id"))
        if len(located) != len(candidates):
            raise VerificationError(
                f"only {len(located)} of {len(candidates)} candidates carry "
                f"usable evidence coordinates; a reviewer cannot see where "
                f"the rest came from")
        if untokened:
            raise VerificationError(
                f"these candidates carry no source tokens: {untokened}")
        state["located_candidates"] = len(located)

        # Reading order must be stable and complete: every candidate needs a
        # position, and no two may claim the same one.
        order = [c.get("reading_order") for c in candidates
                 if isinstance(c, dict)]
        if all(o is not None for o in order) and len(set(order)) != len(order):
            raise VerificationError(
                f"reading order has duplicates: {order}")

        return (f"extraction={extraction_id[:8]} type={document_type} "
                f"confidence={confidence} "
                f"candidates={detail.get('candidate_count')} "
                f"with_coordinates={state['located_candidates']} "
                f"bound to the corrected version")

    # ---------------------------------------------------------------
    @step("5. field review (SIMULATED human verification)")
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
    @step("6. subject profile BUILT FROM the verified identity result")
    def build_profile():
        """The chain's weakest link in REC-03, and the reason for this step.

        The REC-03 script created an empty profile and then typed the ground
        truth into it by hand: full_name and document_number came straight out
        of the fixture's expected_fields, not out of the identity result that
        step 5 had just verified. Everything downstream therefore proved only
        that values inserted by the script could be read back by the script.
        The reviewed identity result was never actually the source of
        anything.

        The profile is now created THROUGH the identity result, by the
        endpoint that exists for it, so the values in it are the ones a
        reviewer confirmed and each carries a link back to the document and
        version it came from.
        """
        created = api.post("/api/v1/profiles/from-identity", body={
            "identity_result_id": state["identity"],
            "display_name": "REC-04 SYNTHETIC SUBJECT",
            "justifications": {key: "SIMULATED reviewer confirmation"
                               for key in state["verified_keys"]}})
        state["profile"] = created["id"]
        detail = api.get(f"/api/v1/profiles/{created['id']}")
        state["fields"] = {f["field_key"]: f["id"]
                           for f in detail.get("fields") or []}
        if not state["fields"]:
            raise VerificationError(
                "the profile was created with no fields, so nothing carried "
                "over from the verified identity result")

        # --- the values must BE the reviewed ones ----------------------
        identity = api.get(f"/api/v1/identity/results/{state['identity']}")
        reviewed = {}
        for key, field in (identity.get("fields") or {}).items():
            if key not in state["verified_keys"]:
                continue
            reviewed[key] = str(field.get("resolved_value")
                                or field.get("resolved") or "")

        by_key = {f["field_key"]: f for f in detail["fields"]}
        carried, mismatched = [], []
        for key, value in reviewed.items():
            field = by_key.get(key)
            if field is None:
                continue        # the profile may name it differently
            actual = str(field.get("value") or "")
            if actual != value:
                mismatched.append(f"{key}: profile {actual!r} != reviewed "
                                  f"{value!r}")
            else:
                carried.append(key)
        if mismatched:
            raise VerificationError(
                "profile values differ from the reviewed identity values: "
                + "; ".join(mismatched))
        if not carried:
            raise VerificationError(
                f"not one reviewed field reached the profile. Reviewed "
                f"{sorted(reviewed)}, profile has {sorted(by_key)} -- the "
                f"profile is not being built from the identity result.")

        # --- and they must still agree with ground truth ---------------
        # Checked against the profile, not against the identity result, so
        # the comparison covers the whole chain rather than one hop of it.
        # Only explicitly known fields are compared; anything the fixture does
        # not state is left alone rather than guessed at.
        expected = truth["expected_fields"]
        full_name = str((by_key.get("full_name") or {}).get("value") or "")
        if full_name:
            words = {w for w in full_name.upper().split() if w}
            for part in (expected["surname"], expected["given_names"]):
                for word in str(part).upper().split():
                    if word and word not in words:
                        raise VerificationError(
                            f"the profile's full_name {full_name!r} does not "
                            f"contain the ground-truth name part {word!r}")
        number = str((by_key.get("document_number") or {}).get("value") or "")
        if number and number.upper() != str(
                expected["document_number"]).upper():
            raise VerificationError(
                f"the profile's document_number {number!r} does not match "
                f"ground truth {expected['document_number']!r}")

        # --- provenance ------------------------------------------------
        links = detail.get("documents") or detail.get("links") or []
        if not links:
            raise VerificationError(
                "the profile carries no document link, so its values have no "
                "source provenance")
        linked = [link for link in links
                  if link.get("document_id") == state["document"]]
        if not linked:
            raise VerificationError(
                "the profile's document link does not name the source "
                f"document {state['document']}")
        if linked[0].get("identity_result_id") not in (None, state["identity"]):
            raise VerificationError(
                "the profile's link names a different identity result")
        state["link_id"] = linked[0].get("id", "")

        # --- explicit current-document selection (C22) ------------------
        # from-identity deliberately creates the link as NOT current, so
        # document-scoped fields start ineligible with the reason
        # "document_not_selected_current". Selecting it is a separate,
        # explicit act, and it is what makes those fields reusable.
        document_fields = [f["field_key"] for f in detail["fields"]
                           if f.get("scope") == "document"]
        if document_fields:
            before_select = api.get(
                f"/api/v1/profiles/{created['id']}/readiness")
            blocked_for_selection = [
                f["field_key"] for f in before_select["fields"]
                if "document_not_selected_current" in (f.get("reasons") or [])]
            if not blocked_for_selection:
                raise VerificationError(
                    "a document-scoped field was reusable before the document "
                    "was ever selected as current")
            api.post(f"/api/v1/profiles/{created['id']}/documents/"
                     f"{state['link_id']}/select-current", body={})
            after_select = api.get(
                f"/api/v1/profiles/{created['id']}/readiness")
            still_blocked = [
                f["field_key"] for f in after_select["fields"]
                if "document_not_selected_current" in (f.get("reasons") or [])]
            if still_blocked:
                raise VerificationError(
                    f"selecting the document as current did not make its "
                    f"fields reusable: {still_blocked}")
            state["document_scoped"] = blocked_for_selection

        # --- a deliberately unverified field, to prove reuse refuses it -
        api.post(f"/api/v1/profiles/{created['id']}/fields", body={
            "field_key": "internal_note", "value": "MUST NOT APPEAR",
            "scope": "person"})
        detail = api.get(f"/api/v1/profiles/{created['id']}")
        state["fields"] = {f["field_key"]: f["id"] for f in detail["fields"]}

        readiness = api.get(f"/api/v1/profiles/{created['id']}/readiness")
        eligible = {f["field_key"] for f in readiness["fields"]
                    if f["eligible"]}
        if "internal_note" in eligible:
            raise VerificationError(
                "an unverified field was rated eligible for reuse")
        if not eligible:
            raise VerificationError(
                "no field is eligible for reuse, so the chain produced "
                "nothing usable")
        state["eligible_keys"] = sorted(eligible)

        return (f"profile={created['id'][:8]} built via /profiles/"
                f"from-identity; {len(carried)} reviewed field(s) carried "
                f"through unchanged ({', '.join(sorted(carried))}); linked to "
                f"document {state['document'][:8]}; "
                f"{len(state.get('document_scoped') or [])} document-scoped "
                f"field(s) became reusable only after explicit current "
                f"selection; eligible="
                f"{readiness['reusable_count']}/{readiness['total_fields']} "
                f"(unverified correctly excluded)")

    # ---------------------------------------------------------------
    @step("7. PDF operation (image_to_pdf, confirmed output)")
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
    @step("8. form filling (read-back verified)")
    def form_filling():
        form_fixture = FIXTURES / "pdf-synthetic" / "acroform_synthetic.pdf"
        form = api.post("/api/v1/documents", raw=form_fixture.read_bytes(),
                        params="?filename=acroform.pdf&title=REC-03%20form")

        # A consent mapping must be refused at authoring time.
        refused = api.call("POST", "/api/v1/forms/templates", body={
            "name": "REC-04 consent attempt",
            "mappings": [{"target": "consent", "source_key": "consent_given"}]},
            expect=(422,))
        if refused.get("code") != "forms.blocked_field":
            raise VerificationError(
                f"a consent mapping was not refused: {refused}")

        state["form_document"] = form["id"]
        # The mappings are chosen from what the CHAIN actually produced, not
        # from what would be convenient. The identity engine resolved surname
        # and date_of_birth but not given_names, so there is no verified
        # full_name -- and that is asserted rather than papered over.
        #
        #   date_of_birth  verified and eligible  -> must fill
        #   full_name      no such profile field  -> must be reported missing
        #   notes          unverified source      -> must be blocked
        #   service        ordinary choice field  -> must remain supported
        mappings = [
            {"target": "date_of_birth", "source_key": "date_of_birth"},
            {"target": "full_name", "source_key": "full_name"},
            {"target": "notes", "source_key": "internal_note"},
            {"target": "service", "source_key": "nationality",
             "option_map": {"BGD": "Standard"}},
        ]
        template = api.post("/api/v1/forms/templates", body={
            "name": "REC-04 synthetic form", "mappings": mappings})
        state["template"] = template["id"]

        # Fetched by exact id, now that F-API-003 exists. The REC-03 scripts
        # carried a helper that filtered the list and errored on anything but
        # one match, precisely because this endpoint was missing.
        fetched = api.get(f"/api/v1/forms/templates/{template['id']}")
        if fetched.get("id") != template["id"]:
            raise VerificationError(
                "GET /forms/templates/{id} returned the wrong template")
        if fetched.get("mappings") != mappings:
            raise VerificationError(
                f"the fetched template's mappings differ from what was "
                f"authored: {fetched.get('mappings')} != {mappings}")

        body = {"profile_id": state["profile"], "template_id": template["id"],
                "document_id": form["id"]}
        preview = api.post("/api/v1/forms/preview", body=body)
        proposed = preview.get("proposed") or {}
        blocked = {b["target"] for b in (preview.get("blocked") or [])}
        missing = set(preview.get("missing") or [])

        # A verified, eligible value must actually be offered -- otherwise the
        # whole chain produced nothing usable and the rest of this step would
        # pass vacuously.
        if "date_of_birth" not in proposed:
            raise VerificationError(
                f"the verified date_of_birth was not proposed; proposed="
                f"{sorted(proposed)} blocked={sorted(blocked)} "
                f"missing={sorted(missing)}")
        expected_dob = truth["expected_fields"]["date_of_birth"]
        if str(proposed["date_of_birth"]) != str(expected_dob):
            raise VerificationError(
                f"the proposed date_of_birth {proposed['date_of_birth']!r} "
                f"does not match ground truth {expected_dob!r}")

        # A target whose source does not exist must be reported, not filled.
        if "full_name" in proposed:
            raise VerificationError(
                "full_name was proposed, but the identity result never "
                "resolved it; a value was invented somewhere")
        if "full_name" not in missing:
            raise VerificationError(
                f"full_name has no source field, so it should be reported "
                f"missing; missing={sorted(missing)}")

        if "notes" in proposed:
            raise VerificationError("an unverified value was proposed")
        if "consent" in proposed:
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

        def value_of(name: str) -> str:
            return str((fields.get(name) or {}).get("/V", "") or "")

        # The proposed value must be the value in the file.
        actual_dob = value_of("date_of_birth")
        if actual_dob != str(proposed["date_of_birth"]):
            raise VerificationError(
                f"read-back mismatch for date_of_birth: {actual_dob!r} != "
                f"{proposed['date_of_birth']!r}")

        # And every field that must NOT be filled must be empty IN THE FILE.
        for name, allowed in (("full_name", ("", "None")),
                              ("notes", ("", "None")),
                              ("consent", ("", "/Off", "None"))):
            found = value_of(name)
            if found not in allowed:
                raise VerificationError(
                    f"{name} should not have been filled, but the output "
                    f"contains {found!r}")
        if b"MUST NOT APPEAR" in filled:
            raise VerificationError(
                "the unverified value appears in the output bytes")

        proposed_choice = "service" in proposed
        return (f"output={out_id[:8]} date_of_birth read back and matches "
                f"ground truth; full_name reported missing and left empty; "
                f"notes blocked; consent unset; ordinary choice field "
                f"{'proposed' if proposed_choice else 'not eligible'}; "
                f"proposed={len(proposed)} blocked={len(blocked)} "
                f"missing={len(missing)}")

    # ---------------------------------------------------------------
    @step("9. lifecycle changes revoke affected eligibility")
    def lifecycle_revokes_eligibility():
        """Controlled reuse: eligibility must follow the evidence.

        A value that was eligible a moment ago must stop being eligible when
        its source document is superseded or the profile is deactivated. This
        was asserted nowhere in REC-03, so "controlled reuse" rested on the
        readiness engine being correct rather than on it being observed.
        """
        profile_id = state["profile"]
        before = api.get(f"/api/v1/profiles/{profile_id}/readiness")
        eligible_before = {f["field_key"] for f in before["fields"]
                           if f["eligible"]}
        if not eligible_before:
            raise VerificationError("nothing was eligible to begin with, so "
                                    "revocation would prove nothing")

        findings = []

        # --- document lifecycle ---------------------------------------
        if state.get("link_id"):
            api.post(f"/api/v1/profiles/{profile_id}/documents/"
                     f"{state['link_id']}/lifecycle",
                     body={"status": "superseded"})
            mid = api.get(f"/api/v1/profiles/{profile_id}/readiness")
            document_scoped = {f["field_key"] for f in mid["fields"]
                               if f.get("scope") == "document"}
            still = {f["field_key"] for f in mid["fields"] if f["eligible"]}
            lost = (eligible_before & document_scoped) - still
            if not (eligible_before & document_scoped):
                raise VerificationError(
                    f"no document-scoped field was eligible before the "
                    f"supersession, so revoking it would prove nothing. "
                    f"eligible={sorted(eligible_before)} "
                    f"document_scoped={sorted(document_scoped)}")
            if not lost:
                raise VerificationError(
                    "superseding the source document revoked no "
                    f"document-scoped field; {sorted(document_scoped)} were "
                    "all still eligible")
            reasons = {f["field_key"]: f.get("reasons") or []
                       for f in mid["fields"] if f["field_key"] in lost}
            if not any("document_superseded" in r for r in reasons.values()):
                raise VerificationError(
                    f"the fields were revoked but not for the right reason: "
                    f"{reasons}")
            findings.append(
                f"superseding the source document revoked {len(lost)} "
                f"document-scoped field(s)")

            # And an autofill proposal must refuse them now.
            if lost:
                proposal = api.post("/api/v1/forms/preview", body={
                    "profile_id": profile_id,
                    "template_id": state["template"],
                    "document_id": state["form_document"]})
                leaked = [t for t in (proposal.get("proposed") or {})
                          if t in lost]
                if leaked:
                    raise VerificationError(
                        f"a revoked field was still proposed for filling: "
                        f"{leaked}")
                findings.append("revoked fields are not proposed for filling")

            # Restore, so the archive check below starts from a known state.
            api.post(f"/api/v1/profiles/{profile_id}/documents/"
                     f"{state['link_id']}/lifecycle", body={"status": "active"})
            api.post(f"/api/v1/profiles/{profile_id}/documents/"
                     f"{state['link_id']}/select-current", body={})

        # --- profile lifecycle ----------------------------------------
        archived = api.post(f"/api/v1/profiles/{profile_id}/lifecycle",
                            body={"status": "archived"})
        if archived.get("status") != "archived":
            raise VerificationError(f"the profile was not archived: {archived}")
        if archived.get("reusable_count") != 0:
            raise VerificationError(
                f"an archived profile still reports "
                f"{archived['reusable_count']} reusable field(s)")
        final = api.get(f"/api/v1/profiles/{profile_id}/readiness")
        if any(f["eligible"] for f in final["fields"]):
            raise VerificationError(
                "a non-active profile still has fields eligible for reuse")

        # Nothing was destroyed: the fields and their provenance survive.
        survived = api.get(f"/api/v1/profiles/{profile_id}")
        if len(survived.get("fields") or []) != len(state["fields"]):
            raise VerificationError(
                "archiving the profile destroyed fields; it must only revoke "
                "reuse")
        findings.append(
            f"archiving the profile revoked all "
            f"{len(final['fields'])} field(s) while destroying none")

        # Reuse must be refused at the autofill boundary too, not merely
        # reported as ineligible by the readiness endpoint.
        blocked = api.post("/api/v1/forms/preview", body={
            "profile_id": profile_id, "template_id": state["template"],
            "document_id": state["form_document"]},
            expect=(200, 409, 422))
        if blocked.get("proposed"):
            raise VerificationError(
                f"an archived profile still proposed values for filling: "
                f"{sorted(blocked['proposed'])}")
        findings.append("an archived profile proposes nothing for filling")

        api.post(f"/api/v1/profiles/{profile_id}/lifecycle",
                 body={"status": "active"})

        return "; ".join(findings)

    # ---------------------------------------------------------------
    sequence = [authenticate, import_document, scan_correction, run_ocr,
                classify_and_extract, field_review, build_profile,
                pdf_operation, form_filling, lifecycle_revokes_eligibility]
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
