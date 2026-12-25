"""Integration endpoints: the one boundary every autofill consumer uses.

Authentication has two distinct modes, deliberately kept apart.

**Cookie session + CSRF** -- for the web UI. Unchanged. ``check_csrf`` still
applies to every state-changing request made with the session cookie, because
a cookie is an *ambient* credential the browser attaches automatically, which
is exactly what CSRF exploits.

**Bearer token, no cookie** -- for the browser extension, native messaging
host, desktop companion and Quick Insert. This is the path F-BRW-001 needs:
``scaner_host.py`` sends neither a session cookie nor an ``x-csrf-token``
header, so every call it made returned 401 or 403.

A Bearer token is **not** ambient: a hostile page cannot make the browser
attach it. CSRF protection is therefore not meaningful on this path and its
absence is not a weakening -- but note what is *not* done here: CSRF is not
disabled globally, and these endpoints do not accept the session cookie as an
alternative. A request on this path authenticates with a token or it fails.
That is what makes it fail closed (F-SEC-001).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import Profile
from scaner.db.session import get_db
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.integration import contract, tokens

router = APIRouter(prefix="/api/v1/integration", tags=["integration"])


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if not header:
        return None
    if not header.lower().startswith("bearer "):
        raise ApiError(401, "integration.token_malformed",
                       "Authorization header must be 'Bearer <token>'")
    return header[7:].strip() or None


def integration_client(scope: str):
    """Dependency authenticating a token-only integration request."""
    def dep(request: Request, db: DbSession = Depends(get_db)):
        record = tokens.authenticate(db, _bearer(request), scope)
        request.state.integration_client = record.client
        return record
    return dep


# --------------------------------------------------------------------------
# Credential management (web session, CSRF-protected)
# --------------------------------------------------------------------------

class IssueBody(BaseModel):
    client: str
    scopes: list[str] | None = None
    ttl_seconds: int = tokens.DEFAULT_TTL_SECONDS
    label: str = ""


@router.post("/token", status_code=201)
def issue_token(body: IssueBody, request: Request,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission(tokens.ISSUE_PERMISSION))):
    """Mint an integration credential. The raw token is returned once."""
    check_csrf(request, session)
    raw, record = tokens.issue(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        client=body.client, scopes=body.scopes,
        ttl_seconds=body.ttl_seconds, label=body.label,
        # Bound to this sign-in: logout and lock invalidate it.
        session_id=session.id)
    return {"token": raw, "token_id": record.id, "client": record.client,
            "scopes": record.scopes.split(","),
            "expires_at": record.expires_at.isoformat(),
            "note": "Store this value now; it is not recoverable."}


@router.get("/tokens")
def list_tokens(db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.read"))):
    return {"tokens": tokens.describe(db, workspace_id=session.workspace_id,
                                      user_id=session.user_id)}


class RevokeBody(BaseModel):
    token_id: str | None = None
    client: str | None = None


@router.post("/token/revoke")
def revoke_token(body: RevokeBody, request: Request,
                 db: DbSession = Depends(get_db),
                 session=Depends(require_permission(tokens.ISSUE_PERMISSION))):
    check_csrf(request, session)
    count = tokens.revoke(db, user_id=session.user_id,
                          workspace_id=session.workspace_id,
                          token_id=body.token_id, client=body.client)
    return {"revoked": count}


# --------------------------------------------------------------------------
# Autofill contract (token only, no cookie)
# --------------------------------------------------------------------------

@router.get("/profiles")
def discover_profiles(db: DbSession = Depends(get_db),
                      token=Depends(integration_client("autofill:discover"))):
    """Profiles a client may offer, with no identity values disclosed."""
    rows = db.scalars(select(Profile).where(
        Profile.workspace_id == token.workspace_id,
        Profile.status == "active")).all()
    return {"profiles": [{"id": p.id, "display_name": p.display_name,
                          "version": p.version} for p in rows],
            "client": token.client}


class PreviewBody(BaseModel):
    profile_id: str
    mappings: list[dict]
    target_kind: str = "browser_dom"
    context: dict = {}


@router.post("/autofill/preview")
def autofill_preview(body: PreviewBody, db: DbSession = Depends(get_db),
                     token=Depends(integration_client("autofill:preview"))):
    """Propose values for a target. Nothing is filled and nothing is committed."""
    profile = db.get(Profile, body.profile_id)
    if profile is None or profile.workspace_id != token.workspace_id:
        raise ApiError(404, "profiles.not_found", "Profile not found")

    result = contract.propose(db, profile=profile, mappings=body.mappings,
                              target_kind=body.target_kind,
                              context=body.context)
    nonce = contract.create_pending(
        db, workspace_id=token.workspace_id, user_id=token.user_id,
        client=token.client, profile_id=profile.id,
        target_kind=body.target_kind, binding=result["binding"],
        proposed=result["proposed"],
        context={"mappings": body.mappings, "target_kind": body.target_kind,
                 "context": body.context})
    return {**result, "nonce": nonce,
            "expires_in_seconds": contract.PENDING_TTL_SECONDS}


class ConfirmBody(BaseModel):
    profile_id: str
    nonce: str
    binding: str


@router.post("/autofill/confirm")
def autofill_confirm(body: ConfirmBody, db: DbSession = Depends(get_db),
                     token=Depends(integration_client("autofill:confirm"))):
    """Consume a single-use preview and release the approved values."""
    profile = db.get(Profile, body.profile_id)
    if profile is None or profile.workspace_id != token.workspace_id:
        raise ApiError(404, "profiles.not_found", "Profile not found")
    return contract.confirm(
        db, nonce=body.nonce, binding=body.binding,
        workspace_id=token.workspace_id, user_id=token.user_id,
        client=token.client, profile=profile)


@router.get("/policy")
def autofill_policy(token=Depends(integration_client("autofill:discover"))):
    """The field policy, so a client can explain a refusal without guessing."""
    from scaner.modules.forms import field_policy
    return {
        "blocked_categories": [
            {"category": c, "explanation": why}
            for c, _, why in field_policy.CATEGORIES],
        "allowed_interactive_types": sorted(
            field_policy.ALLOWED_INTERACTIVE_TYPES),
        "rules": [
            "Values must be human-verified and rated eligible by the shared "
            "readiness service.",
            "Credentials, one-time codes, CAPTCHAs, signatures and legal "
            "acceptances are never filled.",
            "Previews are single-use and re-validated at confirmation.",
            "SCANER never submits a form and never marks a field verified as "
            "a side effect of filling.",
        ],
    }
