"""REC-04 section 6: searchable PDF, verified by round-trip, not by claim.

§6 requires "searchable PDF for native, scanned and mixed pages", "correct
per-page OCR mapping and duplicate-layer prevention", and Bengali conjuncts
tested "using actual rendering, search, copy and extraction evidence".

Checking that found two defects:

* duplicate-layer prevention keyed on a character count, so a page that had
  already been made searchable got a second invisible layer stacked on it;
* with no complex-script font available the layer was written in Helvetica,
  which turns every Bangla glyph into U+25A0 -- a document marked searchable
  whose text layer contains nothing but boxes.
"""
import io
import json
import os
import time
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from scaner.db.models import Base, Job, OcrResult  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402
from scaner.modules.pdf.router import (  # noqa: E402
    _bengali_font_candidates, _has_invisible_text_layer)

FIXTURES = Path(__file__).resolve().parents[3] / "feasibility" / "fixtures"

# Bangla with a conjunct (ksha) and a vowel sign, plus Latin, as a real
# Bangladeshi document mixes them.
BANGLA_WORDS = ["বাংলাদেশ", "ক্ষ", "ঢাকা", "পাসপোর্ট", "DHAKA"]


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": "synthetic-test-password",
                "workspace_name": "Professional Workspace"})
        login = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        c.headers["x-csrf-token"] = login.json()["csrf_token"]
        yield c


# ---------------------------------------------------------------------------
# Bengali conjuncts: rendering, extraction, copy and search
# ---------------------------------------------------------------------------

def _draw_invisible_layer(words, font_name) -> bytes:
    from reportlab.pdfgen import canvas as pdf_canvas

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=(400, 400))
    text = c.beginText()
    text.setTextRenderMode(3)
    for index, word in enumerate(words):
        text.setFont(font_name, 14)
        text.setTextOrigin(20, 350 - index * 30)
        text.textOut(word)
    c.drawText(text)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_a_bengali_capable_font_is_found_on_this_machine():
    """The Linux-only font glob was F-PDF's version of F-OCR-001."""
    candidates = [p for p in _bengali_font_candidates() if p.exists()]
    assert candidates, (
        "no Bengali-capable font found; the searchable-PDF text layer for "
        "Bangla cannot be verified on this machine")


