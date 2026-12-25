"""REC-04 section 6: redaction verified by output, not by intent.

The brief requires redaction to be checked against "output pixels, extracted
text, metadata and embedded objects". Doing that found two defects in the
REC-03 implementation, both of which these tests now pin:

* only page 1 was processed, so a multi-page document came back as a
  one-page document -- data loss reported as success;
* a born-digital PDF could not be redacted at all, and the deterministic
  failure was retried three times.

A redaction test that only asserts "the job succeeded" is the test this
replaces.
"""
import io
import os

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from scaner.modules.pdf import redaction  # noqa: E402

SECRET = "SYN000142"
KEEP = "PUBLICWORD"


def _text_pdf(lines_per_page, pages=1) -> bytes:
    """A born-digital PDF: real text, no embedded raster."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas as pdf_canvas

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    for page in range(pages):
        c.setFont("Helvetica", 12)
        for index, text in enumerate(lines_per_page):
            # 100pt from the top, 20pt apart.
            c.drawString(72, height - 100 - index * 20, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def _image_pdf(pages=1) -> bytes:
    from PIL import Image

    from scaner.modules.scan.processing import images_to_a4_pdf
    images = []
    for _ in range(pages):
        img = Image.new("RGB", (600, 800), (255, 255, 255))
        out = io.BytesIO()
        img.save(out, "PNG")
        images.append(out.getvalue())
    return images_to_a4_pdf(images, 0)


def _all_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------

def test_redaction_with_no_regions_is_refused(_=None):
    """A document that claims to be redacted but is not is worse than an
    error, so an empty region list is refused rather than passed through."""
    with pytest.raises(redaction.RedactionError) as caught:
        redaction.redact_pdf(_text_pdf([SECRET]), [])
    assert caught.value.code == "redact.no_regions"


@pytest.mark.parametrize("bad", [
    {"x": 10, "y": 10, "width": 0, "height": 20},
    {"x": 10, "y": 10, "width": 20, "height": -5},
    {"x": "left", "y": 10, "width": 20, "height": 20},
    {"y": 10, "width": 20, "height": 20},
])
def test_a_malformed_region_is_refused(bad):
    with pytest.raises(redaction.RedactionError):
        redaction.redact_pdf(_text_pdf([SECRET]), [bad])


def test_a_region_naming_a_page_that_does_not_exist_is_refused():
    with pytest.raises(redaction.RedactionError) as caught:
        redaction.redact_pdf(
            _text_pdf([SECRET], pages=2),
            [{"x": 50, "y": 50, "width": 300, "height": 40, "page": 9}])
    assert caught.value.code == "redact.page_out_of_range"


# ---------------------------------------------------------------------------
# A born-digital PDF: the case that could not be redacted at all
# ---------------------------------------------------------------------------

def test_a_text_pdf_can_be_redacted_and_the_text_is_gone():
    source = _text_pdf([SECRET, KEEP])
    assert SECRET in _all_text(source), "the fixture must start with the text"

    output, report = redaction.redact_pdf(
        source,
        # The first line sits 100pt below the top; lines are 20pt apart,
        # so the region must be shorter than that to target one line.
        [{"x": 60, "y": 86, "width": 400, "height": 16}])

    assert report["irreversible"] is True
    assert report["paths"] == ["text"]
    assert report["words_removed"] >= 1

    extracted = _all_text(output)
    assert SECRET not in extracted, \
        "the redacted text is still extractable from the output"
    assert KEEP in extracted, \
        "redaction removed content outside the region"


def test_the_redacted_text_is_absent_from_the_raw_bytes():
    """Extraction can miss text that a grep would find.

    A black rectangle drawn over a still-present content stream passes a
    naive extraction check on some readers but not this one.
    """
    source = _text_pdf([SECRET, KEEP])
    output, _ = redaction.redact_pdf(
        source, [{"x": 60, "y": 86, "width": 400, "height": 16}])

    # Content streams are compressed, so decompress every page before looking.
    import zlib
    blobs = [output]
    reader = PdfReader(io.BytesIO(output))
    for page in reader.pages:
        try:
            blobs.append(bytes(page.get_contents().get_data()))
        except Exception:                                   # noqa: BLE001
            pass
        for raw in (output,):
            try:
                blobs.append(zlib.decompress(raw))
            except Exception:                               # noqa: BLE001
                pass
    haystack = b"".join(blobs)
    assert SECRET.encode() not in haystack, \
        "the redacted value survives in the output bytes"


# ---------------------------------------------------------------------------
# Multi-page: the data-loss defect
# ---------------------------------------------------------------------------

def test_every_page_survives_a_redaction():
    """REC-03 returned page 1 only, discarding the rest without a word."""
    source = _text_pdf([SECRET, KEEP], pages=4)
    output, report = redaction.redact_pdf(
        source, [{"x": 60, "y": 86, "width": 400, "height": 16}])
    assert report["pages"] == 4
    assert len(PdfReader(io.BytesIO(output)).pages) == 4, \
        "pages were silently dropped by the redaction"


def test_redaction_applies_to_every_page_when_no_page_is_named():
    source = _text_pdf([SECRET, KEEP], pages=3)
    output, report = redaction.redact_pdf(
        source, [{"x": 60, "y": 86, "width": 400, "height": 16}])
    assert report["pages_redacted"] == 3
    assert SECRET not in _all_text(output)
    assert _all_text(output).count(KEEP) == 3


def test_a_region_can_target_one_page_only():
    source = _text_pdf([SECRET, KEEP], pages=3)
    output, report = redaction.redact_pdf(
        source,
        [{"x": 60, "y": 86, "width": 400, "height": 16, "page": 2}])
    assert report["pages"] == 3
    assert report["pages_redacted"] == 1
    # Two of the three pages must still carry it; one must not.
    assert _all_text(output).count(SECRET) == 2


def test_multiple_regions_on_the_same_page_are_all_applied():
    source = _text_pdf([SECRET, KEEP, "THIRDLINE"])
    output, report = redaction.redact_pdf(source, [
        {"x": 60, "y": 86, "width": 400, "height": 16},     # line 1
        {"x": 60, "y": 126, "width": 400, "height": 16},    # line 3
    ])
    assert report["regions"] == 2
    extracted = _all_text(output)
    assert SECRET not in extracted
    assert "THIRDLINE" not in extracted
    assert KEEP in extracted, "the untargeted middle line was removed"


# ---------------------------------------------------------------------------
# Scanned pages
# ---------------------------------------------------------------------------

def test_a_raster_page_is_rebuilt_from_the_painted_image():
    output, report = redaction.redact_pdf(
        _image_pdf(pages=2),
        [{"x": 50, "y": 50, "width": 200, "height": 100}])
    assert report["paths"] == ["raster"]
    assert report["pages"] == 2
    assert report["pages_redacted"] == 2
    assert len(PdfReader(io.BytesIO(output)).pages) == 2


def test_the_original_image_object_is_not_carried_into_the_output():
    """Covering an image leaves it recoverable; the original must be gone."""
    from PIL import Image

    from scaner.modules.scan.processing import images_to_a4_pdf

    marker = Image.new("RGB", (400, 400), (255, 0, 0))
    out = io.BytesIO()
    marker.save(out, "PNG")
    source = images_to_a4_pdf([out.getvalue()], 0)

    source_images = [img.data for page in PdfReader(io.BytesIO(source)).pages
                     for img in page.images]
    assert source_images, "the fixture must embed an image"

    output, _ = redaction.redact_pdf(
        source, [{"x": 0, "y": 0, "width": 1000, "height": 1000}])
    output_images = [img.data for page in PdfReader(io.BytesIO(output)).pages
                     for img in page.images]
    for original in source_images:
        assert original not in output_images, \
            "the original image object survives in the redacted output"


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

def test_the_output_carries_no_metadata_from_the_source():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas as pdf_canvas

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    c.setTitle("ARIF CHOWDHURY passport")
    c.setAuthor("Confidential Author")
    c.setSubject("Contains SYN000142")
    c.setFont("Helvetica", 12)
    c.drawString(72, A4[1] - 100, SECRET)
    c.showPage()
    c.save()
    source = buf.getvalue()

    assert "ARIF CHOWDHURY passport" in str(
        PdfReader(io.BytesIO(source)).metadata)

    output, _ = redaction.redact_pdf(
        source, [{"x": 60, "y": 86, "width": 400, "height": 16}])
    metadata = str(PdfReader(io.BytesIO(output)).metadata or {})
    for leaked in ("ARIF CHOWDHURY", "Confidential Author", SECRET):
        assert leaked not in metadata, \
            f"source metadata survived redaction: {leaked}"


# ---------------------------------------------------------------------------
# Disclosure
# ---------------------------------------------------------------------------

def test_the_report_discloses_the_text_path_fidelity_limit():
    """An operator must not believe they are handing over a pixel-faithful
    document when the text path has re-drawn it in a standard font."""
    _, report = redaction.redact_pdf(
        _text_pdf([SECRET, KEEP]),
        [{"x": 60, "y": 86, "width": 400, "height": 16}])
    fidelity = report["per_page"][0]["fidelity"]
    assert "NOT typography-faithful" in fidelity
    assert "not preserved" in fidelity


def test_the_report_states_the_method_and_counts(_=None):
    _, report = redaction.redact_pdf(
        _text_pdf([SECRET, KEEP], pages=2),
        [{"x": 60, "y": 86, "width": 400, "height": 16}])
    assert report["method"] == "rebuilt_from_surviving_content"
    assert report["pages"] == 2
    assert report["regions"] == 1
    assert report["words_removed"] >= 2
    assert len(report["per_page"]) == 2


# ---------------------------------------------------------------------------
# Output pixels
# ---------------------------------------------------------------------------

def test_the_output_pixels_inside_the_region_are_black_and_outside_are_not():
    """The brief asks for pixel evidence, so this reads the pixels back.

    No PDF rasterizer is installed in this environment (no pymupdf, pdfium or
    pdf2image), so this checks the raster path, where the page image itself
    can be read out of the output and sampled. The vector black mark drawn on
    the text path is not pixel-checked here; that limit is recorded in the
    REC-04 PDF integrity evidence rather than left implied.
    """
    import io as io_mod

    from PIL import Image

    from scaner.modules.scan.processing import images_to_a4_pdf

    canvas = Image.new("RGB", (600, 800), (255, 255, 255))
    source = io_mod.BytesIO()
    canvas.save(source, "PNG")
    pdf = images_to_a4_pdf([source.getvalue()], 0)

    page = PdfReader(io.BytesIO(pdf)).pages[0]
    page_w = float(page.mediabox.width)
    page_h = float(page.mediabox.height)

    region = {"x": 0.0, "y": 0.0,
              "width": page_w / 2.0, "height": page_h / 2.0}
    output, report = redaction.redact_pdf(pdf, [region])
    assert report["paths"] == ["raster"]

    images = [img.data for p in PdfReader(io.BytesIO(output)).pages
              for img in p.images]
    assert len(images) == 1, "expected exactly one rebuilt page image"
    painted = Image.open(io.BytesIO(images[0])).convert("RGB")

    # The region covers the top-left quarter of the page.
    inside = painted.getpixel((painted.width // 4, painted.height // 4))
    outside = painted.getpixel((painted.width * 3 // 4,
                                painted.height * 3 // 4))
    assert inside == (0, 0, 0), \
        f"pixels inside the redaction are not black: {inside}"
    assert outside != (0, 0, 0), \
        "redaction blackened pixels outside the region"


def test_an_undecodable_page_image_is_refused_not_passed_through():
    """A page whose image cannot be read must not come back unredacted."""
    from pypdf import PdfWriter as Writer
    from pypdf.generic import (DecodedStreamObject, DictionaryObject,
                               NameObject, NumberObject)

    from PIL import Image

    from scaner.modules.scan.processing import images_to_a4_pdf

    blank = io.BytesIO()
    Image.new("RGB", (100, 100), (255, 255, 255)).save(blank, "PNG")
    pdf = images_to_a4_pdf([blank.getvalue()], 0)

    reader = PdfReader(io.BytesIO(pdf))
    page = reader.pages[0]
    # Replace the image bytes with something no decoder will accept.
    broken = DecodedStreamObject()
    broken.set_data(b"not an image at all")
    broken[NameObject("/Type")] = NameObject("/XObject")
    broken[NameObject("/Subtype")] = NameObject("/Image")
    broken[NameObject("/Width")] = NumberObject(100)
    broken[NameObject("/Height")] = NumberObject(100)
    broken[NameObject("/ColorSpace")] = NameObject("/DeviceRGB")
    broken[NameObject("/BitsPerComponent")] = NumberObject(8)
    broken[NameObject("/Filter")] = NameObject("/DCTDecode")

    resources = page["/Resources"]
    xobjects = resources.get("/XObject", DictionaryObject())
    name = next(iter(xobjects.keys()))
    writer = Writer()
    writer.add_page(page)
    writer_page = writer.pages[0]
    writer_page["/Resources"]["/XObject"][NameObject(name)] = \
        writer._add_object(broken)
    buf = io.BytesIO()
    writer.write(buf)

    with pytest.raises(redaction.RedactionError) as caught:
        redaction.redact_pdf(
            buf.getvalue(), [{"x": 0, "y": 0, "width": 100, "height": 100}])
    assert caught.value.code == "redact.unreadable_image"


# ---------------------------------------------------------------------------
# Mixed and unsupported pages
# ---------------------------------------------------------------------------

def _mixed_pdf() -> bytes:
    """A scan with a live text layer over it, as a searchable PDF has."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as pdf_canvas
    from PIL import Image

    scan = io.BytesIO()
    Image.new("RGB", (600, 800), (240, 240, 240)).save(scan, "PNG")
    scan.seek(0)

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    c.drawImage(ImageReader(scan), 0, 0, width=width, height=height,
                preserveAspectRatio=False, mask=None)
    c.setFont("Helvetica", 12)
    c.drawString(72, height - 100, SECRET)
    c.drawString(72, height - 140, KEEP)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_a_mixed_page_keeps_its_text_layer_and_still_redacts():
    """Choosing the raster path alone silently dropped the text layer."""
    source = _mixed_pdf()
    assert SECRET in _all_text(source)

    output, report = redaction.redact_pdf(
        source, [{"x": 60, "y": 86, "width": 400, "height": 16}])
    assert report["paths"] == ["mixed"], report["paths"]

    extracted = _all_text(output)
    assert SECRET not in extracted, "the redacted text survives"
    assert KEEP in extracted, \
        "the page's text layer was dropped by the raster path"
    assert [img for p in PdfReader(io.BytesIO(output)).pages
            for img in p.images], "the scanned layer was dropped"


