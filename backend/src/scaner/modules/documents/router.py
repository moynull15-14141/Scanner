import hashlib

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import DocumentVersion
from scaner.db.session import get_db
from scaner.modules.documents import service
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
    document = service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=data, filename=filename, title=title or None,
        document_type=document_type, storage_area=storage_area,
        retention_class=retention_class, metadata_json=metadata_json)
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


@router.get("/{document_id}/preview")
def preview(document_id: str, version_id: str = "",
            db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.read"))):
    document = service.get_scoped(db, document_id, session.workspace_id)
    if version_id:
        version = db.get(DocumentVersion, version_id)
        if version is None or version.document_id != document.id:
            raise ApiError(404, "document.version_not_found",
                           "Selected version not found for this document")
    else:
        version = service.current_version(db, document)
    data = service.read_version_bytes(document, version)
    audit(db, "document.previewed", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return Response(content=data, media_type=version.mime_type,
                    headers={"content-disposition": "inline",
                             "x-content-type-options": "nosniff",
                             "cache-control": "no-store"})


@router.get("/{document_id}/download")
def download(document_id: str, db: DbSession = Depends(get_db),
             session=Depends(require_permission("documents.download"))):
    document = service.get_scoped(db, document_id, session.workspace_id)
    version = service.current_version(db, document)
    data = service.read_version_bytes(document, version)
    audit(db, "document.downloaded", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return Response(
        content=data, media_type=version.mime_type,
        headers={"content-disposition":
                 f'attachment; filename="{version.original_filename}"',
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
