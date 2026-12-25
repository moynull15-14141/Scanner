import hashlib
import io
import json
import zipfile

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from pypdf import PdfReader, PdfWriter
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import CaseGroup, ChecklistTemplate, DocumentVersion
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

router = APIRouter(prefix="/api/v1/cases", tags=["cases"])


class CaseBody(BaseModel):
    title: str
    profile_id: str = ""
    document_ids: list[str] = []
    checklist: list[dict] = []
    assignee: str = ""
    priority: str = "normal"
    due_date: str = ""
    status: str = "open"
    subjects: list[dict] = []  # {profile_id, role}
    notes: list[dict] = []


def _progress(checklist: list[dict]) -> int:
    if not checklist:
        return 0
    done = sum(1 for i in checklist if i.get("state") == "reviewed"
               or i.get("done"))
    return round(done * 100 / len(checklist))


def _serialize(case: CaseGroup) -> dict:
    checklist = json.loads(case.checklist_json)
    return {"id": case.id, "title": case.title,
            "profile_id": case.profile_id,
            "document_ids": json.loads(case.document_ids_json),
            "checklist": checklist, "status": case.status,
            "assignee": case.assignee or "", "priority": case.priority or "normal",
            "due_date": case.due_date or "",
            "subjects": json.loads(case.subjects_json or "[]"),
            "notes": json.loads(case.notes_json or "[]"),
            "activity": json.loads(case.activity_json or "[]"),
            "progress_percent": _progress(checklist),
            "missing": [i for i in checklist
                        if i.get("state") in ("missing", "outstanding")
                        or not i.get("done")]}


def _get_case(db, case_id, workspace_id) -> CaseGroup:
    case = db.get(CaseGroup, case_id)
    if case is None or case.workspace_id != workspace_id:
        raise ApiError(404, "case.not_found", "Case not found")
    return case


def _apply(case: CaseGroup, body: CaseBody, event: str) -> None:
    case.title = body.title
    case.profile_id = body.profile_id
    case.document_ids_json = json.dumps(body.document_ids)
    case.checklist_json = json.dumps(body.checklist)
    case.assignee, case.priority = body.assignee, body.priority
    case.due_date, case.status = body.due_date, body.status
    case.subjects_json = json.dumps(body.subjects)
    case.notes_json = json.dumps(body.notes)
    activity = json.loads(case.activity_json or "[]")
    activity.append({"event": event})
    case.activity_json = json.dumps(activity)