def test_a_page_with_several_images_is_refused_rather_than_half_redacted():
    """Only the first image is rebuilt, so this layout is disclosed."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as pdf_canvas
    from PIL import Image

    tiles = []
    for shade in ((255, 0, 0), (0, 0, 255)):
        buf = io.BytesIO()
        Image.new("RGB", (200, 200), shade).save(buf, "PNG")
        buf.seek(0)
        tiles.append(buf)

    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    c.drawImage(ImageReader(tiles[0]), 40, 500, width=200, height=200,
                mask=None)
    c.drawImage(ImageReader(tiles[1]), 40, 200, width=200, height=200,
                mask=None)
    c.showPage()
    c.save()

    with pytest.raises(redaction.RedactionError) as caught:
        redaction.redact_pdf(
            buf.getvalue(), [{"x": 40, "y": 40, "width": 200, "height": 200}])
    assert caught.value.code == "redact.multiple_images_unsupported"
    assert "would lose content" in caught.value.message


def test_an_encrypted_document_is_refused():
    from pypdf import PdfWriter as Writer

    source = _text_pdf([SECRET])
    writer = Writer()
    for page in PdfReader(io.BytesIO(source)).pages:
        writer.add_page(page)
    writer.encrypt("synthetic-password")
    buf = io.BytesIO()
    writer.write(buf)

    with pytest.raises(redaction.RedactionError) as caught:
        redaction.redact_pdf(
            buf.getvalue(), [{"x": 60, "y": 86, "width": 400, "height": 16}])
    assert caught.value.code == "redact.protected"


# ---------------------------------------------------------------------------
# What the operator is actually shown
# ---------------------------------------------------------------------------

def test_the_fidelity_disclosure_reaches_the_job_result():
    """A disclosure the API strips out is not a disclosure.

    The job-result allow-list dropped the whole redaction report, so an
    operator deciding whether an output was safe to hand over could not see
    that its typography had been rebuilt.
    """
    import json

    from scaner.db.models import Job
    from scaner.modules.jobs.router import job_result_view

    _, report = redaction.redact_pdf(
        _text_pdf([SECRET, KEEP]),
        [{"x": 60, "y": 86, "width": 400, "height": 16}])

    job = Job(type="pdf_operation", status="succeeded")
    job.result_json = json.dumps({"operation": "redact", "pending": True,
                                  "redaction": report,
                                  "storage_key": "vault/secret/path.enc"})
    view = job_result_view(job)

    assert view["redaction"]["irreversible"] is True
    assert view["redaction"]["method"] == "rebuilt_from_surviving_content"
    assert "NOT typography-faithful" in \
        view["redaction"]["per_page"][0]["fidelity"]
    assert "storage_key" not in view, \
        "the allow-list stopped filtering the rest of the result"


def test_the_published_block_is_itself_filtered():
    """A new key added to the report must not auto-publish."""
    import json

    from scaner.db.models import Job
    from scaner.modules.jobs.router import job_result_view

    job = Job(type="pdf_operation", status="succeeded")
    job.result_json = json.dumps({
        "redaction": {"irreversible": True,
                      "recovery_key": "should-never-be-published"}})
    view = job_result_view(job)
    assert view["redaction"] == {"irreversible": True}


# ---------------------------------------------------------------------------
# Signed and protected documents, through the real endpoint
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from scaner.db.models import Base
    from scaner.db.session import engine
    from scaner.main import app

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


def _signed_pdf() -> bytes:
    """A document whose AcroForm declares a signature field."""
    from pypdf import PdfWriter as Writer
    from pypdf.generic import (ArrayObject, DictionaryObject, NameObject,
                               NumberObject)

    writer = Writer()
    for page in PdfReader(io.BytesIO(_text_pdf([SECRET, KEEP]))).pages:
        writer.add_page(page)
    acroform = DictionaryObject()
    acroform[NameObject("/Fields")] = ArrayObject()
    acroform[NameObject("/SigFlags")] = NumberObject(3)
    writer._root_object[NameObject("/AcroForm")] = \
        writer._add_object(acroform)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _submit_redaction(client, data: bytes, filename: str):
    import time as time_mod

    doc = client.post("/api/v1/documents", content=data,
                      params={"filename": filename,
                              "title": filename}).json()
    versions = client.get(
        f"/api/v1/documents/{doc['id']}/versions").json()["versions"]
    job = client.post("/api/v1/pdf/jobs", json={
        "operation": "redact",
        "sources": [{"document_id": doc["id"],
                     "version_id": versions[0]["id"]}],
        "regions": [{"x": 60, "y": 86, "width": 400, "height": 16}],
    }).json()
    for _ in range(80):
        state = client.get(f"/api/v1/jobs/{job['id']}").json()
        if state["status"] in ("succeeded", "failed"):
            return state
        time_mod.sleep(0.3)
    return {"status": "timeout"}


def test_a_signed_document_is_refused_rather_than_silently_altered(client):
    """The protected/signed gate sat after the redact branch had returned.

    Redaction exists to change the bytes, so it is the operation most
    certain to break a signature. Refusing is the only honest answer.
    """
    state = _submit_redaction(client, _signed_pdf(), "signed_synthetic.pdf")
    assert state["status"] == "failed", \
        f"a signed document was redacted anyway: {state}"
    assert state["attempts"] == 1, \
        f"a deterministic refusal was retried {state['attempts']} times"
    assert state["error_code"] == "pdf.signed", \
        ("the operator is told only the exception class, not why it was "
         f"refused: {state['error_code']}")


def test_a_password_protected_document_is_refused(client):
    from pypdf import PdfWriter as Writer

    writer = Writer()
    for page in PdfReader(io.BytesIO(_text_pdf([SECRET]))).pages:
        writer.add_page(page)
    writer.encrypt("synthetic-password")
    buf = io.BytesIO()
    writer.write(buf)

    state = _submit_redaction(client, buf.getvalue(),
                              "protected_synthetic.pdf")
    assert state["status"] == "failed", \
        f"a protected document was redacted anyway: {state}"
    assert state["attempts"] == 1
    assert state["error_code"] == "pdf.protected", state["error_code"]


def test_an_ordinary_document_still_redacts_through_the_endpoint(client):
    """The guard must refuse the two cases above and nothing else."""
    state = _submit_redaction(client, _text_pdf([SECRET, KEEP]),
                              "plain_synthetic.pdf")
    assert state["status"] == "succeeded", state
    report = state["result"]["redaction"]
    assert report["irreversible"] is True
    assert report["words_removed"] >= 1
