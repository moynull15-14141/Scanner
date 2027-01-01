from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import User, Workspace, WorkspaceMember
from scaner.db.session import get_db
from scaner.modules.identity_access import mfa, service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
COOKIE = "scaner_session"


class SetupBody(BaseModel):
    username: str
    display_name: str
    password: str
    workspace_name: str = "Professional Workspace"


class LoginBody(BaseModel):
    username: str
    password: str


class UnlockBody(BaseModel):
    password: str


def current_session(request: Request, db: DbSession = Depends(get_db)):
    session = service.session_from_token(db, request.cookies.get(COOKIE))
    if session is None:
        raise ApiError(401, "auth.unauthenticated", "Authentication required")
    return session


def require_permission(permission: str):
    def dep(request: Request, db: DbSession = Depends(get_db),
            session=Depends(current_session)):
        if session.locked:
            raise ApiError(423, "auth.locked", "Session is locked")
        # A session that has not satisfied the second factor is authenticated
        # but authorised for nothing except completing MFA (F-SEC-003).
        if not getattr(session, "mfa_satisfied", True):
            raise ApiError(401, "auth.mfa_required",
                           "Multi-factor authentication is required for this "
                           "session")
        member = db.scalar(select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == session.workspace_id,
            WorkspaceMember.user_id == session.user_id))
        if member is None or not service.has_permission(member.role, permission):
            raise ApiError(403, "auth.forbidden", "Permission denied")
        request.state.role = member.role
        return session
    return dep


def check_csrf(request: Request, session) -> None:
    if request.headers.get("x-csrf-token") != session.csrf_token:
        raise ApiError(403, "auth.csrf_failed", "CSRF token missing or invalid")


@router.get("/setup-status")
def setup_status(db: DbSession = Depends(get_db)):
    return {"needs_setup": service.needs_setup(db)}


@router.post("/setup", status_code=201)
def setup(body: SetupBody, db: DbSession = Depends(get_db)):
    user, workspace = service.first_run_setup(
        db, body.username, body.display_name, body.password, body.workspace_name)
    return {"user_id": user.id, "workspace_id": workspace.id, "role": "admin"}


@router.post("/login")
def login(body: LoginBody, response: Response, db: DbSession = Depends(get_db)):
    user, member, session, token = service.authenticate(db, body.username, body.password)
    # When a second factor is enrolled the session starts unsatisfied: the
    # password alone authorises nothing beyond completing MFA.
    outstanding = mfa.is_enabled(db, user.id)
    session.mfa_satisfied = not outstanding
    db.commit()
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                        path="/", max_age=12 * 3600)
    return {"user": {"id": user.id, "username": user.username,
                     "display_name": user.display_name},
            "workspace_id": member.workspace_id, "role": member.role,
            "csrf_token": session.csrf_token,
            "mfa_required": outstanding}


@router.get("/me")
def me(db: DbSession = Depends(get_db), session=Depends(current_session)):
    user = db.get(User, session.user_id)
    workspace = db.get(Workspace, session.workspace_id)
    member = db.scalar(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == session.workspace_id,
        WorkspaceMember.user_id == session.user_id))
    return {"user": {"id": user.id, "username": user.username,
                     "display_name": user.display_name},
            "workspace": {"id": workspace.id, "name": workspace.name},
            "role": member.role if member else None, "locked": session.locked,
            # REC-08 Phase M: the session gate in require_permission() refuses
            # every workspace call until the second factor is satisfied, but
            # nothing told the interface so. A signed-in operator with MFA
            # enrolled therefore saw a complete application in which every
            # action failed with auth.mfa_required and no field existed to
            # enter a code (F-MFA-001). Reporting the pending factor here is
            # what lets the interface ask for it.
            "mfa_required": not getattr(session, "mfa_satisfied", True),
            "csrf_token": session.csrf_token}


@router.post("/logout")
def logout(request: Request, response: Response, db: DbSession = Depends(get_db),
           session=Depends(current_session)):
    check_csrf(request, session)
    service.audit(db, "auth.logout", session.workspace_id, session.user_id)
    # REC-04 carryover: signing out must end every credential this sign-in
    # handed out, not only the browser cookie. Deleting the session alone
    # already breaks the binding in tokens.authenticate(); revoking explicitly
    # as well records WHY in the audit trail and burns any outstanding
    # autofill confirmation, so a signed-out device leaves nothing usable.
    from scaner.modules.integration import tokens as integration_tokens
    revoked = integration_tokens.revoke_for_user(
        db, user_id=session.user_id, workspace_id=session.workspace_id,
        session_id=session.id, reason="logout")
    db.delete(session)
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True, "integration_tokens_revoked": revoked}


