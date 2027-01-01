import json

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core import crypto
from scaner.core.errors import ApiError
from scaner.db.models import (DocumentVersion, IdentityResult, Profile,
                              ProfileDocumentLink, ProfileField,
                              ProfileFieldHistory)
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.core.config import settings
from scaner.core.crypto import get_master_key
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit
from scaner.modules.ocr.router import _read_encrypted

router = APIRouter(prefix="/api/v1/profiles", tags=["profiles"])

PERSON_FIELDS = {"surname", "given_names", "full_name", "date_of_birth",
                 "nationality", "sex", "father_name", "mother_name",
                 "address", "name_en", "name_bn", "phone", "email"}
DOCUMENT_FIELDS = {"document_number", "expiry_date", "issue_date",
                   "place_of_birth"}


def _enc(value: str) -> str:
    return json.dumps(crypto.encrypt_bytes(get_master_key(settings), value.encode()))


def _dec(payload: str) -> str:
    if not payload or payload == "{}":
        return ""
    return crypto.decrypt_bytes(get_master_key(settings), json.loads(payload)).decode()


class ProfileBody(BaseModel):
    display_name: str
    fields: dict[str, str] = {}


class FromIdentityBody(BaseModel):
    identity_result_id: str
    display_name: str = ""
    justifications: dict[str, str] = {}


class LinkBody(BaseModel):
    document_id: str
    version_id: str = ""
    document_type: str = "generic"
    role: str = ""
    identity_result_id: str = ""
    justifications: dict[str, str] = {}
    confirm_subject_match: bool = False


class FieldBody(BaseModel):
    field_key: str
    value: str
    scope: str = "person"
    link_id: str = ""
    justification: str = ""


