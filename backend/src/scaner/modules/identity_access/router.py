from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import User, Workspace, WorkspaceMember
from scaner.db.session import get_db
from scaner.modules.identity_access import service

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
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                        path="/", max_age=12 * 3600)
    return {"user": {"id": user.id, "username": user.username,
                     "display_name": user.display_name},
            "workspace_id": member.workspace_id, "role": member.role,
            "csrf_token": session.csrf_token}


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
            "csrf_token": session.csrf_token}


@router.post("/logout")
def logout(request: Request, response: Response, db: DbSession = Depends(get_db),
           session=Depends(current_session)):
    check_csrf(request, session)
    service.audit(db, "auth.logout", session.workspace_id, session.user_id)
    db.delete(session)
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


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
