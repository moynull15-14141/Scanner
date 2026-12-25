import hashlib
from datetime import UTC as _UTC
from datetime import datetime as _datetime
import secrets as _secrets
import time as _time
import io
import json
import re

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from pypdf import PdfReader, PdfWriter
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import FormTemplate, ProfileField
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.forms import field_policy
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.pdf.router import inspect_pdf
from scaner.modules.profiles.router import _dec, _get_profile, _readiness

router = APIRouter(prefix="/api/v1/forms", tags=["forms"])
# The field policy is shared with the integration boundary so the PDF,
# browser and desktop surfaces cannot drift apart (REC-03 section 7).
# The previous expression here -- password|otp|captcha|signature|pin -- did not
# match consent, declaration, agreement or acceptance, so legally binding
# fields were proposed and filled (F-SEC-007).
BLOCKED = field_policy.BLOCKED


class TemplateBody(BaseModel):
    name: str
    mappings: list[dict]  # {target, source_key, scope, transform, option_map}


class PreviewBody(BaseModel):
    profile_id: str
    template_id: str
    document_id: str


def transform(value: str, kind: str, option_map: dict) -> str:
    if kind == "uppercase":
        return value.upper()
    if kind == "date_dmy" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        y, m, d = value.split("-")
        return f"{d}/{m}/{y}"
    if kind == "date_mdy" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        y, m, d = value.split("-")
        return f"{m}/{d}/{y}"
    if kind == "option":
        return option_map.get(value, value)
    if kind == "checkbox":
        return "/Yes" if value.lower() in ("yes", "true", "1") else "/Off"
    return value