def _get_profile(db, profile_id, workspace_id) -> Profile:
    row = db.get(Profile, profile_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(404, "profile.not_found", "Profile not found")
    return row


def _history(db, profile_id, field, action, detail, actor_id):
    db.add(ProfileFieldHistory(
        profile_id=profile_id, field_id=field.id if field else "",
        field_key=field.field_key if field else "", action=action,
        detail_encrypted=_enc(json.dumps(detail, ensure_ascii=False)),
        actor_id=actor_id))


def _set_field(db, profile, field_key, value, *, scope="person", link=None,
               verified=False, provenance=None, justification="", actor_id=None):
    """Never silently overwrite: differing existing value needs justification."""
    existing = db.scalar(select(ProfileField).where(
        ProfileField.profile_id == profile.id,
        ProfileField.field_key == field_key,
        ProfileField.link_id == (link.id if link else None)))
    if existing is not None:
        old = _dec(existing.value_encrypted)
        if old != value and not justification.strip():
            raise ApiError(409, "profile.conflict_justification_required",
                           f"Field {field_key} already has a different value; "
                           "explicit justification required")
        _history(db, profile.id, existing, "updated",
                 {"old": old, "new": value, "justification": justification},
                 actor_id)
        existing.value_encrypted = _enc(value)
        existing.human_verified = verified or existing.human_verified
        existing.status = "verified" if existing.human_verified else "unverified"
        existing.autofill_eligible = existing.human_verified
        if provenance:
            existing.provenance_json = json.dumps(provenance)
        return existing
    field = ProfileField(
        profile_id=profile.id, link_id=link.id if link else None, scope=scope,
        field_key=field_key, value_encrypted=_enc(value),
        status="verified" if verified else "unverified",
        human_verified=verified, autofill_eligible=verified,
        provenance_json=json.dumps(provenance or {}))
    db.add(field)
    db.flush()
    _history(db, profile.id, field, "created",
             {"value": value, "justification": justification}, actor_id)
    return field


def _serialize_field(field: ProfileField) -> dict:
    return {"id": field.id, "field_key": field.field_key, "scope": field.scope,
            "link_id": field.link_id, "value": _dec(field.value_encrypted),
            "status": field.status, "human_verified": field.human_verified,
            "autofill_eligible": field.autofill_eligible,
            "provenance": json.loads(field.provenance_json or "{}")}


def _detail(db, profile: Profile) -> dict:
    fields = db.scalars(select(ProfileField).where(
        ProfileField.profile_id == profile.id)).all()
    links = db.scalars(select(ProfileDocumentLink).where(
        ProfileDocumentLink.profile_id == profile.id)).all()
    # The same descriptors the browser panel and Quick Insert show, from the
    # one function that works them out. Section 11 wants a person with two
    # passports to see which is current, which is expired and which has been
    # superseded, and a document-scoped value to name the instance it came
    # from; neither was visible here, where the only clue was eight
    # characters of a document id. A second implementation of "which
    # instance is current" is exactly what the shared-engine rule forbids.
    from scaner.modules.integration.contract import describe_instances
    described = describe_instances(db, profile=profile)
    history = db.scalars(select(ProfileFieldHistory).where(
        ProfileFieldHistory.profile_id == profile.id)
        .order_by(ProfileFieldHistory.created_at.desc()).limit(100)).all()
    return {"id": profile.id, "display_name": profile.display_name,
            "status": profile.status, "version": profile.version,
            "fields": [{**_serialize_field(f),
                        "document_title": described.get(
                            f.link_id or "", {}).get("document_title", ""),
                        "document_state": described.get(
                            f.link_id or "", {}).get("state", "")}
                       for f in fields],
            "documents": [{"id": link.id, "document_id": link.document_id,
                           "version_id": link.version_id,
                           "document_type": link.document_type,
                           "role": link.role, "status": link.status,
                           "is_current": link.is_current,
                           "document_title": described.get(
                               link.id, {}).get("document_title", ""),
                           "state": described.get(link.id, {}).get("state", ""),
                           "expires_at": described.get(
                               link.id, {}).get("expires_at"),
                           "identity_result_id": link.identity_result_id}
                          for link in links],
            "history": [{"field_key": h.field_key, "action": h.action,
                         "detail": json.loads(_dec(h.detail_encrypted) or "{}"),
                         "created_at": h.created_at.isoformat()
                         if h.created_at else None} for h in history]}


@router.get("")
def list_profiles(db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(Profile).where(
        Profile.workspace_id == session.workspace_id)
        .order_by(Profile.created_at.desc())).all()
    return {"profiles": [{"id": p.id, "display_name": p.display_name,
                          "status": p.status} for p in rows]}


@router.post("", status_code=201)
def create_profile(body: ProfileBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    profile = Profile(workspace_id=session.workspace_id,
                      display_name=body.display_name)
    db.add(profile)
    db.flush()
    for key, value in body.fields.items():
        _set_field(db, profile, key, value, verified=False,
                   provenance={"source": "manual"}, actor_id=session.user_id)
    audit(db, "profile.created", session.workspace_id, session.user_id,
          "profile", profile.id)
    db.commit()
    return _detail(db, profile)


def _identity_payload(db, identity_result_id, workspace_id):
    row = db.get(IdentityResult, identity_result_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(404, "identity.result_not_found", "Identity result not found")
    doc_service.get_scoped(db, row.document_id, workspace_id)
    data = json.loads(_read_encrypted(row.storage_key, row.encryption_json))
    verifications = []
    if row.verification_storage_key:
        verifications = json.loads(_read_encrypted(
            row.verification_storage_key, row.verification_encryption_json))
    return row, data, {v["field_id"]: v for v in verifications
                       if v.get("action") == "verified"}


def _apply_identity(db, profile, link, identity_row, data, verified,
                    justifications, actor_id):
    """Only human-verified values enter a profile. Conflicting/uncertain
    fields additionally require recorded justification. A prefilled
    candidate is never treated as verified."""
    applied = []
    for field_id, verification in verified.items():
        state = data["fields"].get(field_id, {})
        value = str(verification.get("value", "")).strip()
        if not value:
            continue
        if state.get("status") != "resolved" and \
                not justifications.get(field_id, "").strip():
            raise ApiError(
                422, "profile.justification_required",
                f"Field {field_id} was uncertain/conflicting; recorded "
                "justification required")
        scope = "document" if field_id in DOCUMENT_FIELDS else "person"
        _set_field(db, profile, field_id, value, scope=scope,
                   link=link if scope == "document" else None, verified=True,
                   provenance={"source": "identity_result",
                               "identity_result_id": identity_row.id,
                               "document_id": identity_row.document_id,
                               "version_id": identity_row.version_id},
                   justification=justifications.get(field_id, ""),
                   actor_id=actor_id)
        applied.append(field_id)
    return applied


@router.post("/from-identity", status_code=201)
def create_from_identity(body: FromIdentityBody, request: Request,
                         db: DbSession = Depends(get_db),
                         session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    row, data, verified = _identity_payload(
        db, body.identity_result_id, session.workspace_id)
    if not verified:
        raise ApiError(422, "profile.no_verified_fields",
                       "Profile creation requires human-verified fields; "
                       "unverified candidates cannot be promoted")
    name = body.display_name or verified.get("full_name", {}).get("value") or \
        " ".join(filter(None, [verified.get("given_names", {}).get("value"),
                               verified.get("surname", {}).get("value")])) \
        or "Unnamed profile"
    profile = Profile(workspace_id=session.workspace_id, display_name=name)
    db.add(profile)
    db.flush()
    link = ProfileDocumentLink(
        profile_id=profile.id, workspace_id=session.workspace_id,
        document_id=row.document_id, version_id=row.version_id,
        document_type=row.document_type, identity_result_id=row.id,
        created_by=session.user_id)
    db.add(link)
    db.flush()
    _apply_identity(db, profile, link, row, data, verified,
                    body.justifications, session.user_id)
    audit(db, "profile.created_from_identity", session.workspace_id,
          session.user_id, "profile", profile.id)
    db.commit()
    return _detail(db, profile)


@router.get("/search")
def search_profiles(q: str = "", db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.read"))):
    query = q.strip().lower()
    profiles = db.scalars(select(Profile).where(
        Profile.workspace_id == session.workspace_id).limit(500)).all()
    results = []
    for profile in profiles:
        matched = []
        if query and query in profile.display_name.lower():
            matched.append("display_name")
        for field in db.scalars(select(ProfileField).where(
                ProfileField.profile_id == profile.id)).all():
            if field.field_key in SEARCHABLE and query and \
                    query in _dec(field.value_encrypted).lower():
                matched.append(field.field_key)
        if not query or matched:
            results.append({"id": profile.id,
                            "display_name": profile.display_name,
                            "status": profile.status,
                            "matched_fields": matched})
    return {"profiles": results}


@router.get("/duplicates")
def duplicate_suggestions(db: DbSession = Depends(get_db),
                          session=Depends(require_permission("documents.read"))):
    """Review suggestions only; never merges automatically."""
    profiles = db.scalars(select(Profile).where(
        Profile.workspace_id == session.workspace_id).limit(500)).all()
    signatures = {}
    for profile in profiles:
        values = {f.field_key: _dec(f.value_encrypted).lower()
                  for f in db.scalars(select(ProfileField).where(
                      ProfileField.profile_id == profile.id)).all()}
        signatures[profile.id] = values
    suggestions = []
    ids = [p.id for p in profiles]
    for i, first in enumerate(ids):
        for second in ids[i + 1:]:
            reasons = [key for key in ("document_number", "date_of_birth",
                                       "full_name", "surname")
                       if signatures[first].get(key)
                       and signatures[first].get(key)
                       == signatures[second].get(key)]
            if len(reasons) >= 2 or "document_number" in reasons:
                suggestions.append({"profile_ids": [first, second],
                                    "reasons": reasons,
                                    "action": "review_only_no_auto_merge"})
    return {"suggestions": suggestions}


@router.get("/{profile_id}")
def get_profile(profile_id: str, db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.read"))):
    return _detail(db, _get_profile(db, profile_id, session.workspace_id))


@router.post("/{profile_id}/documents", status_code=201)
def link_document(profile_id: str, body: LinkBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    profile = _get_profile(db, profile_id, session.workspace_id)
    document = doc_service.get_scoped(db, body.document_id, session.workspace_id)
    version_id = body.version_id or document.current_version_id
    version = db.get(DocumentVersion, version_id)
    if version is None or version.document_id != document.id:
        raise ApiError(404, "document.version_not_found", "Version not found")
    identity = None
    if body.identity_result_id:
        identity = _identity_payload(db, body.identity_result_id,
                                     session.workspace_id)
        row, data, verified = identity
        if row.document_id != document.id:
            raise ApiError(422, "profile.identity_document_mismatch",
                           "Identity result belongs to a different document")
        # Unrelated-subject guard: verified name/DOB conflicting with the
        # profile cannot be linked silently.
        existing = {f.field_key: _dec(f.value_encrypted) for f in db.scalars(
            select(ProfileField).where(ProfileField.profile_id == profile.id,
                                       ProfileField.scope == "person")).all()}
        conflicts = [key for key in ("full_name", "surname", "date_of_birth")
                     if key in existing and key in verified
                     and existing[key].lower()
                     != str(verified[key]["value"]).lower()]
        if conflicts and not body.confirm_subject_match:
            raise ApiError(409, "profile.subject_mismatch",
                           "Verified identity conflicts with profile fields "
                           f"{conflicts}; explicit subject-match confirmation "
                           "and justification required")
        if conflicts and not any(body.justifications.get(k, "").strip()
                                 for k in conflicts):
            raise ApiError(422, "profile.justification_required",
                           "Conflicting identity values require recorded "
                           "justification")
    link = ProfileDocumentLink(
        profile_id=profile.id, workspace_id=session.workspace_id,
        document_id=document.id, version_id=version_id,
        document_type=body.document_type, role=body.role,
        identity_result_id=body.identity_result_id,
        created_by=session.user_id)
    db.add(link)
    db.flush()
    if identity:
        row, data, verified = identity
        _apply_identity(db, profile, link, row, data, verified,
                        body.justifications, session.user_id)
    audit(db, "profile.document_linked", session.workspace_id, session.user_id,
          "profile", profile.id)
    db.commit()
    return _detail(db, profile)


@router.post("/{profile_id}/fields", status_code=201)
def set_field(profile_id: str, body: FieldBody, request: Request,
              db: DbSession = Depends(get_db),
              session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    profile = _get_profile(db, profile_id, session.workspace_id)
    link = None
    if body.link_id:
        link = db.get(ProfileDocumentLink, body.link_id)
        if link is None or link.profile_id != profile.id:
            raise ApiError(404, "profile.link_not_found", "Document link not found")
    if body.scope not in ("person", "document"):
        raise ApiError(422, "profile.invalid_scope",
                       "Scope must be 'person' or 'document'")
    # REC-06 addendum. A document-level key stored as a person field is the
    # state the readiness service has to refuse later; refusing it here means
    # the bad state is never created, and the operator is told which document
    # instance to attach it to instead of discovering months later that the
    # value is unusable.
    from scaner.core import field_registry
    if field_registry.is_document_field(body.field_key):
        if link is None:
            raise ApiError(
                422, "profile.document_field_requires_instance",
                f"'{body.field_key}' belongs to a document, not to the "
                "person. Link the document to this profile and set the field "
                "against that instance.")
        if not field_registry.accepts_document_type(body.field_key,
                                                    link.document_type):
            raise ApiError(
                422, "profile.field_not_valid_for_document_type",
                f"'{body.field_key}' does not exist on a "
                f"'{link.document_type}' document.")
        body.scope = "document"
    _set_field(db, profile, body.field_key, body.value, scope=body.scope,
               link=link, verified=False, provenance={"source": "manual"},
               justification=body.justification, actor_id=session.user_id)
    audit(db, "profile.field_set", session.workspace_id, session.user_id,
          "profile", profile.id)
    db.commit()
    return _detail(db, profile)


class LifecycleBody(BaseModel):
    status: str  # active | expired | superseded | archived
    justification: str = ""


class FieldVerifyBody(BaseModel):
    value: str = ""
    justification: str


class ExportBody(BaseModel):
    field_ids: list[str]


SEARCHABLE = {"surname", "given_names", "full_name", "name_en", "name_bn",
              "document_number", "phone", "email", "date_of_birth"}


def _readiness(db, profile: Profile) -> dict:
    """Reusable-field eligibility: verified alone never authorizes reuse.

    Document must be active, explicitly current for document fields, not
    expired, and the profile active.

    REC-06 addendum. The document checks below used to be reached only when
    ``field.scope == "document"`` -- a column the *caller* fills in. A
    passport number written with ``scope="person"`` therefore skipped every
    one of them and became reusable on verification alone, with no document
    instance behind it at all. That is how a synthetic form received a
    passport number, an issue date and an expiry date while the panel
    correctly reported that no documents were linked to the person.

    The requirement now comes from the field's identity, not from the
    caller's claim about it: the canonical registry says which keys are
    document-level, and a document-level key without a live instance behind
    it is refused here, at the one boundary every surface calls.
    """
    from datetime import date

    from scaner.core import field_registry
    links = {link.id: link for link in db.scalars(select(ProfileDocumentLink)
             .where(ProfileDocumentLink.profile_id == profile.id)).all()}
    fields = db.scalars(select(ProfileField).where(
        ProfileField.profile_id == profile.id)).all()
    expiry_by_link = {}
    for field in fields:
        if field.field_key == "expiry_date" and field.link_id:
            expiry_by_link[field.link_id] = _dec(field.value_encrypted)
    items, reusable = [], 0
    for field in fields:
        reasons = []
        if profile.status != "active":
            reasons.append("profile_not_active")
        if not field.human_verified:
            reasons.append("unverified")
        if field.status in ("conflicting", "superseded"):
            reasons.append(field.status)
        document_level = field_registry.is_document_field(field.field_key)
        if document_level and (field.scope != "document" or not field.link_id):
            # Fails closed: the value may well be correct, but nothing here
            # can say which document instance it came from, whether that
            # document is current, or whether it has expired.
            reasons.append("document_field_without_document_instance")
        if field.scope == "document" or (document_level and field.link_id):
            link = links.get(field.link_id)
            if link is None:
                reasons.append("document_link_missing")
            else:
                if document_level and not field_registry.accepts_document_type(
                        field.field_key, link.document_type):
                    reasons.append("field_not_valid_for_document_type")
                if link.status != "active":
                    reasons.append(f"document_{link.status}")
                if not link.is_current:
                    reasons.append("document_not_selected_current")
                expiry = expiry_by_link.get(link.id, "")
                if expiry and expiry < date.today().isoformat():
                    reasons.append("document_expired")
                try:
                    doc_service.get_scoped(db, link.document_id,
                                           profile.workspace_id)
                except Exception:
                    reasons.append("source_evidence_inaccessible")
        eligible = not reasons
        reusable += 1 if eligible else 0
        items.append({"field_id": field.id, "field_key": field.field_key,
                      "scope": field.scope, "link_id": field.link_id,
                      "level": field_registry.level(field.field_key),
                      "document_type": (links[field.link_id].document_type
                                        if field.link_id in links else ""),
                      "eligible": eligible, "reasons": reasons})
    return {"profile_id": profile.id, "reusable_count": reusable,
            "total_fields": len(fields), "fields": items,
            "registry_version": field_registry.version(),
            "note": "Eligibility is necessary, not sufficient: explicit "
                    "user selection and preview are still required."}


@router.get("/{profile_id}/readiness")
def profile_readiness(profile_id: str, db: DbSession = Depends(get_db),
                      session=Depends(require_permission("documents.read"))):
    return _readiness(db, _get_profile(db, profile_id, session.workspace_id))


@router.post("/{profile_id}/documents/{link_id}/lifecycle")
def set_lifecycle(profile_id: str, link_id: str, body: LifecycleBody,
                  request: Request, db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    profile = _get_profile(db, profile_id, session.workspace_id)
    if body.status not in ("active", "expired", "superseded", "archived"):
        raise ApiError(422, "profile.invalid_lifecycle", "Invalid status")
    link = db.get(ProfileDocumentLink, link_id)
    if link is None or link.profile_id != profile.id:
        raise ApiError(404, "profile.link_not_found", "Document link not found")
    link.status = body.status
    if body.status != "active":
        link.is_current = False
        # Invalidate reuse eligibility of its fields.
        for field in db.scalars(select(ProfileField).where(
                ProfileField.link_id == link.id)).all():
            field.autofill_eligible = False
            if body.status == "superseded":
                field.status = "superseded"
    audit(db, "profile.document_lifecycle", session.workspace_id,
          session.user_id, "profile", profile.id)
    db.commit()
    return _detail(db, profile)


class ProfileLifecycleBody(BaseModel):
    status: str   # active | archived


@router.post("/{profile_id}/lifecycle")
def set_profile_lifecycle(profile_id: str, body: ProfileLifecycleBody,
                          request: Request, db: DbSession = Depends(get_db),
                          session=Depends(require_permission("documents.write"))):
    """Activate or archive a subject profile.

    Added in REC-04. The readiness engine has always refused reuse from a
    profile whose status is not ``active`` -- but nothing could change that
    status, so the rule was unreachable and untestable through the API. A
    subject who withdraws, or a profile created in error, had no way to be
    taken out of reuse short of editing the database.

    Archiving revokes reuse; it destroys nothing. The fields, their evidence
    and their provenance all remain, and reactivating restores exactly the
    eligibility the readiness rules give them at that moment -- it does not
    re-verify anything.
    """
    check_csrf(request, session)
    if body.status not in ("active", "archived"):
        raise ApiError(422, "profile.invalid_status",
                       "Status must be active or archived")
    profile = db.get(Profile, profile_id)
    if profile is None or profile.workspace_id != session.workspace_id:
        raise ApiError(404, "profiles.not_found", "Profile not found")
    previous = profile.status
    profile.status = body.status
    audit(db, f"profile.{body.status}", session.workspace_id, session.user_id,
          "profile", profile.id)
    db.commit()
    readiness = _readiness(db, profile)
    return {"id": profile.id, "status": profile.status,
            "previous_status": previous,
            "reusable_count": readiness["reusable_count"],
            "total_fields": readiness["total_fields"],
            "note": ("Archiving revokes reuse and destroys nothing. Fields, "
                     "evidence and provenance are retained.")}


@router.post("/{profile_id}/documents/{link_id}/select-current")
def select_current(profile_id: str, link_id: str, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    """Explicit document-instance selection for passport/NID field reuse."""
    check_csrf(request, session)
    profile = _get_profile(db, profile_id, session.workspace_id)
    link = db.get(ProfileDocumentLink, link_id)
    if link is None or link.profile_id != profile.id:
        raise ApiError(404, "profile.link_not_found", "Document link not found")
    if link.status != "active":
        raise ApiError(409, "profile.document_not_active",
                       "Only an active document can be selected current")
    for other in db.scalars(select(ProfileDocumentLink).where(
            ProfileDocumentLink.profile_id == profile.id,
            ProfileDocumentLink.document_type == link.document_type)).all():
        other.is_current = other.id == link.id
    audit(db, "profile.document_selected_current", session.workspace_id,
          session.user_id, "profile", profile.id)
    db.commit()
    return _detail(db, profile)


@router.post("/{profile_id}/fields/{field_id}/verify")
def verify_field(profile_id: str, field_id: str, body: FieldVerifyBody,
                 request: Request, db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    profile = _get_profile(db, profile_id, session.workspace_id)
    if not body.justification.strip():
        raise ApiError(422, "profile.justification_required",
                       "Field verification requires recorded justification")
    field = db.get(ProfileField, field_id)
    if field is None or field.profile_id != profile.id:
        raise ApiError(404, "profile.field_not_found", "Field not found")
    if body.value and body.value != _dec(field.value_encrypted):
        _history(db, profile.id, field, "corrected",
                 {"old": _dec(field.value_encrypted), "new": body.value,
                  "justification": body.justification}, session.user_id)
        field.value_encrypted = _enc(body.value)
    field.human_verified = True
    field.status = "verified"
    field.autofill_eligible = True
    _history(db, profile.id, field, "verified",
             {"justification": body.justification}, session.user_id)
    audit(db, "profile.field_verified", session.workspace_id, session.user_id,
          "profile", profile.id)
    db.commit()
    return _detail(db, profile)


@router.post("/{profile_id}/export")
def export_selected(profile_id: str, body: ExportBody, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.download"))):
    """Controlled selected-data export; audited, explicit fields only."""
    check_csrf(request, session)
    profile = _get_profile(db, profile_id, session.workspace_id)
    selected = []
    for field_id in body.field_ids:
        field = db.get(ProfileField, field_id)
        if field is None or field.profile_id != profile.id:
            raise ApiError(404, "profile.field_not_found", "Field not found")
        selected.append({"field_key": field.field_key, "scope": field.scope,
                         "value": _dec(field.value_encrypted),
                         "status": field.status,
                         "human_verified": field.human_verified})
    audit(db, "profile.selected_export", session.workspace_id, session.user_id,
          "profile", profile.id)
    db.commit()
    return {"profile_id": profile.id, "display_name": profile.display_name,
            "fields": selected}
