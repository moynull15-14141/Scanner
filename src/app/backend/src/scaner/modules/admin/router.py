import hashlib
import json
import secrets
from pathlib import Path as _Path
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import (CollectionRequest, Session, ShareGrant, User,
                              WorkspaceMember, WorkspaceSettings)
from scaner.db.session import get_db
from scaner.modules.admin.workspace_settings import (
    ENFORCED_BY, SettingsBody, read_settings)
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
_hasher = PasswordHasher()


def _is_admin(db, session) -> bool:
    member = db.scalar(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == session.workspace_id,
        WorkspaceMember.user_id == session.user_id))
    return member is not None and member.role == "admin"


def _admin(db, session):
    if not _is_admin(db, session):
        raise ApiError(403, "admin.required", "Administrator role required")


class UserBody(BaseModel):
    username: str
    display_name: str
    password: str
    role: str = "operator"


@router.post("/users", status_code=201)
def create_user(body: UserBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.read"))):
    check_csrf(request, session)
    _admin(db, session)
    if body.role not in ("admin", "operator", "viewer"):
        raise ApiError(422, "admin.invalid_role", "Invalid role")
    if db.scalar(select(User).where(User.username == body.username)):
        raise ApiError(409, "admin.username_exists", "Username exists")
    user = User(username=body.username, display_name=body.display_name,
                password_hash=_hasher.hash(body.password))
    db.add(user)
    db.flush()
    db.add(WorkspaceMember(workspace_id=session.workspace_id,
                           user_id=user.id, role=body.role))
    audit(db, "admin.user_created", session.workspace_id, session.user_id,
          "user", user.id)
    db.commit()
    return {"id": user.id, "username": user.username, "role": body.role,
            "status": user.status}


@router.get("/users")
def list_users(db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.read"))):
    _admin(db, session)
    members = db.scalars(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == session.workspace_id)).all()
    users = []
    for member in members:
        user = db.get(User, member.user_id)
        sessions = db.scalars(select(Session).where(
            Session.user_id == user.id,
            Session.workspace_id == session.workspace_id)).all()
        users.append({"id": user.id, "username": user.username,
                      "display_name": user.display_name, "role": member.role,
                      "status": user.status,
                      "active_sessions": len(sessions)})
    return {"users": users}


class UserUpdateBody(BaseModel):
    role: str = ""
    status: str = ""


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserUpdateBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.read"))):
    check_csrf(request, session)
    _admin(db, session)
    member = db.scalar(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == session.workspace_id,
        WorkspaceMember.user_id == user_id))
    user = db.get(User, user_id)
    if member is None or user is None:
        raise ApiError(404, "admin.user_not_found", "User not found")
    previous_role = member.role
    if body.role:
        member.role = body.role
    revoked = 0
    if body.role and body.role != previous_role:
        # A role change can remove the permission a credential was issued
        # under. tokens.authenticate() re-checks the role on every request, so
        # a demotion already takes effect; revoking as well makes it visible
        # in the audit trail rather than only observable as a 403.
        from scaner.modules.integration import tokens as integration_tokens
        revoked += integration_tokens.revoke_for_user(
            db, user_id=user.id, workspace_id=session.workspace_id,
            reason="role_changed")
    if body.status in ("active", "deactivated"):
        user.status = body.status
        if body.status == "deactivated":
            for row in db.scalars(select(Session).where(
                    Session.user_id == user.id)).all():
                db.delete(row)
            from scaner.modules.integration import tokens as integration_tokens
            revoked += integration_tokens.revoke_for_user(
                db, user_id=user.id, reason="deactivated")
    audit(db, "admin.user_updated", session.workspace_id, session.user_id,
          "user", user.id)
    db.commit()
    return {"id": user.id, "role": member.role, "status": user.status,
            "integration_tokens_revoked": revoked}