@router.post("/lock")
def lock(request: Request, db: DbSession = Depends(get_db),
         session=Depends(current_session)):
    check_csrf(request, session)
    session.locked = True
    service.audit(db, "auth.lock", session.workspace_id, session.user_id)
    db.commit()
    return {"locked": True}


@router.post("/unlock")
def unlock(body: UnlockBody, request: Request, db: DbSession = Depends(get_db),
           session=Depends(current_session)):
    check_csrf(request, session)
    user = db.get(User, session.user_id)
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError
    try:
        PasswordHasher().verify(user.password_hash, body.password)
    except VerifyMismatchError:
        raise ApiError(401, "auth.invalid_credentials", "Invalid credentials") from None
    session.locked = False
    service.audit(db, "auth.unlock", session.workspace_id, session.user_id)
    db.commit()
    return {"locked": False}


class PasswordChangeBody(BaseModel):
    current_password: str
    new_password: str


@router.post("/password")
def change_password(body: PasswordChangeBody, request: Request,
                    response: Response, db: DbSession = Depends(get_db),
                    session=Depends(current_session)):
    """Change the signed-in user's own password.

    Added in REC-04: the entry gate requires integration tokens to be revoked
    after a password reset, and no reset existed to revoke them after. A
    password change ends every session and every credential the account
    holds -- including this one, so the caller is signed out.
    """
    check_csrf(request, session)
    if len(body.new_password) < 12:
        raise ApiError(422, "auth.weak_password",
                       "Password must be at least 12 characters")
    user = db.get(User, session.user_id)
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError
    hasher = PasswordHasher()
    try:
        hasher.verify(user.password_hash, body.current_password)
    except VerifyMismatchError:
        raise ApiError(401, "auth.invalid_credentials",
                       "Current password is incorrect") from None
    changed = service.set_password(db, user, body.new_password,
                                   actor=session.user_id, reason="self_change")
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True, "signed_out": True, **changed}


# --- Multi-factor authentication (F-SEC-003) ------------------------------
# These endpoints depend on ``current_session`` rather than
# ``require_permission`` precisely because a session awaiting its second
# factor must still be able to complete it.

class MfaCodeBody(BaseModel):
    code: str


@router.get("/mfa/status")
def mfa_status(db: DbSession = Depends(get_db), session=Depends(current_session)):
    state = mfa.status(db, session.user_id)
    state["session_satisfied"] = getattr(session, "mfa_satisfied", True)
    return state


@router.post("/mfa/enroll")
def mfa_enroll(request: Request, db: DbSession = Depends(get_db),
               session=Depends(current_session)):
    """Begin enrolment. The secret is shown once and is not yet active."""
    check_csrf(request, session)
    if not getattr(session, "mfa_satisfied", True):
        raise ApiError(409, "mfa.verification_pending",
                       "Complete the pending verification first")
    user = db.get(User, session.user_id)
    return mfa.begin_enrollment(db, user_id=session.user_id,
                                username=user.username,
                                workspace_id=session.workspace_id)


@router.post("/mfa/confirm")
def mfa_confirm(body: MfaCodeBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(current_session)):
    """Activate the factor by proving a generated code."""
    check_csrf(request, session)
    return mfa.confirm_enrollment(db, user_id=session.user_id, code=body.code,
                                  workspace_id=session.workspace_id)


@router.post("/mfa/verify")
def mfa_verify(body: MfaCodeBody, request: Request,
               db: DbSession = Depends(get_db),
               session=Depends(current_session)):
    """Satisfy the second factor for this session."""
    check_csrf(request, session)
    result = mfa.verify(db, user_id=session.user_id, code=body.code,
                        workspace_id=session.workspace_id)
    session.mfa_satisfied = True
    db.commit()
    return {**result, "session_satisfied": True}


class MfaResetBody(BaseModel):
    user_id: str


@router.post("/mfa/reset")
def mfa_reset(body: MfaResetBody, request: Request,
              db: DbSession = Depends(get_db),
              session=Depends(require_permission("*"))):
    """Administrator reset of another account's second factor."""
    check_csrf(request, session)
    member = db.scalar(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == session.workspace_id,
        WorkspaceMember.user_id == session.user_id))
    if member is None or member.role != "admin":
        raise ApiError(403, "admin.required", "Administrator role required")
    return mfa.reset(db, user_id=body.user_id, actor_id=session.user_id,
                     workspace_id=session.workspace_id)
