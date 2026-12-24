import json

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import CaseGroup
from scaner.db.session import get_db
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

router = APIRouter(prefix="/api/v1/cases", tags=["cases"])


class CaseBody(BaseModel):
    title: str
    profile_id: str = ""
    document_ids: list[str] = []
    checklist: list[dict] = []


def _serialize(case: CaseGroup) -> dict:
    return {"id": case.id, "title": case.title,
            "profile_id": case.profile_id,
            "document_ids": json.loads(case.document_ids_json),
            "checklist": json.loads(case.checklist_json),
            "status": case.status}


@router.post("", status_code=201)
def create_case(body: CaseBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    case = CaseGroup(workspace_id=session.workspace_id, title=body.title,
                     profile_id=body.profile_id,
                     document_ids_json=json.dumps(body.document_ids),
                     checklist_json=json.dumps(body.checklist),
                     created_by=session.user_id)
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
    case = db.get(CaseGroup, case_id)
    if case is None or case.workspace_id != session.workspace_id:
        raise ApiError(404, "case.not_found", "Case not found")
    case.title = body.title
    case.profile_id = body.profile_id
    case.document_ids_json = json.dumps(body.document_ids)
    case.checklist_json = json.dumps(body.checklist)
    db.commit()
    return _serialize(case)