@router.post("/templates", status_code=201)
def create_template(body: TemplateBody, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    # Refuse a forbidden mapping at authoring time, not only at fill time, so
    # a template cannot carry an instruction that would always be blocked.
    refused = [r for r in (field_policy.block_record(
        mapping.get("target", ""), label=str(mapping.get("label", "")),
        field_type=str(mapping.get("field_type", "")))
        for mapping in body.mappings) if r is not None]
    if refused:
        raise ApiError(
            422, "forms.blocked_field",
            "These targets cannot be mapped: "
            + "; ".join(f"{r['target']} ({r['category']}) - {r['explanation']}"
                        for r in refused))
    existing = db.scalars(select(FormTemplate).where(
        FormTemplate.workspace_id == session.workspace_id,
        FormTemplate.name == body.name)).all()
    template = FormTemplate(
        workspace_id=session.workspace_id, name=body.name,
        version=(max((t.version for t in existing), default=0) + 1),
        mappings_json=json.dumps(body.mappings),
        created_by=session.user_id)
    db.add(template)
    db.commit()
    # Return the mappings as stored, so a caller can confirm what was saved
    # without a second request, and the create and fetch views agree.
    return _template_view(template)


@router.get("/templates")
def list_templates(db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(FormTemplate).where(
        FormTemplate.workspace_id == session.workspace_id)).all()
    return {"templates": [_template_view(t) for t in rows]}


def _template_view(template: FormTemplate) -> dict:
    return {"id": template.id, "name": template.name,
            "version": template.version,
            "mappings": json.loads(template.mappings_json)}


@router.get("/templates/{template_id}")
def get_template(template_id: str, db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    """Fetch one mapping template by id. Resolves F-API-003.

    Only the list endpoint existed, so every caller filtered client-side --
    and the REC-03 scripts had to carry a helper that selected by exact id and
    errored on anything else, precisely to avoid taking the first row of a
    list. Scoped to the caller's workspace: an id from another workspace is a
    404, not a 403, so the endpoint does not confirm that it exists.
    """
    template = db.get(FormTemplate, template_id)
    if template is None or template.workspace_id != session.workspace_id:
        raise ApiError(404, "forms.template_not_found", "Template not found")
    return _template_view(template)


@router.get("/discover/{document_id}")
def discover(document_id: str, db: DbSession = Depends(get_db),
             session=Depends(require_permission("documents.read"))):
    document = doc_service.get_scoped(db, document_id, session.workspace_id)
    version = doc_service.current_version(db, document)
    data = doc_service.read_version_bytes(document, version)
    info = inspect_pdf(data)
    reader = PdfReader(io.BytesIO(data))
    xfa = False
    try:
        xfa = "/XFA" in reader.trailer["/Root"].get("/AcroForm", {})
    except Exception:
        pass
    fields = []
    for name, field in (reader.get_fields() or {}).items():
        fields.append({"name": name, "type": str(field.get("/FT", "")),
                       "options": field.get("/Opt", []),
                       "blocked": field_policy.is_blocked(
                           name, field_type=str(field.get("/FT", ""))),
                       "blocked_reason": field_policy.block_record(
                           name, field_type=str(field.get("/FT", ""))),
                       "suggested_source": name})
    return {"document_id": document.id, "version_id": version.id,
            "protected": info["protected"], "signed": info["signed"],
            "xfa_unsupported": xfa, "fields": fields}


def _propose(db, session, body: PreviewBody):
    profile = _get_profile(db, body.profile_id, session.workspace_id)
    template = db.get(FormTemplate, body.template_id)
    if template is None or template.workspace_id != session.workspace_id:
        raise ApiError(404, "forms.template_not_found", "Template not found")
    document = doc_service.get_scoped(db, body.document_id,
                                      session.workspace_id)
    version = doc_service.current_version(db, document)
    data = doc_service.read_version_bytes(document, version)
    info = inspect_pdf(data)
    if info["protected"] or info["signed"]:
        raise ApiError(422, "forms.target_blocked",
                       "Protected/signed target documents are not modified")
    readiness = {f["field_id"]: f for f in _readiness(db, profile)["fields"]}
    fields = db.scalars(select(ProfileField).where(
        ProfileField.profile_id == profile.id)).all()
    proposed, blocked, missing = {}, [], []
    for mapping in json.loads(template.mappings_json):
        target = mapping["target"]
        policy_block = field_policy.block_record(
            target, label=str(mapping.get("label", "")),
            field_type=str(mapping.get("field_type", "")))
        if policy_block is not None:
            blocked.append(policy_block)
            continue
        candidates = [f for f in fields
                      if f.field_key == mapping["source_key"]]
        eligible = [f for f in candidates
                    if readiness.get(f.id, {}).get("eligible")]
        if not candidates:
            missing.append(target)
        elif not eligible:
            blocked.append({"target": target,
                            "reason": readiness[candidates[0].id]["reasons"]})
        elif len({ _dec(f.value_encrypted) for f in eligible}) > 1:
            blocked.append({"target": target, "reason": "conflicting_values"})
        else:
            proposed[target] = transform(
                _dec(eligible[0].value_encrypted),
                mapping.get("transform", "text"),
                mapping.get("option_map", {}))
    binding = hashlib.sha256(json.dumps({
        "profile": profile.id, "template": template.id,
        "template_version": template.version, "document": document.id,
        "version": version.id, "user": session.user_id,
        "proposed": proposed}, sort_keys=True).encode()).hexdigest()
    return profile, template, document, version, data, proposed, blocked, \
        missing, binding


@router.post("/preview")
def preview(body: PreviewBody, request: Request,
            db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.read"))):
    check_csrf(request, session)
    *_, proposed, blocked, missing, binding = _propose(db, session, body)
    return {"proposed": proposed, "blocked": blocked, "missing": missing,
            "binding": binding}


class ConfirmBody(PreviewBody):
    binding: str


@router.post("/confirm")
def confirm(body: ConfirmBody, request: Request,
            db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    profile, template, document, version, data, proposed, blocked, \
        missing, binding = _propose(db, session, body)
    if binding != body.binding:
        raise ApiError(409, "forms.stale_preview",
                       "Preview is stale; eligibility or values changed")
    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter()
    writer.append(reader)
    writer.update_page_form_field_values(
        writer.pages[0], proposed, auto_regenerate=True)
    buf = io.BytesIO()
    writer.write(buf)
    output = buf.getvalue()
    readback = PdfReader(io.BytesIO(output)).get_fields() or {}
    verified = {name: str(readback.get(name, {}).get("/V", "")) == value
                for name, value in proposed.items()}
    if not all(verified.values()):
        raise ApiError(422, "forms.readback_failed",
                       "Filled field read-back verification failed")
    created = doc_service.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=output, filename="filled-form.pdf",
        title=f"{document.title} (filled)", document_type="filled_form",
        storage_area="persistent", retention_class="standard",
        metadata_json=json.dumps({
            "template_id": template.id, "template_version": template.version,
            "profile_id": profile.id, "source_document_id": document.id,
            "source_version_id": version.id,
            "filled_fields": sorted(proposed)}))
    audit(db, "forms.filled", session.workspace_id, session.user_id,
          "document", created.id)
    db.commit()
    return {"document_id": created.id, "verified": verified,
            "blocked": blocked, "missing": missing}


# --- Browser extension autofill (PH-09.02) ---

class ExtensionPreviewBody(BaseModel):
    profile_id: str
    mappings: list[dict]
    origin: str
    tab_id: int
    fingerprint: str
    mapping_version: int = 1
    document_link_id: str = ""


def _check_bearer(db, request, session, scope):
    """Require a valid scoped token. Fails closed.

    Resolves F-SEC-001. The previous implementation returned immediately when
    no Authorization header was present, so the scope check never ran and any
    cookie-authenticated session could drive these endpoints with no token at
    all. It failed open.

    Tokens are now the persistent integration credentials, so they survive a
    restart and revocation is auditable (F-SEC-004).
    """
    from scaner.modules.integration import tokens as integration_tokens
    header = request.headers.get("authorization", "")
    if not header:
        raise ApiError(401, "forms.token_required",
                       "A scoped extension token is required for this endpoint")
    if not header.lower().startswith("bearer "):
        raise ApiError(401, "forms.invalid_token",
                       "Authorization header must be 'Bearer <token>'")
    record = integration_tokens.authenticate(db, header[7:].strip(), scope)
    if record.user_id != session.user_id or \
            record.workspace_id != session.workspace_id:
        raise ApiError(403, "forms.token_subject_mismatch",
                       "Token belongs to a different user or workspace")
    return record


@router.post("/extension/preview")
def extension_preview(body: ExtensionPreviewBody, request: Request,
                      db: DbSession = Depends(get_db),
                      session=Depends(require_permission("documents.read"))):
    check_csrf(request, session)
    _check_bearer(db, request, session, "autofill:preview")
    profile = _get_profile(db, body.profile_id, session.workspace_id)
    readiness = {f["field_id"]: f for f in _readiness(db, profile)["fields"]}
    fields = db.scalars(select(ProfileField).where(
        ProfileField.profile_id == profile.id)).all()
    proposed, blocked, missing = {}, [], []
    for mapping in body.mappings:
        target = mapping["target"]
        policy_block = field_policy.block_record(
            target, label=str(mapping.get("label", "")),
            field_type=str(mapping.get("field_type", "")))
        if policy_block is not None:
            blocked.append(policy_block)
            continue
        candidates = [f for f in fields
                      if f.field_key == mapping["source_key"]]
        eligible = [f for f in candidates
                    if readiness.get(f.id, {}).get("eligible")]
        if not candidates:
            missing.append(target)
        elif not eligible:
            blocked.append({"target": target,
                            "reason": readiness[candidates[0].id]["reasons"]})
        else:
            proposed[target] = transform(
                _dec(eligible[0].value_encrypted),
                mapping.get("transform", "text"),
                mapping.get("option_map", {}))
    # Persisted, encrypted, single-use (F-SEC-004). The binding ties the
    # preview to this origin, tab and form fingerprint.
    from scaner.modules.integration import contract as autofill_contract
    binding = autofill_contract._binding_hash({
        "profile": profile.id, "profile_version": profile.version,
        "origin": body.origin, "tab_id": body.tab_id,
        "fingerprint": body.fingerprint,
        "mapping_version": body.mapping_version,
        "document_link_id": body.document_link_id,
        "proposed": proposed})
    nonce = autofill_contract.create_pending(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        client="browser_extension", profile_id=profile.id,
        target_kind="browser_dom", binding=binding, proposed=proposed,
        context={"mappings": body.mappings, "target_kind": "browser_dom",
                 "context": {"origin": body.origin, "tab_id": body.tab_id,
                             "fingerprint": body.fingerprint}})
    return {"proposed": proposed, "blocked": blocked, "missing": missing,
            "nonce": nonce, "origin": body.origin, "binding": binding}


class ExtensionConfirmBody(BaseModel):
    nonce: str
    origin: str
    tab_id: int
    fingerprint: str
    profile_id: str
    binding: str


@router.post("/extension/confirm")
def extension_confirm(body: ExtensionConfirmBody, request: Request,
                      db: DbSession = Depends(get_db),
                      session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    _check_bearer(db, request, session, "autofill:confirm")
    from scaner.modules.integration import contract as autofill_contract
    profile = _get_profile(db, body.profile_id, session.workspace_id)
    result = autofill_contract.confirm(
        db, nonce=body.nonce, binding=body.binding,
        workspace_id=session.workspace_id, user_id=session.user_id,
        client="browser_extension", profile=profile)
    audit(db, "forms.extension_fill_confirmed", session.workspace_id,
          session.user_id, "profile", profile.id)
    db.commit()
    return result


# Scoped, expiring, revocable extension credentials (PH-09.03), now backed by
# the persistent integration store so issuance, expiry and revocation survive
# a restart and are auditable (F-SEC-004).


@router.post("/extension/token")
def issue_extension_token(request: Request,
                          db: DbSession = Depends(get_db),
                          session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    from scaner.modules.integration import tokens as integration_tokens
    raw, record = integration_tokens.issue(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        client="browser_extension",
        scopes=["autofill:discover", "autofill:preview", "autofill:confirm"],
        label="browser extension", session_id=session.id)
    return {"token": raw, "token_id": record.id, "scope": record.scopes,
            "expires_in_seconds": int(
                (record.expires_at.replace(tzinfo=_UTC)
                 - _datetime.now(_UTC)).total_seconds()),
            "expires_at": record.expires_at.isoformat()}


@router.post("/extension/token/revoke")
def revoke_extension_token(request: Request,
                           db: DbSession = Depends(get_db),
                           session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    from scaner.modules.integration import tokens as integration_tokens
    return {"revoked": integration_tokens.revoke(
        db, user_id=session.user_id, workspace_id=session.workspace_id,
        client="browser_extension")}


class OverlayBody(BaseModel):
    document_id: str
    profile_id: str
    fields: list[dict]  # {source_key, x, y, page}
    confirmed: bool = False


@router.post("/overlay")
def flat_overlay(body: OverlayBody, request: Request,
                 db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.write"))):
    """Flat PDF overlay mapping: preview then confirmed derivative;
    original immutable, verified values only."""
    check_csrf(request, session)
    profile = _get_profile(db, body.profile_id, session.workspace_id)
    eligible_ids = {f["field_id"] for f in
                    _readiness(db, profile)["fields"] if f["eligible"]}
    from scaner.modules.profiles.router import _dec
    values = {}
    for pf in db.scalars(select(ProfileField).where(
            ProfileField.profile_id == profile.id)).all():
        if pf.id in eligible_ids:
            values[pf.field_key] = _dec(pf.value_encrypted)
    proposed, blocked = {}, []
    for field in body.fields:
        if field.get("source_key", "") not in values:
            blocked.append(field.get("source_key", ""))
        else:
            proposed[field["source_key"]] = values[field["source_key"]]
    if not body.confirmed:
        return {"preview": True, "proposed": proposed, "blocked": blocked}
    if blocked:
        raise ApiError(422, "forms.overlay_blocked",
                       f"Unverified fields: {', '.join(blocked)}")
    from scaner.modules.documents import service as _docs
    document = _docs.get_scoped(db, body.document_id, session.workspace_id)
    from scaner.db.models import DocumentVersion as _DV
    version = db.get(_DV, document.current_version_id)
    data = _docs.read_version_bytes(document, version)
    import io as _io
    from pypdf import PdfReader as _Reader, PdfWriter as _Writer
    from reportlab.pdfgen import canvas as _canvas
    reader = _Reader(_io.BytesIO(data))
    writer = _Writer()
    for index, pdf_page in enumerate(reader.pages):
        overlay_buffer = _io.BytesIO()
        overlay = _canvas.Canvas(
            overlay_buffer,
            pagesize=(float(pdf_page.mediabox.width),
                      float(pdf_page.mediabox.height)))
        for field in body.fields:
            if int(field.get("page", 0)) == index:
                overlay.drawString(float(field["x"]), float(field["y"]),
                                   proposed[field["source_key"]])
        overlay.save()
        overlay_buffer.seek(0)
        pdf_page.merge_page(_Reader(overlay_buffer).pages[0])
        writer.add_page(pdf_page)
    output = _io.BytesIO()
    writer.write(output)
    derivative = _docs.create_document(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        data=output.getvalue(), filename="overlay-filled.pdf",
        title="Overlay filled form", document_type="filled_form",
        storage_area="persistent", retention_class="standard",
        metadata_json=json.dumps({"profile_id": body.profile_id,
                                  "source_document_id": body.document_id}))
    audit(db, "forms.overlay_filled", session.workspace_id,
          session.user_id, "document", derivative.id)
    db.commit()
    return {"preview": False, "document_id": derivative.id,
            "proposed": proposed}