@router.post("", status_code=201)
def create_case(body: CaseBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    case = CaseGroup(workspace_id=session.workspace_id, title=body.title,
                     created_by=session.user_id)
    _apply(case, body, "created")
    db.add(case)
    db.flush()
    audit(db, "case.created", session.workspace_id, session.user_id,
          "case", case.id)
    db.commit()
    return _serialize(case)


@router.get("")
def list_cases(db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(CaseGroup).where(
        CaseGroup.workspace_id == session.workspace_id)).all()
    return {"cases": [_serialize(c) for c in rows]}


@router.patch("/{case_id}")
def update_case(case_id: str, body: CaseBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    case = _get_case(db, case_id, session.workspace_id)
    for item in body.checklist:
        if item.get("state") == "reviewed" and not (
                item.get("evidence_document_id")
                or item.get("evidence_field")):
            raise ApiError(422, "case.evidence_required",
                           "Reviewed items require actual evidence")
    _apply(case, body, "updated")
    audit(db, "case.updated", session.workspace_id, session.user_id,
          "case", case.id)
    db.commit()
    return _serialize(case)


class TemplateBody(BaseModel):
    name: str
    purpose: str = ""
    items: list[dict] = []


@router.post("/templates", status_code=201)
def create_template(body: TemplateBody, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    existing = db.scalars(select(ChecklistTemplate).where(
        ChecklistTemplate.workspace_id == session.workspace_id,
        ChecklistTemplate.name == body.name)).all()
    template = ChecklistTemplate(
        workspace_id=session.workspace_id, name=body.name,
        purpose=body.purpose, version=len(existing) + 1,
        items_json=json.dumps(body.items))
    db.add(template)
    db.commit()
    return {"id": template.id, "name": template.name,
            "version": template.version, "items": body.items}


@router.get("/templates")
def list_templates(db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(ChecklistTemplate).where(
        ChecklistTemplate.workspace_id == session.workspace_id)).all()
    return {"templates": [{"id": t.id, "name": t.name, "purpose": t.purpose,
                           "version": t.version,
                           "items": json.loads(t.items_json)}
                          for t in rows]}


class PackageBody(BaseModel):
    items: list[dict]  # ordered {document_id, version_id, profile_id}
    format: str = "zip"  # zip | pdf
    confirmed: bool = False


@router.post("/{case_id}/package")
def build_package(case_id: str, body: PackageBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.download"))):
    check_csrf(request, session)
    case = _get_case(db, case_id, session.workspace_id)
    subjects = {s.get("profile_id") for s in json.loads(case.subjects_json or "[]")}
    if case.profile_id:
        subjects.add(case.profile_id)
    manifest, files = [], []
    for order, item in enumerate(body.items, start=1):
        if subjects and item.get("profile_id") not in subjects:
            raise ApiError(422, "case.wrong_subject",
                           "Document subject is not part of this case")
        document = doc_service.get_scoped(db, item["document_id"],
                                          session.workspace_id)
        version_id = item.get("version_id") or document.current_version_id
        version = db.get(DocumentVersion, version_id)
        if version is None or version.document_id != document.id:
            raise ApiError(404, "document.version_not_found",
                           "Version not found")
        data = doc_service.read_version_bytes(document, version)
        manifest.append({"order": order, "document_id": document.id,
                         "version_id": version.id,
                         "profile_id": item.get("profile_id", ""),
                         "sha256": hashlib.sha256(data).hexdigest(),
                         "filename": version.original_filename})
        files.append((document, version, data))
    if not body.confirmed:
        return {"preview": True, "manifest": manifest}
    if body.format == "pdf":
        writer = PdfWriter()
        for document, version, data in files:
            if version.mime_type != "application/pdf":
                raise ApiError(422, "case.pdf_only",
                               "PDF package requires PDF documents")
            for page in PdfReader(io.BytesIO(data)).pages:
                writer.add_page(page)
        buffer = io.BytesIO()
        writer.write(buffer)
        payload, filename = buffer.getvalue(), "case-package.pdf"
    else:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("manifest.json",
                             json.dumps(manifest, indent=2))
            for entry, (document, version, data) in zip(manifest, files):
                archive.writestr(
                    f"{entry['order']:02d}-{version.original_filename}", data)
        payload, filename = buffer.getvalue(), "case-package.zip"
    document = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=payload, filename=filename, title=f"Case package: {case.title}",
        document_type="case_package", storage_area="persistent",
        retention_class="standard",
        metadata_json=json.dumps({"case_id": case.id,
                                  "manifest": manifest}))
    audit(db, "case.package_exported", session.workspace_id,
          session.user_id, "case", case.id)
    db.commit()
    return {"preview": False, "document_id": document.id,
            "manifest": manifest}


@router.get("/{case_id}/checklist-evidence")
def checklist_evidence(case_id: str, db: DbSession = Depends(get_db),
                       session=Depends(require_permission("documents.read"))):
    """Derive checklist states from actual evidence, never auto-complete."""
    from datetime import date

    from scaner.db.models import ProfileField
    from scaner.modules.profiles.router import _dec
    case = _get_case(db, case_id, session.workspace_id)
    derived = []
    for item in json.loads(case.checklist_json):
        state = item.get("state", "missing")
        doc_id = item.get("evidence_document_id")
        field_key = item.get("evidence_field")
        if doc_id:
            try:
                doc_service.get_scoped(db, doc_id, session.workspace_id)
                state = "reviewed" if item.get("reviewed") else "outstanding"
            except Exception:
                state = "missing"
        if field_key and case.profile_id:
            fields = db.scalars(select(ProfileField).where(
                ProfileField.profile_id == case.profile_id,
                ProfileField.field_key == field_key)).all()
            values = {_dec(f.value_encrypted) for f in fields
                      if f.human_verified}
            if len(values) > 1:
                state = "conflicting"
            elif not values:
                state = "missing"
            elif field_key == "expiry_date":
                value = next(iter(values))
                if value < date.today().isoformat():
                    state = "expired"
                else:
                    state = "reviewed"
            else:
                state = "reviewed"
        derived.append({**item, "derived_state": state})
    return {"checklist": derived}
