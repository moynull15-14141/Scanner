import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.config import settings
from scaner.core.errors import ApiError
from scaner.db.models import (AuditRecord, Session, User, Workspace,
                              WorkspaceMember, WorkspaceSettings)

_hasher = PasswordHasher()  # Argon2id defaults

PERMISSIONS = {
    "admin": {"*"},
    "operator": {"documents.read", "documents.write", "profiles.read",
                 "profiles.verify", "jobs.create", "jobs.read", "autofill.preview",
                 "documents.download"},
    "viewer": {"documents.read", "profiles.read", "jobs.read"},
}


def has_permission(role: str, permission: str) -> bool:
    return "*" in PERMISSIONS.get(role, set()) or permission in PERMISSIONS.get(role, set())


def audit(db: DbSession, action: str, workspace_id=None, actor=None,
          object_type="", object_id=""):
    db.add(AuditRecord(action=action, workspace_id=workspace_id,
                       actor_user_id=actor, object_type=object_type,
                       object_id=object_id))


def needs_setup(db: DbSession) -> bool:
    return db.scalar(select(User).limit(1)) is None


def first_run_setup(db: DbSession, username: str, display_name: str,
                    password: str, workspace_name: str):
    if not needs_setup(db):
        raise ApiError(409, "auth.already_initialized", "Already initialized")
    if len(password) < 10:
        raise ApiError(422, "auth.weak_password",
                       "Password must be at least 10 characters")
    workspace = Workspace(name=workspace_name)
    user = User(username=username, display_name=display_name,
                password_hash=_hasher.hash(password))
    db.add_all([workspace, user])
    db.flush()
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="admin"))
    audit(db, "auth.first_run_setup", workspace.id, user.id)
    db.commit()
    return user, workspace


def authenticate(db: DbSession, username: str, password: str):
    user = db.scalar(select(User).where(User.username == username))
    if user is None or user.status != "active":
        raise ApiError(401, "auth.invalid_credentials", "Invalid credentials")
    if user.failed_logins >= 10:
        raise ApiError(429, "auth.rate_limited", "Too many failed attempts")
    try:
        _hasher.verify(user.password_hash, password)
    except VerifyMismatchError:
        user.failed_logins += 1
        db.commit()
        raise ApiError(401, "auth.invalid_credentials", "Invalid credentials") from None
    user.failed_logins = 0
    member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.user_id == user.id))
    if member is None:
        raise ApiError(403, "auth.no_workspace", "User has no workspace")
    token = secrets.token_urlsafe(32)
    session = Session(
        user_id=user.id, workspace_id=member.workspace_id,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        csrf_token=secrets.token_urlsafe(32),
        expires_at=datetime.now(UTC) + timedelta(
            minutes=_session_minutes(db, member.workspace_id)))
    db.add(session)
    audit(db, "auth.login", member.workspace_id, user.id)
    db.commit()
    return user, member, session, token


def session_from_token(db: DbSession, token: str | None):
    if not token:
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    session = db.scalar(select(Session).where(Session.token_hash == digest))
    if session is None:
        return None
    expires = session.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if expires < datetime.now(UTC):
        db.delete(session)
        db.commit()
        return None
    idle_limit = _idle_minutes(db, session.workspace_id)
    last = session.last_activity_at or session.created_at
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if idle_limit and (datetime.now(UTC) - last).total_seconds() \
            > idle_limit * 60:
        db.delete(session)
        db.commit()
        return None
    session.last_activity_at = datetime.now(UTC)
    db.commit()
    user = db.get(User, session.user_id)
    if user is None or user.status != "active":
        db.delete(session)
        db.commit()
        return None
    return session


def _session_minutes(db, workspace_id) -> int:
    """Delegates to the one settings reader (REC-08); see retention."""
    from scaner.modules.admin.workspace_settings import read_settings

    value = read_settings(db, workspace_id, defaults={
        "session_minutes": settings.session_hours * 60}).get("session_minutes")
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return settings.session_hours * 60


def _idle_minutes(db, workspace_id) -> int:
    import json as _json
    row = db.scalar(select(WorkspaceSettings).where(
        WorkspaceSettings.workspace_id == workspace_id))
    if row:
        try:
            return int(_json.loads(row.settings_json).get(
                "idle_minutes", 30))
        except (ValueError, TypeError):
            pass
    return 30


def set_password(db: DbSession, user, new_password: str, *, actor: str,
                 reason: str) -> dict:
    """Set a password and invalidate everything the old one authorised.

    REC-04 carryover. A password change that leaves sessions and integration
    tokens working is not a password change: whoever the reset was meant to
    lock out keeps their access. So this ends, in one act:

    * every session the account holds, on every device;
    * every integration token, through both the explicit revocation and the
      ``password_changed_at`` cutoff, which also covers credentials this call
      never enumerated;
    * every outstanding autofill confirmation binding.

    MFA enrolment is deliberately left alone: removing the second factor
    during a password reset would turn the reset into an MFA bypass.
    """
    from datetime import UTC, datetime

    from argon2 import PasswordHasher

    from scaner.db.models import Session as SessionRow
    from scaner.modules.integration import tokens as integration_tokens

    user.password_hash = PasswordHasher().hash(new_password)
    # Set BEFORE revoking, so any token minted concurrently is also behind the
    # cutoff rather than slipping in after the sweep.
    user.password_changed_at = datetime.now(UTC)
    db.flush()

    tokens_revoked = integration_tokens.revoke_for_user(
        db, user_id=user.id, reason=reason)

    sessions = db.scalars(select(SessionRow).where(
        SessionRow.user_id == user.id)).all()
    for row in sessions:
        db.delete(row)

    audit(db, f"auth.password_changed.{reason}", None, actor, "user", user.id)
    return {"sessions_ended": len(sessions),
            "integration_tokens_revoked": tokens_revoked,
            "mfa_enrolment_preserved": True}