def test_bengali_conjuncts_survive_extraction_and_copy():
    """The evidence §6 asks for: actual extraction of actual rendered text."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidate = next(p for p in _bengali_font_candidates() if p.exists())
    pdfmetrics.registerFont(TTFont("NotoBengaliTest", str(candidate)))

    pdf = _draw_invisible_layer(BANGLA_WORDS, "NotoBengaliTest")
    extracted = PdfReader(io.BytesIO(pdf)).pages[0].extract_text() or ""

    for word in BANGLA_WORDS:
        assert word in extracted, (
            f"{word!r} did not survive the round-trip through the text "
            f"layer; got {extracted!r}")
    assert "■" not in extracted, \
        "placeholder boxes in the extracted text"

    # Search: the conjunct must be findable on its own, not only as part of
    # the longer word it was drawn in.
    assert "ক্ষ" in extracted


def test_helvetica_turns_bangla_into_placeholder_boxes():
    """Why the font guard below exists, demonstrated rather than asserted.

    This pins the behaviour the guard prevents. If reportlab ever starts
    rendering Bangla in a standard font, this test fails and the guard can be
    reconsidered -- rather than the guard quietly becoming dead weight.
    """
    pdf = _draw_invisible_layer(["বাংলা"], "Helvetica")
    extracted = PdfReader(io.BytesIO(pdf)).pages[0].extract_text() or ""
    assert "বাংলা" not in extracted
    assert "■" in extracted


# ---------------------------------------------------------------------------
# Duplicate-layer detection
# ---------------------------------------------------------------------------

def test_an_invisible_layer_is_detected_on_a_page_that_has_one():
    pdf = _draw_invisible_layer(["DHAKA"], "Helvetica")
    page = PdfReader(io.BytesIO(pdf)).pages[0]
    assert _has_invisible_text_layer(page) is True


def test_ordinary_visible_text_is_not_mistaken_for_an_ocr_layer():
    from reportlab.pdfgen import canvas as pdf_canvas

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=(400, 400))
    c.setFont("Helvetica", 14)
    c.drawString(20, 350, "ordinary visible text")
    c.showPage()
    c.save()
    page = PdfReader(io.BytesIO(buf.getvalue())).pages[0]
    assert _has_invisible_text_layer(page) is False


def test_a_page_with_no_content_is_not_reported_as_layered():
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=400, height=400)
    buf = io.BytesIO()
    writer.write(buf)
    page = PdfReader(io.BytesIO(buf.getvalue())).pages[0]
    assert _has_invisible_text_layer(page) is False


# ---------------------------------------------------------------------------
# Through the running operation
# ---------------------------------------------------------------------------

def _upload(client, path: Path):
    return client.post("/api/v1/documents", content=path.read_bytes(),
                       params={"filename": path.name,
                               "title": path.name}).json()


def _wait(client, job_id):
    for _ in range(100):
        state = client.get(f"/api/v1/jobs/{job_id}").json()
        if state["status"] in ("succeeded", "failed"):
            return state
        time.sleep(0.3)
    return {"status": "timeout"}


def _job_result(job_id) -> dict:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        return json.loads(job.result_json or "{}")


def _ocr_a_scan(client):
    """Run the real OCR operation over a synthetic scan and return its id."""
    fixture = FIXTURES / "identity-synthetic" / "01_passport_clean.png"
    if not fixture.exists():
        pytest.skip(f"fixture missing: {fixture}")
    doc = _upload(client, fixture)
    job = client.post("/api/v1/ocr/jobs", json={
        "document_id": doc["id"], "language": "eng"}).json()
    state = _wait(client, job["id"])
    if state["status"] != "succeeded":
        pytest.skip(f"OCR did not succeed in this environment: {state}")
    result = _job_result(job["id"])
    ocr_id = result.get("ocr_result_id")
    if not ocr_id:
        pytest.skip("OCR produced no result identifier")
    return doc, ocr_id


def _link_lineage(child_id: str, parent_id: str) -> None:
    """Record parent as a source of child, as the real chain would."""
    from scaner.db.models import Document

    with SessionLocal() as db:
        record = db.get(Document, child_id)
        meta = json.loads(record.metadata_json or "{}")
        ids = meta.setdefault("source_document_ids", [])
        if parent_id not in ids:
            ids.append(parent_id)
        record.metadata_json = json.dumps(meta)
        db.commit()


def _scan_as_pdf(client, image_document_id: str) -> tuple[str, str]:
    """Wrap a scanned image in a PDF through the real operation."""
    versions = client.get(
        f"/api/v1/documents/{image_document_id}/versions").json()["versions"]
    job = client.post("/api/v1/pdf/jobs", json={
        "operation": "image_to_pdf",
        "sources": [{"document_id": image_document_id,
                     "version_id": versions[0]["id"]}],
        "title": "scan as pdf",
    }).json()
    state = _wait(client, job["id"])
    if state["status"] != "succeeded":
        pytest.skip(f"image_to_pdf did not succeed: {state}")
    confirmed = client.post(f"/api/v1/pdf/jobs/{job['id']}/confirm")
    if confirmed.status_code != 200:
        pytest.skip(f"image_to_pdf output could not be confirmed: "
                    f"{confirmed.text[:200]}")
    pdf_id = confirmed.json()["document_id"]
    _link_lineage(pdf_id, image_document_id)
    pdf_versions = client.get(
        f"/api/v1/documents/{pdf_id}/versions").json()["versions"]
    return pdf_id, pdf_versions[0]["id"]


def _run_searchable(client, document_id, version_id, ocr_id, page_index=0):
    job = client.post("/api/v1/pdf/jobs", json={
        "operation": "searchable",
        "sources": [{"document_id": document_id, "version_id": version_id}],
        "ocr_result_id": ocr_id,
        "page_index": page_index,
    }).json()
    return _wait(client, job["id"]), _job_result(job["id"])


def test_a_non_pdf_source_is_refused_with_a_usable_reason(client):
    """It previously raised a bare PdfStreamError, retried three times."""
    doc, ocr_id = _ocr_a_scan(client)
    versions = client.get(
        f"/api/v1/documents/{doc['id']}/versions").json()["versions"]
    state, _ = _run_searchable(client, doc["id"], versions[0]["id"], ocr_id)
    assert state["status"] == "failed", state
    assert state["error_code"] == "pdf.not_a_pdf", state["error_code"]
    assert state["attempts"] == 1, \
        f"a deterministic refusal was retried {state['attempts']} times"


def test_a_native_text_page_is_skipped_rather_than_double_layered(client):
    native = FIXTURES / "pdf-synthetic" / "native_english.pdf"
    if not native.exists():
        pytest.skip(f"fixture missing: {native}")
    doc, ocr_id = _ocr_a_scan(client)

    # Point the searchable operation at a born-digital PDF whose lineage
    # includes the OCR'd document, so only the duplicate guard can stop it.
    pdf_doc = _upload(client, native)
    _link_lineage(pdf_doc["id"], doc["id"])
    versions = client.get(
        f"/api/v1/documents/{pdf_doc['id']}/versions").json()["versions"]

    state, result = _run_searchable(client, pdf_doc["id"],
                                    versions[0]["id"], ocr_id)
    assert state["status"] == "succeeded", state
    assert result.get("skipped_duplicate_layer") is True, \
        "a second text layer was added to a page that already has text"
    assert result.get("skip_reason") == "page_already_has_native_text", \
        result.get("skip_reason")


def test_a_scanned_page_gets_a_text_layer_and_becomes_searchable(client):
    doc, ocr_id = _ocr_a_scan(client)
    pdf_id, version_id = _scan_as_pdf(client, doc["id"])

    state, result = _run_searchable(client, pdf_id, version_id, ocr_id)
    assert state["status"] == "succeeded", state
    assert result.get("skipped_duplicate_layer") is not True, result
    assert result.get("text_layer_words", 0) > 0, result
    assert result.get("text_layer_mode") == \
        "invisible_overlay_render_mode_3", result
    assert result.get("ocr_result_id") == ocr_id, \
        "the output does not name the OCR result it was built from"

    # The page must now actually be searchable: read the output back.
    confirmed = client.post(f"/api/v1/pdf/jobs/{state['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    out_id = confirmed.json()["document_id"]
    body = client.get(f"/api/v1/documents/{out_id}/download").content
    reader = PdfReader(io.BytesIO(body))
    extracted = (reader.pages[0].extract_text() or "")
    assert extracted.strip(), \
        "the output claims a text layer but extracts nothing"
    assert _has_invisible_text_layer(reader.pages[0]), \
        "the text layer is not invisible, so it will print over the scan"
    assert len(reader.pages) == 1


def test_running_searchable_twice_does_not_stack_a_second_layer(client):
    """The defect: a page made searchable once classifies as mixed, not
    native_text, so the old guard let a second layer through."""
    doc, ocr_id = _ocr_a_scan(client)
    pdf_id, version_id = _scan_as_pdf(client, doc["id"])

    first_state, first = _run_searchable(client, pdf_id, version_id, ocr_id)
    assert first_state["status"] == "succeeded", first_state
    if first.get("skipped_duplicate_layer"):
        pytest.skip("the source page already carried a text layer")
    assert first.get("text_layer_words", 0) > 0, first

    confirmed = client.post(f"/api/v1/pdf/jobs/{first_state['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    out_id = confirmed.json()["document_id"]
    _link_lineage(out_id, doc["id"])
    out_versions = client.get(
        f"/api/v1/documents/{out_id}/versions").json()["versions"]

    second_state, second = _run_searchable(client, out_id,
                                           out_versions[0]["id"], ocr_id)
    assert second_state["status"] == "succeeded", second_state
    assert second.get("skipped_duplicate_layer") is True, (
        "a second invisible text layer was stacked on an already-searchable "
        f"page: {second}")
    assert second.get("skip_reason") == \
        "page_already_has_an_ocr_text_layer", second.get("skip_reason")

    # And the twice-processed output must still extract each word once.
    body = client.get(f"/api/v1/documents/{out_id}/download").content
    text = PdfReader(io.BytesIO(body)).pages[0].extract_text() or ""
    words = [w for w in text.split() if len(w) > 3]
    if words:
        sample = words[0]
        assert text.count(sample) == 1, \
            f"{sample!r} appears {text.count(sample)} times: duplicate layer"


def test_the_result_reports_which_font_wrote_the_text_layer(client):
    """An operator cannot judge a Bangla output without knowing this."""
    doc, ocr_id = _ocr_a_scan(client)
    pdf_id, version_id = _scan_as_pdf(client, doc["id"])
    state, result = _run_searchable(client, pdf_id, version_id, ocr_id)
    assert state["status"] == "succeeded", state
    if result.get("skipped_duplicate_layer"):
        pytest.skip("skipped as a duplicate layer")
    assert "text_layer_font" in result
    assert "complex_script" in result


def test_bangla_ocr_text_is_refused_when_no_font_can_be_loaded(client,
                                                               monkeypatch):
    """Rather than writing a text layer of placeholder boxes."""
    doc, ocr_id = _ocr_a_scan(client)
    pdf_id, version_id = _scan_as_pdf(client, doc["id"])

    # Replace the OCR words with Bangla, and make every font candidate fail.
    from scaner.modules.ocr.router import _read_encrypted, _store_encrypted

    with SessionLocal() as db:
        record = db.get(OcrResult, ocr_id)
        assert record is not None
        raw = json.loads(_read_encrypted(record.raw_storage_key,
                                         record.raw_encryption_json))
        if not raw.get("words"):
            pytest.skip("OCR produced no words here")
        for index, word in enumerate(raw["words"]):
            word["text"] = BANGLA_WORDS[index % len(BANGLA_WORDS)]
        key, enc = _store_encrypted(record.workspace_id, "ocr-raw",
                                    json.dumps(raw).encode())
        record.raw_storage_key, record.raw_encryption_json = key, enc
        db.commit()

    from scaner.modules.pdf import router as pdf_router
    monkeypatch.setattr(pdf_router, "_bengali_font_candidates", lambda: [])

    state, _ = _run_searchable(client, pdf_id, version_id, ocr_id)
    assert state["status"] == "failed", (
        "a Bangla text layer was written with no Bengali font: it would "
        f"contain only placeholder boxes. {state}")
    assert state["error_code"] == "pdf.font_unavailable", state["error_code"]
    assert state["attempts"] == 1, \
        f"a deterministic refusal was retried {state['attempts']} times"
