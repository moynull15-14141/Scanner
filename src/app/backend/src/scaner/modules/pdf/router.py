import io
import json
import os

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from pypdf import PdfReader, PdfWriter
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import DocumentVersion, Job
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.scan import processing

router = APIRouter(prefix="/api/v1/pdf", tags=["pdf"])


class PdfJobBody(BaseModel):
    operation: str  # merge|split|extract|reorder|rotate|remove|image_to_pdf
    sources: list[dict]  # {document_id, version_id, pages:[int]}
    title: str = "PDF output"
    storage_area: str = "workspace"
    rotation: int = 90
    margin_pt: float = 36
    orientation: str = "portrait"
    ocr_result_id: str = ""
    quality: int = 70
    format: str = "png"
    regions: list[dict] = []
    page_index: int = 0


def _has_invisible_text_layer(page) -> bool:
    """Does this page already carry an invisible (OCR) text layer?

    Duplicate-layer prevention previously keyed on ``content_kind ==
    "native_text"`` alone. A scanned page that had already been made
    searchable classifies as ``mixed``, not ``native_text``, so running the
    operation twice stacked a second invisible layer on top of the first:
    every word then extracted and copied twice, and a search matched the same
    position twice. This looks at the page itself instead of guessing from a
    character count.

    Invisible text is text rendering mode 3 (``3 Tr``).
    """
    try:
        contents = page.get_contents()
        if contents is None:
            return False
        data = bytes(contents.get_data())
    except Exception:                                      # noqa: BLE001
        return False
    # "3 Tr" with any run of whitespace between the operand and operator.
    import re as _re
    return bool(_re.search(rb"(?<![0-9])3\s+Tr\b", data))


def _bengali_font_candidates() -> list:
    """Bengali-capable TrueType fonts, in preference order, per platform.

    Searchable-PDF generation previously globbed only
    ``/usr/share/fonts/**/NotoSansBengali*.ttf``. On Windows nothing matched,
    so the text layer fell back to Helvetica and every Bengali glyph was
    written as U+25A0, defeating C14 search and copy. This is the same
    Linux-absolute-path defect class as F-OCR-001, in the PDF module.

    ``SCANER_BENGALI_FONT`` overrides the search for packaging and testing.
    """
    import glob as _glob
    import sys as _sys
    from pathlib import Path as _Path

    override = os.environ.get("SCANER_BENGALI_FONT", "").strip()
    if override:
        return [_Path(override)]

    found: list = []
    # Workspace-local font shipped beside the bundled OCR engine, if any.
    tools = _Path(__file__).resolve().parents[6] / "feasibility" / "tools"
    found += [_Path(p) for p in
              _glob.glob(str(tools / "fonts" / "*Bengali*.ttf"))]

    if _sys.platform == "win32":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        fonts = _Path(windir) / "Fonts"
        # Nirmala UI ships with Windows 10/11 and covers Bengali.
        for name in ("NotoSansBengali-Regular.ttf", "Nirmala.ttf",
                     "NirmalaS.ttf", "NirmalaB.ttf", "vrinda.ttf"):
            candidate = fonts / name
            if candidate.exists():
                found.append(candidate)
        local = _Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" \
            / "Windows" / "Fonts"
        found += [_Path(p) for p in _glob.glob(str(local / "*Bengali*.ttf"))]
    else:
        found += [_Path(p) for p in _glob.glob(
            "/usr/share/fonts/**/NotoSansBengali*.ttf", recursive=True)]
        found += [_Path(p) for p in _glob.glob(
            "/usr/share/fonts/**/*Bengali*.ttf", recursive=True)]
    return found


def inspect_pdf(data: bytes) -> dict:
    reader = PdfReader(io.BytesIO(data))
    protected = reader.is_encrypted
    signed = False
    has_script = False
    try:
        root = reader.trailer["/Root"]
        signed = "/AcroForm" in root and "/SigFlags" in root["/AcroForm"]
        has_script = "/OpenAction" in root or "/AA" in root
    except Exception:
        pass
    pages = []
    if not protected:
        for page in reader.pages:
            box = page.mediabox
            text = page.extract_text() or ""
            images = len(page.images) if "/XObject" in (
                page.get("/Resources") or {}) else 0
            kind = ("native_text" if len(text.strip()) > 20 and not images
                    else "mixed" if len(text.strip()) > 20
                    else "scanned")
            pages.append({"width_pt": float(box.width),
                          "height_pt": float(box.height),
                          "rotation": int(page.get("/Rotate", 0)),
                          "content_kind": kind,
                          "text_chars": len(text.strip())})
    return {"page_count": len(pages) if not protected else None, "protected": protected,
            "signed": signed, "has_embedded_script": has_script,
            "pages": pages}


