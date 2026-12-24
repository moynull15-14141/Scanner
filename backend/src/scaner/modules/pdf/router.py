import io
import json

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
            pages.append({"width_pt": float(box.width),
                          "height_pt": float(box.height),
                          "rotation": int(page.get("/Rotate", 0))})
    return {"page_count": len(reader.pages), "protected": protected,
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
    if operation == "image_to_pdf":
        images = []
        for source in sources:
            document, version, data = _source_bytes(db, job.workspace_id, source)
            images.append(data)
            provenance.append({"document_id": document.id,
                               "version_id": version.id})
        output = processing.images_to_a4_pdf(
            images, payload.get("margin_pt", 36))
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
    document = doc_service.create_document(
        db, workspace_id=job.workspace_id, user_id=job.created_by, data=output,
        filename="pdf-output.pdf", title=payload.get("title", "PDF output"),
        document_type="pdf_output",
        storage_area=("temporary" if payload.get("storage_area") == "temporary" else "persistent"),
        retention_class="standard",
        metadata_json=json.dumps({"operation": operation,
                                  "sources": provenance}))
    job.result_json = json.dumps({"document_id": document.id,
                                  "operation": operation,
                                  "page_count": inspect_pdf(output)["page_count"]})
    job.progress = 100
    db.commit()


@router.post("/jobs", status_code=202)
def create_pdf_job(body: PdfJobBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    if body.operation not in ("merge", "split", "extract", "reorder",
                              "rotate", "remove", "image_to_pdf"):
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
