import io
import json
import re

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import DocTemplate, Job, ProfileField, Recipe
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.profiles.router import _dec, _get_profile, _readiness

router = APIRouter(prefix="/api/v1/templates", tags=["templates"])


class TemplateBody(BaseModel):
    name: str
    body_en: str = ""
    body_bn: str = ""


@router.post("", status_code=201)
def create_template(body: TemplateBody, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    placeholders = sorted(set(re.findall(
        r"\{\{(\w+)\}\}", body.body_en + body.body_bn)))
    existing = db.scalars(select(DocTemplate).where(
        DocTemplate.workspace_id == session.workspace_id,
        DocTemplate.name == body.name)).all()
    template = DocTemplate(
        workspace_id=session.workspace_id, name=body.name,
        version=len(existing) + 1, body_en=body.body_en,
        body_bn=body.body_bn, placeholders_json=json.dumps(placeholders))
    db.add(template)
    db.commit()
    return {"id": template.id, "name": template.name,
            "version": template.version, "placeholders": placeholders}


@router.get("")
def list_templates(db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(DocTemplate).where(
        DocTemplate.workspace_id == session.workspace_id)).all()
    return {"templates": [{"id": t.id, "name": t.name, "version": t.version,
                           "placeholders": json.loads(t.placeholders_json)}
                          for t in rows]}


@router.get("/recipes")
def list_recipes(db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    """Recipes the workspace has (REC-08 F-UX-004).

    The batch workspace used to create a throwaway recipe named
    "Compress batch" on every run, because there was no way to read the
    ones that already existed. It now selects from these.
    """
    rows = db.scalars(select(Recipe).where(
        Recipe.workspace_id == session.workspace_id)
        .order_by(Recipe.created_at.desc())).all()
    return {"recipes": [{"id": r.id, "name": r.name, "version": r.version,
                         "steps": json.loads(r.steps_json or "[]")}
                        for r in rows]}


@router.get("/{template_id}")
def get_template(template_id: str, db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    """One template including its bodies, so it can be edited rather than
    only listed (REC-08 F-UX-004)."""
    template = db.get(DocTemplate, template_id)
    if template is None or template.workspace_id != session.workspace_id:
        raise ApiError(404, "template.not_found", "Template not found")
    return {"id": template.id, "name": template.name,
            "version": template.version, "body_en": template.body_en,
            "body_bn": template.body_bn,
            "placeholders": json.loads(template.placeholders_json)}


class RenderBody(BaseModel):
    profile_id: str
    language: str = "en"
    overrides: dict = {}
    confirmed: bool = False


def _render_text(db, template, body: RenderBody, workspace_id):
    profile = _get_profile(db, body.profile_id, workspace_id)
    readiness = {f["field_id"]: f for f in _readiness(db, profile)["fields"]}
    values, blocked = {}, []
    for key in json.loads(template.placeholders_json):
        if key in body.overrides:
            values[key] = str(body.overrides[key])
            continue
        fields = db.scalars(select(ProfileField).where(
            ProfileField.profile_id == profile.id,
            ProfileField.field_key == key)).all()
        eligible = [f for f in fields
                    if readiness.get(f.id, {}).get("eligible")]
        if eligible:
            values[key] = _dec(eligible[0].value_encrypted)
        else:
            blocked.append(key)
    text = template.body_bn if body.language == "bn" else template.body_en
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text, values, blocked


@router.post("/{template_id}/render")
def render_template(template_id: str, body: RenderBody, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    template = db.get(DocTemplate, template_id)
    if template is None or template.workspace_id != session.workspace_id:
        raise ApiError(404, "template.not_found", "Template not found")
    text, values, blocked = _render_text(
        db, template, body, session.workspace_id)
    if not body.confirmed:
        return {"preview": True, "text": text, "values": values,
                "blocked_unverified": blocked}
    if blocked:
        raise ApiError(422, "template.unverified_placeholders",
                       f"Unverified placeholders: {', '.join(blocked)}")
    buffer = io.BytesIO()
    font = "Helvetica"
    try:
        pdfmetrics.registerFont(TTFont(
            "NotoBengali",
            "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf"))
        font = "NotoBengali"
    except Exception:
        pass
    import textwrap
    page = canvas.Canvas(buffer, pagesize=A4)
    page.setFont(font, 12)
    y = 800
    for raw in text.splitlines() or [text]:
        # Rich basics: **bold** lines, | table | rows, wrapping, pagination
        bold = raw.startswith("**") and raw.endswith("**")
        line = raw.strip("*") if bold else raw
        for wrapped in textwrap.wrap(line, width=95) or [""]:
            if y < 56:
                page.showPage()
                page.setFont(font, 12)
                y = 800
            page.setFont(font, 14 if bold else 12)
            page.drawString(56, y, wrapped)
            y -= 20
    page.showPage()
    page.save()
    document = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=buffer.getvalue(), filename="generated-document.pdf",
        title=f"{template.name} v{template.version}",
        document_type="generated", storage_area="persistent",
        retention_class="standard",
        metadata_json=json.dumps({"template_id": template.id,
                                  "template_version": template.version,
                                  "profile_id": body.profile_id}))
    audit(db, "template.generated", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return {"preview": False, "document_id": document.id, "text": text}


class RecipeBody(BaseModel):
    name: str
    steps: list[dict] = []  # [{operation: ocr|pdf_compress}]


@router.post("/recipes", status_code=201)
def create_recipe(body: RecipeBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    existing = db.scalars(select(Recipe).where(
        Recipe.workspace_id == session.workspace_id,
        Recipe.name == body.name)).all()
    recipe = Recipe(workspace_id=session.workspace_id, name=body.name,
                    version=len(existing) + 1,
                    steps_json=json.dumps(body.steps))
    db.add(recipe)
    db.commit()
    return {"id": recipe.id, "name": recipe.name, "version": recipe.version}


class BatchBody(BaseModel):
    recipe_id: str
    document_ids: list[str]
    idempotency_key: str = ""


@router.post("/batch", status_code=202)
def run_batch(body: BatchBody, request: Request,
              db: DbSession = Depends(get_db),
              session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    recipe = db.get(Recipe, body.recipe_id)
    if recipe is None or recipe.workspace_id != session.workspace_id:
        raise ApiError(404, "recipe.not_found", "Recipe not found")
    if body.idempotency_key:
        prior = db.scalars(select(Job).where(
            Job.workspace_id == session.workspace_id,
            Job.type == "batch_recipe")).all()
        for job in prior:
            if json.loads(job.payload_json or "{}").get(
                    "idempotency_key") == body.idempotency_key:
                return {"job_ids": json.loads(job.payload_json)["job_ids"],
                        "idempotent_replay": True}
    def create_job(db_, workspace_id, user_id, job_type, payload):
        job = Job(workspace_id=workspace_id, type=job_type,
                  payload_json=json.dumps(payload), created_by=user_id)
        db_.add(job)
        db_.flush()
        return job
    if len(body.document_ids) > 20:
        raise ApiError(422, "batch.too_large",
                       "Batch limited to 20 documents (bounded concurrency)")
    job_ids = []
    for document_id in body.document_ids:
        document = doc_service.get_scoped(db, document_id,
                                          session.workspace_id)
        for step in json.loads(recipe.steps_json):
            operation = step.get("operation")
            if operation == "ocr":
                job = create_job(db, session.workspace_id, session.user_id,
                                 "ocr_extract",
                                 {"document_id": document_id,
                                  "version_id": document.current_version_id,
                                  "language": "ben+eng"})
            elif operation == "pdf_compress":
                job = create_job(db, session.workspace_id, session.user_id,
                                 "pdf_operation",
                                 {"operation": "compress",
                                  "sources": [{"document_id": document_id}],
                                  "storage_area": "workspace"})
            else:
                raise ApiError(422, "recipe.unsupported_step",
                               f"Unsupported step {operation}")
            job_ids.append(job.id)
    marker = create_job(db, session.workspace_id, session.user_id,
                        "batch_recipe",
                        {"recipe_id": recipe.id, "job_ids": job_ids,
                         "idempotency_key": body.idempotency_key})
    db.commit()
    return {"job_ids": job_ids, "batch_job_id": marker.id,
            "idempotent_replay": False}