def _source_bytes(db, workspace_id, source):
    document = doc_service.get_scoped(db, source["document_id"], workspace_id)
    version_id = source.get("version_id") or document.current_version_id
    version = db.get(DocumentVersion, version_id)
    if version is None or version.document_id != document.id:
        raise ApiError(404, "document.version_not_found", "Version not found")
    return document, version, doc_service.read_version_bytes(document, version)


@router.get("/inspect/{document_id}")
def inspect(document_id: str, db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.read"))):
    document, version, data = _source_bytes(
        db, session.workspace_id, {"document_id": document_id})
    if version.mime_type != "application/pdf":
        raise ApiError(422, "pdf.not_pdf", "Document is not a PDF")
    return {"document_id": document.id, "version_id": version.id,
            **inspect_pdf(data)}


def run_pdf_job(db, job: Job) -> None:
    payload = json.loads(job.payload_json)
    operation = payload["operation"]
    sources = payload["sources"]
    provenance = []
    extra = {}
    if operation == "image_to_pdf":
        images = []
        for source in sources:
            document, version, data = _source_bytes(db, job.workspace_id, source)
            images.append(data)
            provenance.append({"document_id": document.id,
                               "version_id": version.id})
        output = processing.images_to_a4_pdf(
            images, payload.get("margin_pt", 36))
    elif operation in ("searchable", "compress", "convert_image", "redact"):
        output, provenance, extra = _advanced_operation(db, job, payload)
    else:
        writer = PdfWriter()
        for source in sources:
            document, version, data = _source_bytes(db, job.workspace_id, source)
            info = inspect_pdf(data)
            if info["protected"]:
                raise ApiError(422, "pdf.protected",
                               "Password-protected PDF operations are blocked")
            if info["signed"]:
                raise ApiError(422, "pdf.signed",
                               "Signed PDF modification is blocked to "
                               "preserve signature validity")
            reader = PdfReader(io.BytesIO(data))
            pages = source.get("pages") or list(range(len(reader.pages)))
            if operation == "remove":
                pages = [i for i in range(len(reader.pages))
                         if i not in set(pages)]
            for index in pages:
                if index < 0 or index >= len(reader.pages):
                    raise ApiError(422, "pdf.page_out_of_range",
                                   f"Page {index + 1} out of range")
                page = reader.pages[index]
                if operation == "rotate":
                    page.rotate(payload.get("rotation", 90))
                writer.add_page(page)
            provenance.append({"document_id": document.id,
                               "version_id": version.id, "pages": pages})
        if len(writer.pages) == 0:
            raise ApiError(422, "pdf.no_pages", "Operation produced no pages")
        buf = io.BytesIO()
        writer.write(buf)
        output = buf.getvalue()
    job.progress = 80
    db.commit()
    # Encrypted pending output: derivative is committed only after preview
    # and explicit user confirmation (PH-08.02A).
    from scaner.modules.ocr.router import _store_encrypted
    storage_key, encryption_json = _store_encrypted(
        job.workspace_id, f"pdf-pending-{job.id}", output)
    result = {"pending": True, "operation": operation,
              "pending_storage_key": storage_key,
              "pending_encryption_json": encryption_json,
              "title": payload.get("title", "PDF output"),
              "storage_area": payload.get("storage_area", "workspace"),
              "format": payload.get("format", "png"),
              "sources": provenance}
    if output[:4] == b"%PDF":
        result["page_count"] = inspect_pdf(output)["page_count"]
    result.update(extra)
    job.result_json = json.dumps(result)
    job.progress = 100
    db.commit()


@router.post("/jobs", status_code=202)
def create_pdf_job(body: PdfJobBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    if body.operation not in ("merge", "split", "extract", "reorder",
                              "rotate", "remove", "image_to_pdf",
                              "searchable", "compress", "convert_image",
                              "redact"):
        raise ApiError(422, "pdf.invalid_operation", "Unknown operation")
    if not body.sources:
        raise ApiError(422, "pdf.no_sources", "Select at least one source")
    for source in body.sources:
        _source_bytes(db, session.workspace_id, source)
    job = Job(workspace_id=session.workspace_id, type="pdf_operation",
              payload_json=json.dumps(body.model_dump()),
              created_by=session.user_id)
    db.add(job)
    db.flush()
    audit(db, "pdf.job_created", session.workspace_id, session.user_id,
          "job", job.id)
    db.commit()
    return {"id": job.id, "status": job.status}


def _advanced_operation(db, job, payload):
    operation = payload["operation"]
    source = payload["sources"][0]
    document, version, data = _source_bytes(db, job.workspace_id, source)
    provenance = [{"document_id": document.id, "version_id": version.id}]
    extra = {"before_bytes": len(data)}
    if operation == "convert_image":
        from PIL import Image
        if version.mime_type == "application/pdf":
            reader = PdfReader(io.BytesIO(data))
            images = reader.pages[0].images
            if not images:
                raise ApiError(422, "pdf.no_embedded_image",
                               "No embedded image to convert")
            img = Image.open(io.BytesIO(images[0].data)).convert("RGB")
        else:
            img = Image.open(io.BytesIO(data)).convert("RGB")
        buf = io.BytesIO()
        fmt = "JPEG" if payload.get("format") == "jpeg" else "PNG"
        img.save(buf, fmt, quality=payload.get("quality", 85))
        extra["after_bytes"] = len(buf.getvalue())
        return buf.getvalue(), provenance, extra
    if operation == "redact":
        # The protected/signed gate below sits after this branch returned,
        # so a redaction of a signed document altered it without a word.
        # "Never silently alter signed documents" applies to redaction most
        # of all, because its whole purpose is to change the bytes.
        if version.mime_type == "application/pdf":
            guard = inspect_pdf(data)
            if guard["protected"]:
                raise ApiError(422, "pdf.protected",
                               "Remove the password through the authorized "
                               "endpoint first; redacting a protected "
                               "document would silently fail.")
            if guard["signed"]:
                raise ApiError(
                    422, "pdf.signed",
                    "This document carries a signature. Redacting it would "
                    "invalidate that signature, so it is refused rather than "
                    "altered silently. Export an unsigned copy first.")

        # Multi-page, multi-region, irreversible. See modules/pdf/redaction.py
        # for why this moved out of here: the inline version processed only
        # page 1 (so a ten-page document came back as one page) and refused
        # any PDF without an embedded raster, which is every born-digital
        # text PDF.
        from scaner.modules.pdf import redaction

        try:
            if version.mime_type == "application/pdf":
                output, report = redaction.redact_pdf(
                    data, payload.get("regions", []))
            else:
                # A bare image: paint the regions and wrap the result.
                from PIL import Image, ImageDraw
                regions = redaction.parse_regions(payload.get("regions", []))
                img = Image.open(io.BytesIO(data)).convert("RGB")
                draw = ImageDraw.Draw(img)
                for region in regions:
                    draw.rectangle(list(region.box), fill=(0, 0, 0))
                painted = io.BytesIO()
                img.save(painted, "PNG")
                raw_pdf = processing.images_to_a4_pdf([painted.getvalue()], 0)
                clean = PdfWriter()
                for page in PdfReader(io.BytesIO(raw_pdf)).pages:
                    clean.add_page(page)
                clean.add_metadata({})
                out_buf = io.BytesIO()
                clean.write(out_buf)
                output = out_buf.getvalue()
                report = {"pages": 1, "pages_redacted": 1,
                          "regions": len(regions),
                          "paths": ["raster"], "words_removed": 0,
                          "method": "rebuilt_from_surviving_content",
                          "irreversible": True,
                          "per_page": [{"page": 1, "path": "raster",
                                        "regions_applied": len(regions),
                                        "words_removed": 0,
                                        "fidelity": "faithful", "notes": []}]}
        except redaction.RedactionError as exc:
            # A deterministic refusal: surfaced as a 422 so the worker does
            # not retry it, which the previous version did three times.
            raise ApiError(422, f"pdf.{exc.code.split('.')[-1]}",
                           exc.message) from None

        extra.update({"after_bytes": len(output),
                      "redaction": report})
        return output, provenance, extra

    if version.mime_type != "application/pdf":
        # Reading an image as a PDF raised a bare PdfStreamError, which the
        # worker then retried three times and reported as "PdfStreamError" --
        # telling the operator nothing about what to do.
        raise ApiError(
            422, "pdf.not_a_pdf",
            f"This operation needs a PDF source; this document is "
            f"{version.mime_type or 'of unknown type'}. Convert it with the "
            f"image_to_pdf operation first.")

    info = inspect_pdf(data)
    if info["protected"]:
        raise ApiError(422, "pdf.protected",
                       "Use authorized password endpoint first")
    if info["signed"]:
        raise ApiError(422, "pdf.signed", "Signed PDF modification blocked")
    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter()
    if operation == "compress":
        for page in reader.pages:
            writer.add_page(page)
        for page in writer.pages:
            page.compress_content_streams()
        buf = io.BytesIO()
        writer.write(buf)
        output = buf.getvalue()
        extra.update({"after_bytes": len(output),
                      "mode": "lossless_content_stream"})
        return output, provenance, extra
    # searchable: invisible OCR text layer over original visual content
    from scaner.db.models import OcrResult
    from scaner.modules.ocr.router import _read_encrypted
    ocr = db.get(OcrResult, payload.get("ocr_result_id", ""))
    if ocr is None or ocr.workspace_id != job.workspace_id:
        raise ApiError(422, "pdf.ocr_required",
                       "Searchable PDF requires an existing OCR result")
    # Source-version/page mapping: OCR must belong to this document or to
    # a recorded source of it; mismatched OCR is rejected.
    meta = json.loads(document.metadata_json or "{}")
    lineage = {document.id}
    for entry in meta.get("sources", []):
        lineage.add(entry.get("document_id"))
    lineage.update(meta.get("source_document_ids", []))
    if ocr.document_id not in lineage:
        raise ApiError(422, "pdf.ocr_source_mismatch",
                       "OCR result does not belong to this source document")
    page_index = int(payload.get("page_index", 0))
    if page_index < 0 or page_index >= len(reader.pages):
        raise ApiError(422, "pdf.page_out_of_range", "Page out of range")
    if info["pages"][page_index]["content_kind"] == "native_text":
        extra.update({"after_bytes": len(data),
                      "skipped_duplicate_layer": True,
                      "skip_reason": "page_already_has_native_text",
                      "page_index": page_index})
        return data, provenance, extra
    if _has_invisible_text_layer(reader.pages[page_index]):
        # Already searchable. Stacking a second layer makes every word extract
        # and copy twice; the page is returned unchanged and the skip is
        # reported rather than passed off as work done.
        extra.update({"after_bytes": len(data),
                      "skipped_duplicate_layer": True,
                      "skip_reason": "page_already_has_an_ocr_text_layer",
                      "page_index": page_index})
        return data, provenance, extra
    raw = json.loads(_read_encrypted(ocr.raw_storage_key,
                                     ocr.raw_encryption_json))
    words = raw["words"]
    page = reader.pages[page_index]
    page_w, page_h = float(page.mediabox.width), float(page.mediabox.height)
    img_w = max((w["x"] + w["width"] for w in words), default=page_w)
    img_h = max((w["y"] + w["height"] for w in words), default=page_h)
    from reportlab.lib.utils import ImageReader  # noqa: F401
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas as pdf_canvas
    font_name = "Helvetica"
    font_file = None
    for candidate in _bengali_font_candidates():
        try:
            pdfmetrics.registerFont(TTFont("NotoBengali", str(candidate)))
            font_name = "NotoBengali"
            font_file = candidate.name
            break
        except Exception:
            pass

    needs_complex_script = any(ord(ch) > 127
                               for word in words for ch in word["text"])
    if needs_complex_script and font_name == "Helvetica":
        # Drawing Bangla in Helvetica writes U+25A0 for every glyph. The
        # document would then be marked searchable while its text layer says
        # nothing but boxes: search and copy would both return rubbish, and
        # nothing would say so. Refuse instead.
        raise ApiError(
            422, "pdf.font_unavailable",
            "This page's OCR text is not Latin-only and no complex-script "
            "font could be loaded, so the text layer would contain only "
            "placeholder boxes. Install a Bengali-capable font or set "
            "SCANER_BENGALI_FONT.")
    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=(page_w, page_h))
    text_obj = c.beginText()
    text_obj.setTextRenderMode(3)  # invisible
    for word in words:
        x = word["x"] / img_w * page_w
        y = page_h - (word["y"] + word["height"]) / img_h * page_h
        size = max(4.0, word["height"] / img_h * page_h)
        text_obj.setFont(font_name if any(ord(ch) > 127 for ch in word["text"]) else "Helvetica", size)
        text_obj.setTextOrigin(x, y)
        text_obj.textOut(word["text"])
    c.drawText(text_obj)
    c.showPage()
    c.save()
    overlay = PdfReader(io.BytesIO(buf.getvalue())).pages[0]
    page.merge_page(overlay)
    for i, extra_page in enumerate(reader.pages):
        writer.add_page(page if i == page_index else extra_page)
    out = io.BytesIO()
    writer.write(out)
    output = out.getvalue()
    extra.update({"after_bytes": len(output), "ocr_result_id": ocr.id,
                  "page_index": page_index,
                  "text_layer_words": len(words),
                  "text_layer_font": font_name,
                  "text_layer_font_file": font_file,
                  "complex_script": needs_complex_script,
                  "text_layer_mode": "invisible_overlay_render_mode_3"})
    return output, provenance, extra


class PasswordBody(BaseModel):
    document_id: str
    password: str
    title: str = "PDF output"


@router.post("/unlock")
def unlock_pdf(body: PasswordBody, request: Request,
               db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.write"))):
    """Authorized password used in-memory only; never persisted/logged."""
    check_csrf(request, session)
    document, version, data = _source_bytes(
        db, session.workspace_id, {"document_id": body.document_id})
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(body.password):
        raise ApiError(403, "pdf.wrong_password", "Incorrect password")
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    buf = io.BytesIO()
    writer.write(buf)
    created = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=buf.getvalue(), filename="unlocked.pdf", title=body.title,
        document_type="pdf_output", storage_area="persistent",
        retention_class="standard",
        metadata_json=json.dumps({"operation": "unlock_authorized",
                                  "source_document_id": document.id,
                                  "source_version_id": version.id}))
    audit(db, "pdf.unlocked_authorized", session.workspace_id,
          session.user_id, "document", created.id)
    db.commit()
    return {"document_id": created.id}


@router.post("/protect")
def protect_pdf(body: PasswordBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    document, version, data = _source_bytes(
        db, session.workspace_id, {"document_id": body.document_id})
    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(body.password)
    buf = io.BytesIO()
    writer.write(buf)
    created = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=buf.getvalue(), filename="protected.pdf", title=body.title,
        document_type="pdf_output", storage_area="persistent",
        retention_class="standard",
        metadata_json=json.dumps({"operation": "password_protected",
                                  "source_document_id": document.id,
                                  "source_version_id": version.id}))
    audit(db, "pdf.password_protected", session.workspace_id,
          session.user_id, "document", created.id)
    db.commit()
    return {"document_id": created.id}


@router.get("/text/{document_id}")
def extract_text(document_id: str, db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    document, version, data = _source_bytes(
        db, session.workspace_id, {"document_id": document_id})
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ApiError(422, "pdf.protected", "Password required")
    return {"document_id": document.id,
            "pages": [page.extract_text() or "" for page in reader.pages]}


@router.get("/jobs/{job_id}/pending-preview")
def pending_preview(job_id: str, db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.read"))):
    from fastapi.responses import Response

    from scaner.modules.ocr.router import _read_encrypted
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id:
        raise ApiError(404, "job.not_found", "Job not found")
    result = json.loads(job.result_json or "{}")
    if not result.get("pending"):
        raise ApiError(409, "pdf.no_pending", "No pending output")
    data = _read_encrypted(result["pending_storage_key"],
                           result["pending_encryption_json"])
    media = "application/pdf" if data[:4] == b"%PDF" else "image/png"
    return Response(content=data, media_type=media)


@router.post("/jobs/{job_id}/confirm")
def confirm_pending(job_id: str, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    from scaner.modules.ocr.router import _read_encrypted
    job = db.get(Job, job_id)
    if job is None or job.workspace_id != session.workspace_id:
        raise ApiError(404, "job.not_found", "Job not found")
    result = json.loads(job.result_json or "{}")
    if not result.get("pending"):
        raise ApiError(409, "pdf.no_pending", "No pending output to confirm")
    data = _read_encrypted(result["pending_storage_key"],
                           result["pending_encryption_json"])
    document = doc_service.create_document(
        db, workspace_id=job.workspace_id, user_id=session.user_id, data=data,
        filename="pdf-output.pdf" if data[:4] == b"%PDF"
        else f"converted.{result.get('format', 'png')}",
        title=result.get("title", "PDF output"), document_type="pdf_output",
        storage_area=("temporary" if result.get("storage_area") == "temporary"
                      else "persistent"),
        retention_class="standard",
        metadata_json=json.dumps({"operation": result["operation"],
                                  "sources": result.get("sources", [])}))
    result.update({"pending": False, "document_id": document.id})
    job.result_json = json.dumps(result)
    audit(db, "pdf.pending_confirmed", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return {"document_id": document.id}
