"""REC-04 section 6: live redaction probe through the running application.

The brief asks for redaction verified against "output pixels, extracted text,
metadata and embedded objects", through the real running system rather than a
unit test alone. This drives the actual job API end to end: import a document,
submit a redaction job, confirm the pending output, download it, and read the
result back.

Run against a loopback target only, with the synthetic flag.
"""
from __future__ import annotations

import argparse
import io
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[2]
FIXTURES = REPO / "src" / "feasibility" / "fixtures"
NATIVE_PDF = FIXTURES / "pdf-synthetic" / "native_english.pdf"

USERNAME = "rec04_workflow"
PASSWORD = "SyntheticWorkflowPassphrase!2026"

FAILURES: list[str] = []


def check(ok: bool, label: str) -> bool:
    print(f"   [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        FAILURES.append(label)
    return ok


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.cookies: dict[str, str] = {}
        self.csrf: str | None = None

    def _request(self, method: str, path: str, body=None, raw=False,
                 payload: bytes | None = None, content_type: str | None = None):
        url = f"{self.base}/api/v1{path}"
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = payload
            headers["Content-Type"] = content_type or "application/octet-stream"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.cookies:
            headers["Cookie"] = "; ".join(
                f"{k}={v}" for k, v in self.cookies.items())
        if self.csrf:
            headers["X-CSRF-Token"] = self.csrf
        request = urllib.request.Request(url, data=data, headers=headers,
                                         method=method)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                for header in response.headers.get_all("Set-Cookie") or []:
                    name, _, rest = header.partition("=")
                    self.cookies[name.strip()] = rest.split(";")[0]
                payload = response.read()
                if raw:
                    return payload, response.status, dict(response.headers)
                return json.loads(payload or b"{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            raise RuntimeError(
                f"{method} {path} -> {exc.code}: {detail[:400]}") from None

    def get(self, path):
        return self._request("GET", path)

    def post(self, path, body=None):
        return self._request("POST", path, body or {})

    def upload(self, path, payload: bytes, content_type: str):
        return self._request("POST", path, payload=payload,
                             content_type=content_type)

    def fetch(self, path):
        return self._request("GET", path, raw=True)


def wait(api: Api, job_id: str, seconds: int = 90) -> dict:
    deadline = time.time() + seconds
    while time.time() < deadline:
        job = api.get(f"/jobs/{job_id}")
        if job.get("status") in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.6)
    return {"status": "timeout"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8765")
    parser.add_argument("--i-understand-this-is-synthetic", action="store_true",
                        dest="confirmed")
    args = parser.parse_args()

    if not args.confirmed:
        print("Refusing: pass --i-understand-this-is-synthetic. This probe "
              "writes documents into the target workspace.")
        return 2
    try:
        _harness.require_loopback(args.base)
    except _harness.UnsafePath as exc:
        print(f"Refusing: {exc}")
        return 2

    api = Api(args.base)
    login = api.post("/auth/login", {"username": USERNAME,
                                     "password": PASSWORD})
    api.csrf = login["csrf_token"]
    print("0. authenticated")

    # --- import the born-digital PDF that previously could not be redacted
    data = NATIVE_PDF.read_bytes()
    doc = api.upload(
        f"/documents?filename={NATIVE_PDF.name}&title=REC-04%20redaction",
        data, "application/pdf")
    document_id = doc["id"]
    versions = api.get(f"/documents/{document_id}/versions")["versions"]
    version_id = versions[0]["id"]
    print(f"1. imported {NATIVE_PDF.name} document={document_id}")

    from pypdf import PdfReader
    source_reader = PdfReader(io.BytesIO(data))
    source_text = "\n".join(p.extract_text() or "" for p in source_reader.pages)
    source_pages = len(source_reader.pages)
    target = next((w for w in source_text.split() if len(w) > 4), None)
    check(bool(target), f"source carries extractable text (target={target!r})")
    print(f"   source pages={source_pages}")

    # Find the target word's position so the region actually covers it.
    from scaner.modules.pdf import redaction as redaction_module
    words = redaction_module._page_words(source_reader.pages[0])
    hit = next((w for w in words if target and target in w["text"]), None)
    if hit is None:
        print("   could not locate the target word; aborting")
        return 1
    region = {"x": hit["x"] - 2, "y": hit["y"] - 2,
              "width": hit["width"] + 4, "height": hit["height"] + 4,
              "page": 1}
    print(f"   region={ {k: round(v, 1) for k, v in region.items() if k != 'page'} }")

    # --- the job that previously returned status=failed, attempts=3
    job = api.post("/pdf/jobs", {
        "operation": "redact",
        "sources": [{"document_id": document_id, "version_id": version_id}],
        "regions": [region],
    })
    job = wait(api, job["id"])
    check(job.get("status") == "succeeded",
          f"redaction job completed (status={job.get('status')}, "
          f"attempts={job.get('attempts')})")
    if job.get("status") != "succeeded":
        print(json.dumps(job, indent=2)[:1500])
        return 1

    result = job.get("result") or {}
    report = (result.get("redaction") or {})
    print("2. job result:", json.dumps(
        {k: result.get(k) for k in
         ("operation", "pending", "page_count", "output_sha256")}, indent=0))
    check(report.get("irreversible") is True,
          "the report states the redaction is irreversible")
    check(report.get("method") == "rebuilt_from_surviving_content",
          "the report states the output is rebuilt, not overlaid")
    check(report.get("pages") == source_pages,
          f"every source page is accounted for "
          f"({report.get('pages')} of {source_pages})")
    check((report.get("words_removed") or 0) >= 1,
          f"at least one word was removed ({report.get('words_removed')})")
    fidelity = ((report.get("per_page") or [{}])[0]).get("fidelity", "")
    check("NOT typography-faithful" in fidelity or "faithful" in fidelity,
          "the report discloses the output's fidelity to the operator")

    # --- confirm the pending output and download it
    pending = result.get("pending")
    confirm_path = f"/pdf/jobs/{job['id']}/confirm"
    try:
        confirmed = api.post(confirm_path, {"confirmed": True})
    except RuntimeError as exc:
        print(f"   confirm endpoint: {exc}")
        confirmed = {}
    out_document = (confirmed.get("document_id")
                    or confirmed.get("id")
                    or result.get("document_id"))
    print(f"3. pending={pending} confirmed document={out_document}")

    if not out_document:
        FAILURES.append("the redacted output could not be confirmed and "
                        "downloaded through the API")
    else:
        body, status, headers = api.fetch(f"/documents/{out_document}/download")
        check(status == 200, f"redacted output downloaded ({status})")
        reader = PdfReader(io.BytesIO(body))
        extracted = "\n".join(p.extract_text() or "" for p in reader.pages)

        check(len(reader.pages) == source_pages,
              f"the downloaded output keeps every page "
              f"({len(reader.pages)} of {source_pages})")
        check(target not in extracted,
              f"the redacted word {target!r} is not extractable from the "
              f"downloaded output")
        check(target.encode() not in body,
              f"the redacted word {target!r} is not present in the output "
              f"bytes at all")
        metadata = str(reader.metadata or {})
        check(target not in metadata and "scaner" not in metadata.lower()
              or metadata in ("{}", "None", ""),
              f"the output carries no revealing metadata ({metadata[:120]})")
        embedded = [img.data for p in reader.pages for img in p.images]
        source_embedded = [img.data for p in source_reader.pages
                           for img in p.images]
        check(not any(e in embedded for e in source_embedded),
              "no original embedded image object survives in the output")
        kept = [w for w in extracted.split() if len(w) > 4 and w != target]
        check(bool(kept),
              f"content outside the region survives ({len(kept)} words kept)")

    print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for item in FAILURES:
            print(f"  - {item}")
        return 1
    print("All redaction checks passed against the running application.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
