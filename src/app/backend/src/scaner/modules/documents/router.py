import hashlib

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import DocumentVersion
from scaner.db.session import get_db
from scaner.modules.documents import service
from scaner.modules.documents.provenance import (
    normalise_intake_metadata)
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


async def read_body_capped(request: Request) -> bytes:
    """Stream the request body into memory only.

    Multipart/UploadFile handling can spool plaintext to a temporary file
    on disk; raw-body upload with an in-memory cap avoids that entirely.
    """
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > service.MAX_BYTES:
            from scaner.core.errors import ApiError
            raise ApiError(413, "document.too_large", "File exceeds 25 MB limit")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("", status_code=201)
async def upload(request: Request, filename: str = "upload", title: str = "",
                 document_type: str = "generic", storage_area: str = "persistent",
                 retention_class: str = "standard", metadata_json: str = "{}",
                 db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    data = await read_body_capped(request)
    # REC-08 section 9: an import records where it came from, and the
    # server -- not the caller -- states when it arrived, who sent it and
    # that nothing has reviewed it.
    stamped = normalise_intake_metadata(metadata_json,
                                        user_id=session.user_id)
    document = service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=data, filename=filename, title=title or None,
        document_type=document_type, storage_area=storage_area,
        retention_class=retention_class, metadata_json=stamped)
    return service.serialize(db, document)


@router.get("")
def list_docs(search: str = "", document_type: str = "", storage_area: str = "",
              db: DbSession = Depends(get_db),
              session=Depends(require_permission("documents.read"))):
    docs = service.list_documents(db, session.workspace_id, search,
                                  document_type, storage_area)
    return {"documents": [service.serialize(db, d) for d in docs]}


@router.get("/{document_id}")
def get_doc(document_id: str, db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.read"))):
    document = service.get_scoped(db, document_id, session.workspace_id)
    audit(db, "document.read", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return service.serialize(db, document)


@router.get("/{document_id}/versions")
def list_versions(document_id: str, db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.read"))):
    document = service.get_scoped(db, document_id, session.workspace_id)
    versions = db.scalars(select(DocumentVersion)
                          .where(DocumentVersion.document_id == document.id)
                          .order_by(DocumentVersion.version_no)).all()
    return {"versions": [{"id": v.id, "version_no": v.version_no,
                          "operation": v.operation, "mime_type": v.mime_type,
                          "size_bytes": v.size_bytes, "sha256": v.sha256_plaintext,
                          "derived_from_version_id": v.derived_from_version_id}
                         for v in versions]}


@router.post("/{document_id}/versions", status_code=201)
async def add_derivative(document_id: str, request: Request,
                         filename: str = "derivative",
                         operation: str = "derivative",
                         db: DbSession = Depends(get_db),
                         session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    document = service.get_scoped(db, document_id, session.workspace_id)
    data = await read_body_capped(request)
    version = service.add_derivative_version(
        db, document, user_id=session.user_id, data=data,
        filename=filename, operation=operation)
    return {"id": version.id, "version_no": version.version_no,
            "operation": version.operation, "sha256": version.sha256_plaintext}


def _resolve_version(db, document, version_id: str):
    """Return the requested version, or raise. Never substitutes.

    F-API-002: ``download`` used to ignore ``version_id`` entirely and serve
    ``current_version`` instead, so a caller that asked for the original was
    handed a derivative with no error at all -- which is how the REC-03
    verification script first produced a false immutability failure. Both
    endpoints now resolve through here, and an unknown or foreign version id
    is a 404, never a silent fallback to the latest.
    """
    if not version_id:
        return service.current_version(db, document)
    version = db.get(DocumentVersion, version_id)
    if version is None or version.document_id != document.id:
        raise ApiError(404, "document.version_not_found",
                       "Selected version not found for this document")
    return version


@router.get("/{document_id}/preview")
def preview(document_id: str, version_id: str = "",
            db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.read"))):
    document = service.get_scoped(db, document_id, session.workspace_id)
    version = _resolve_version(db, document, version_id)
    data = service.read_version_bytes(document, version)
    audit(db, "document.previewed", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return Response(content=data, media_type=version.mime_type,
                    headers={"content-disposition": "inline",
                             "x-content-type-options": "nosniff",
                             "cache-control": "no-store"})


@router.get("/{document_id}/download")
def download(document_id: str, version_id: str = "",
             db: DbSession = Depends(get_db),
             session=Depends(require_permission("documents.download"))):
    """Download a version. Resolves F-API-002.

    ``version_id`` is honoured; omitted, the current version is served. The
    response states which version it actually is, so a caller never has to
    infer it.
    """
    document = service.get_scoped(db, document_id, session.workspace_id)
    version = _resolve_version(db, document, version_id)
    data = service.read_version_bytes(document, version)
    audit(db, "document.downloaded", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return Response(
        content=data, media_type=version.mime_type,
        headers={"content-disposition":
                 f'attachment; filename="{version.original_filename}"',
                 # Name the version served, so "did I get the one I asked
                 # for?" is answerable from the response itself.
                 "x-scaner-version-id": version.id,
                 "x-scaner-version-no": str(version.version_no),
                 "x-scaner-sha256": version.sha256_plaintext or "",
                 "x-content-type-options": "nosniff",
                 "cache-control": "no-store"})


@router.get("/{document_id}/integrity")
def integrity(document_id: str, db: DbSession = Depends(get_db),
              session=Depends(require_permission("documents.read"))):
    document = service.get_scoped(db, document_id, session.workspace_id)
    versions = db.scalars(select(DocumentVersion)
                          .where(DocumentVersion.document_id == document.id)).all()
    results = []
    for v in versions:
        actual = hashlib.sha256(service.read_version_bytes(document, v)).hexdigest()
        results.append({"version_no": v.version_no, "operation": v.operation,
                        "expected_sha256": v.sha256_plaintext,
                        "actual_sha256": actual, "match": actual == v.sha256_plaintext})
    return {"document_id": document.id, "versions": results,
            "all_match": all(r["match"] for r in results)}


@router.delete("/{document_id}")
def delete_doc(document_id: str, request: Request, db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.delete"))):
    check_csrf(request, session)
    document = service.get_scoped(db, document_id, session.workspace_id)
    service.delete_document(db, document, session.user_id)
    return {"deleted": True, "document_id": document_id}