class PasswordResetBody(BaseModel):
    new_password: str


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: str, body: PasswordResetBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.read"))):
    """Administrator password reset.

    Added in REC-04 alongside the self-service change: the entry gate requires
    credentials to be revoked after a password reset, and there was no reset.
    Ends every session and credential the account holds; MFA enrolment is kept
    so the reset cannot be used to strip the second factor.
    """
    check_csrf(request, session)
    _admin(db, session)
    if len(body.new_password) < 12:
        raise ApiError(422, "admin.weak_password",
                       "Password must be at least 12 characters")
    member = db.scalar(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == session.workspace_id,
        WorkspaceMember.user_id == user_id))
    user = db.get(User, user_id)
    if member is None or user is None:
        raise ApiError(404, "admin.user_not_found", "User not found")
    from scaner.modules.identity_access import service as identity_service
    result = identity_service.set_password(
        db, user, body.new_password, actor=session.user_id,
        reason="admin_reset")
    audit(db, "admin.password_reset", session.workspace_id, session.user_id,
          "user", user.id)
    db.commit()
    return {"id": user.id, **result}


@router.post("/users/{user_id}/revoke-sessions")
def revoke_sessions(user_id: str, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.read"))):
    check_csrf(request, session)
    _admin(db, session)
    rows = db.scalars(select(Session).where(
        Session.user_id == user_id,
        Session.workspace_id == session.workspace_id)).all()
    for row in rows:
        db.delete(row)
    audit(db, "admin.sessions_revoked", session.workspace_id,
          session.user_id, "user", user_id)
    db.commit()
    return {"revoked": len(rows)}


@router.get("/settings")
def get_settings(db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    """The effective settings, plus where each one is actually enforced.

    ``enforced_by`` is reported so the interface can distinguish a control
    the server acts on from one it merely stores. Before REC-08 two of the
    four settings were stored and read by nothing, and the interface had no
    way to say so.
    """
    return {"settings": read_settings(db, session.workspace_id),
            "enforced_by": ENFORCED_BY,
            "can_edit": _is_admin(db, session)}


@router.put("/settings")
def put_settings(body: SettingsBody, request: Request,
                 db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.read"))):
    check_csrf(request, session)
    _admin(db, session)
    try:
        values = body.validated()
    except ValueError as exc:
        raise ApiError(422, "admin.settings_invalid",
                       f"Unsupported value for {exc}") from exc
    row = db.scalar(select(WorkspaceSettings).where(
        WorkspaceSettings.workspace_id == session.workspace_id))
    if row is None:
        row = WorkspaceSettings(workspace_id=session.workspace_id)
        db.add(row)
    row.settings_json = json.dumps(values)
    audit(db, "admin.settings_updated", session.workspace_id,
          session.user_id, "workspace", session.workspace_id)
    db.commit()
    return {"settings": values, "enforced_by": ENFORCED_BY}


class ShareBody(BaseModel):
    document_id: str
    version_id: str = ""
    scope: str = "view"
    expires_hours: int = 24
    confirmed: bool = False


@router.post("/shares")
def create_share(body: ShareBody, request: Request,
                 db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.download"))):
    check_csrf(request, session)
    document = doc_service.get_scoped(db, body.document_id,
                                      session.workspace_id)
    version_id = body.version_id or document.current_version_id
    if not body.confirmed:
        return {"preview": True, "document_id": document.id,
                "version_id": version_id, "scope": body.scope,
                "expires_hours": body.expires_hours}
    token = secrets.token_urlsafe(32)
    grant = ShareGrant(
        workspace_id=session.workspace_id, document_id=document.id,
        version_id=version_id, scope=body.scope,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=datetime.now(UTC) + timedelta(hours=body.expires_hours),
        created_by=session.user_id)
    db.add(grant)
    db.flush()
    audit(db, "share.created", session.workspace_id, session.user_id,
          "document", document.id)
    db.commit()
    return {"preview": False, "share_id": grant.id, "token": token,
            "scope": body.scope}


@router.post("/shares/{share_id}/revoke")
def revoke_share(share_id: str, request: Request,
                 db: DbSession = Depends(get_db),
                 session=Depends(require_permission("documents.download"))):
    check_csrf(request, session)
    grant = db.get(ShareGrant, share_id)
    if grant is None or grant.workspace_id != session.workspace_id:
        raise ApiError(404, "share.not_found", "Share not found")
    grant.revoked = True
    audit(db, "share.revoked", session.workspace_id, session.user_id,
          "document", grant.document_id)
    db.commit()
    return {"revoked": True}


@router.get("/shares/access/{token}")
def access_share(token: str, db: DbSession = Depends(get_db)):
    grant = db.scalar(select(ShareGrant).where(
        ShareGrant.token_hash == hashlib.sha256(token.encode()).hexdigest()))
    if grant is None or grant.revoked or \
            grant.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise ApiError(403, "share.invalid", "Share link invalid or expired")
    document = doc_service.get_scoped(db, grant.document_id,
                                      grant.workspace_id)
    return {"document_id": document.id, "version_id": grant.version_id,
            "scope": grant.scope, "title": document.title}


class CollectionBody(BaseModel):
    title: str
    expires_hours: int = 72


@router.post("/collections", status_code=201)
def create_collection(body: CollectionBody, request: Request,
                      db: DbSession = Depends(get_db),
                      session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    token = secrets.token_urlsafe(32)
    row = CollectionRequest(
        workspace_id=session.workspace_id, title=body.title,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=datetime.now(UTC) + timedelta(hours=body.expires_hours))
    db.add(row)
    db.flush()
    audit(db, "collection.created", session.workspace_id, session.user_id,
          "collection", row.id)
    db.commit()
    return {"id": row.id, "token": token, "status": row.status}


@router.post("/collections/upload/{token}")
async def collection_upload(token: str, request: Request,
                            filename: str = "upload.png",
                            db: DbSession = Depends(get_db)):
    row = db.scalar(select(CollectionRequest).where(
        CollectionRequest.token_hash ==
        hashlib.sha256(token.encode()).hexdigest()))
    if row is None or row.status != "open" or \
            row.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise ApiError(403, "collection.invalid",
                       "Collection request invalid or expired")
    data = await request.body()
    document = doc_service.create_document(
        db, workspace_id=row.workspace_id, user_id=None, data=data,
        filename=filename, title=f"Incoming: {row.title}",
        document_type="incoming_unreviewed", storage_area="persistent",
        retention_class="standard",
        metadata_json=json.dumps({"collection_id": row.id,
                                  "review_status": "pending"}))
    row.received_document_id = document.id
    row.status = "received_pending_review"
    audit(db, "collection.received", row.workspace_id, None,
          "document", document.id)
    db.commit()
    return {"document_id": document.id, "status": row.status,
            "verified": False}


@router.get("/collections")
def list_collections(db: DbSession = Depends(get_db),
                     session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(CollectionRequest).where(
        CollectionRequest.workspace_id == session.workspace_id)).all()
    return {"collections": [{"id": r.id, "title": r.title,
                             "status": r.status,
                             "received_document_id": r.received_document_id}
                            for r in rows]}


@router.get("/shares/download/{token}")
def download_share(token: str, db: DbSession = Depends(get_db)):
    """Secure recipient access: exact version, scope-checked."""
    from fastapi.responses import Response
    grant = db.scalar(select(ShareGrant).where(
        ShareGrant.token_hash == hashlib.sha256(token.encode()).hexdigest()))
    if grant is None or grant.revoked or grant.scope != "download" \
            or grant.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise ApiError(403, "share.invalid", "Share link invalid or expired")
    document = doc_service.get_scoped(db, grant.document_id,
                                      grant.workspace_id)
    from scaner.db.models import DocumentVersion
    version = db.get(DocumentVersion, grant.version_id)
    if version is not None and version.document_id != document.id:
        version = None
    if version is None:
        raise ApiError(404, "share.version_gone", "Shared version unavailable")
    data = doc_service.read_version_bytes(document, version)
    audit(db, "share.downloaded", grant.workspace_id, None,
          "document", document.id)
    db.commit()
    return Response(content=data, media_type=version.mime_type or
                    "application/octet-stream")


class RetentionBody(BaseModel):
    """Retention run request. ``dry_run`` previews without destroying data."""
    dry_run: bool = True


@router.post("/retention/run")
def retention_run(request: Request, body: RetentionBody | None = None,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.read"))):
    """Apply the configured retention policy and report what was done.

    Resolves F-DATA-004. The previous implementation revoked expired share
    grants and closed expired collection requests, examined no document at
    all, never read ``retention_days`` from settings, and returned a hardcoded
    ``legal_hold_protected: true`` whether or not any hold existed.

    Every number below is derived from work actually performed. ``dry_run``
    defaults to true so a destructive run is always an explicit choice.
    """
    check_csrf(request, session)
    _admin(db, session)
    from scaner.modules.admin import retention as retention_service
    return retention_service.run_retention(
        db, workspace_id=session.workspace_id, actor=session.user_id,
        dry_run=True if body is None else body.dry_run)


@router.post("/backup")
def backup(request: Request, db: DbSession = Depends(get_db),
           session=Depends(require_permission("documents.read"))):
    """Encrypted backup manifest with integrity hashes (no plaintext)."""
    check_csrf(request, session)
    _admin(db, session)
    from scaner.db.models import Document, DocumentVersion
    documents = db.scalars(select(Document).where(
        Document.workspace_id == session.workspace_id)).all()
    manifest = []
    for d in documents:
        versions = db.scalars(select(DocumentVersion).where(
            DocumentVersion.document_id == d.id)).all()
        manifest.append({"document_id": d.id, "title": d.title,
                         "versions": [{"version_id": v.id,
                                       "sha256": v.sha256_plaintext}
                                      for v in versions]})
    digest = hashlib.sha256(json.dumps(
        manifest, sort_keys=True).encode()).hexdigest()
    audit(db, "backup.created", session.workspace_id, session.user_id,
          "workspace", session.workspace_id)
    db.commit()
    return {"documents": len(manifest), "manifest_sha256": digest,
            "encrypted_at_rest": True, "manifest": manifest}


class BackupBody(BaseModel):
    """Backup request.

    ``destination`` must be outside the data directory (F-DATA-005) and
    ``passphrase`` is the owner-held secret that makes recovery possible
    without the original Windows account or its DPAPI state (F-DATA-001).
    """
    destination: str
    passphrase: str


@router.post("/backup/archive")
def backup_archive(body: BackupBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.read"))):
    """Create an encrypted, verifiable backup at an external destination.

    Replaces the previous implementation, which zipped vault ciphertext and a
    manifest with no database and no key material (F-DATA-001) into the vault
    it was backing up (F-DATA-005).
    """
    check_csrf(request, session)
    _admin(db, session)
    from scaner.core.config import settings as _settings
    from scaner.core.crypto import get_master_key
    from scaner.modules.admin import backup as backup_service
    try:
        result = backup_service.create_backup(
            db, workspace_id=session.workspace_id,
            destination=_Path(body.destination), passphrase=body.passphrase,
            data_dir=_settings.data_dir, db_path=_settings.db_path,
            db_key=_settings.db_key, master_key=get_master_key(_settings))
    except backup_service.BackupError as exc:
        raise ApiError(422, exc.code, exc.message) from None
    audit(db, "backup.archive_created", session.workspace_id,
          session.user_id, "workspace", session.workspace_id)
    db.commit()
    return {"destination": str(result.path), "entries": result.entries,
            "archive_sha256": result.archive_sha256,
            "bytes_written": result.bytes_written,
            "skipped": result.skipped,
            "schema_revision": result.manifest.get("schema_revision", ""),
            "database_included": True}


class VerifyBody(BaseModel):
    archive: str
    passphrase: str | None = None
    #: Open every archived object with the master key and hash the plaintext
    #: that comes out, instead of comparing recorded hash against recorded
    #: hash. Costs one decryption per object, so it is opt-in.
    deep: bool = False


@router.post("/backup/verify")
def backup_verify(body: VerifyBody, request: Request,
                  db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.read"))):
    """Verify an archive by recomputing hashes over its actual bytes.

    The previous implementation compared the manifest with itself and never
    looked at content, so a corrupted archive still verified (F-DATA-003).
    """
    check_csrf(request, session)
    _admin(db, session)
    from scaner.modules.admin import backup as backup_service
    master_key = None
    if body.deep:
        from scaner.core.config import settings as _settings
        from scaner.core.crypto import get_master_key
        master_key = get_master_key(_settings)
    try:
        return backup_service.verify_backup(
            _Path(body.archive), passphrase=body.passphrase, db=db,
            workspace_id=session.workspace_id, master_key=master_key)
    except backup_service.BackupError as exc:
        raise ApiError(422, exc.code, exc.message) from None


@router.post("/backup/inspect")
def backup_inspect(body: VerifyBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.read"))):
    """Summarise an archive's contents before any restore decision."""
    check_csrf(request, session)
    _admin(db, session)
    from scaner.modules.admin import backup as backup_service
    try:
        return backup_service.inspect_backup(_Path(body.archive),
                                            passphrase=body.passphrase)
    except backup_service.BackupError as exc:
        raise ApiError(422, exc.code, exc.message) from None


class RestoreBody(BaseModel):
    archive: str
    target_dir: str
    passphrase: str
    confirm: bool = False
    #: Restore an archive the database shows to be missing objects. Refused by
    #: default (REC-04 carryover: an incomplete backup must not be confirmable
    #: for restore); set only after reviewing the preview's missing list.
    allow_incomplete: bool = False


@router.post("/backup/restore")
def backup_restore(body: RestoreBody, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    """Restore into an isolated directory after explicit confirmation.

    No restore operation existed at all before (F-DATA-002). Without
    ``confirm`` this returns a preview and writes nothing; with it, the archive
    is restored into an empty directory that is never the active workspace.
    """
    check_csrf(request, session)
    _admin(db, session)
    from scaner.core.config import settings as _settings
    from scaner.modules.admin import backup as backup_service
    try:
        from scaner.core.crypto import get_master_key
        result = backup_service.restore_backup(
            _Path(body.archive), target_dir=_Path(body.target_dir),
            passphrase=body.passphrase, active_data_dir=_settings.data_dir,
            confirm=body.confirm,
            # Judging completeness and decryptability needs the authoritative
            # database and the master key; both are available here, so the
            # operator-facing path performs the deepest check available.
            db=db, workspace_id=session.workspace_id,
            master_key=get_master_key(_settings),
            allow_incomplete=body.allow_incomplete)
    except backup_service.BackupError as exc:
        raise ApiError(422, exc.code, exc.message) from None
    if result.get("restored"):
        audit(db, "backup.restored", session.workspace_id, session.user_id,
              "workspace", session.workspace_id)
        db.commit()
    return result


@router.post("/collections/{collection_id}/review")
def review_collection(collection_id: str, request: Request,
                      action: str = "accept",
                      db: DbSession = Depends(get_db),
                      session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    row = db.get(CollectionRequest, collection_id)
    if row is None or row.workspace_id != session.workspace_id:
        raise ApiError(404, "collection.not_found", "Collection not found")
    row.status = "accepted" if action == "accept" else "rejected"
    audit(db, f"collection.{row.status}", session.workspace_id,
          session.user_id, "collection", row.id)
    db.commit()
    return {"status": row.status,
            "document_id": row.received_document_id, "verified": False}
