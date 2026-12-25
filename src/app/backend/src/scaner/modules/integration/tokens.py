"""Scoped, persistent, revocable credentials for integration clients.

Resolves F-SEC-001 and F-SEC-004, and provides the authentication path that
F-BRW-001 needs.

F-SEC-001 -- ``_check_bearer`` began with::

    header = request.headers.get("authorization", "")
    if not header:
        return

With no header it returned, so the scope check never ran and any
cookie-authenticated session could drive the extension endpoints with no token
at all. It failed **open**. :func:`authenticate` has no such path: absent,
malformed, unknown, expired, revoked and out-of-scope all raise.

F-SEC-004 -- tokens lived in a module-level dict, so a restart silently
invalidated every one of them, revocation could not be audited, and ``revoke``
did not require a token. They are now rows: issuance, expiry, use and
revocation survive a restart and are auditable.

Only the SHA-256 of a token is stored. The raw value is returned exactly once,
at issuance, and is never written to the database, to an audit record or to a
log.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from scaner.core.errors import ApiError
from scaner.db.models import IntegrationToken, WorkspaceMember
from scaner.modules.identity_access.service import audit, has_permission

#: Clients allowed to hold a credential, and the scopes each may request.
CLIENTS = {
    "browser_extension": {"autofill:discover", "autofill:preview",
                          "autofill:confirm"},
    "native_host": {"autofill:discover", "autofill:preview",
                    "autofill:confirm"},
    "desktop_companion": {"autofill:discover", "autofill:preview",
                          "autofill:confirm"},
    "quick_insert": {"autofill:discover", "autofill:preview",
                     "autofill:confirm"},
}

ALL_SCOPES = sorted({s for scopes in CLIENTS.values() for s in scopes})

DEFAULT_TTL_SECONDS = 3600
MAX_TTL_SECONDS = 24 * 3600

#: Permission a session must hold to mint an integration credential. Issuing a
#: credential that can read verified identity values is itself a privileged
#: act, so it is gated at least as tightly as the operations it enables.
ISSUE_PERMISSION = "documents.write"


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _aware(value):
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def issue(db, *, workspace_id: str, user_id: str, client: str,
          scopes: list[str] | None = None, ttl_seconds: int = DEFAULT_TTL_SECONDS,
          label: str = "") -> tuple[str, IntegrationToken]:
    """Mint a credential. Returns ``(raw_token, record)``.

    The raw token is the only copy; it is not recoverable afterwards.
    """
    if client not in CLIENTS:
        raise ApiError(422, "integration.unknown_client",
                       f"Unknown integration client: {client}")
    allowed = CLIENTS[client]
    requested = set(scopes or sorted(allowed))
    invalid = requested - allowed
    if invalid:
        raise ApiError(422, "integration.invalid_scope",
                       f"Scopes not permitted for {client}: {sorted(invalid)}")
    if not requested:
        raise ApiError(422, "integration.invalid_scope",
                       "At least one scope is required")
    ttl = max(60, min(int(ttl_seconds), MAX_TTL_SECONDS))

    raw = secrets.token_urlsafe(32)
    record = IntegrationToken(
        workspace_id=workspace_id, user_id=user_id, client=client,
        token_hash=_hash(raw), scopes=",".join(sorted(requested)),
        label=label[:120],
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl))
    db.add(record)
    db.flush()
    # The audit record names the credential; it never carries the secret.
    audit(db, "integration.token_issued", workspace_id, user_id,
          "integration_token", record.id)
    db.commit()
    return raw, record


def authenticate(db, raw_token: str | None, required_scope: str
                 ) -> IntegrationToken:
    """Authenticate a client credential. Fails closed at every step."""
    if not raw_token:
        raise ApiError(401, "integration.token_required",
                       "An integration token is required")
    record = db.scalar(select(IntegrationToken).where(
        IntegrationToken.token_hash == _hash(raw_token)))
    if record is None:
        raise ApiError(401, "integration.token_invalid",
                       "Integration token is not recognised")
    if record.revoked_at is not None:
        raise ApiError(401, "integration.token_revoked",
                       "Integration token has been revoked")
    if _aware(record.expires_at) <= datetime.now(UTC):
        raise ApiError(401, "integration.token_expired",
                       "Integration token has expired")
    if required_scope not in record.scopes.split(","):
        raise ApiError(403, "integration.scope_denied",
                       f"Token lacks the required scope: {required_scope}")

    # The underlying account must still be entitled. A credential must not
    # outlive the permission that justified it: deactivation, demotion and
    # removal from the workspace all take effect immediately.
    member = db.scalar(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == record.workspace_id,
        WorkspaceMember.user_id == record.user_id))
    if member is None:
        raise ApiError(403, "integration.membership_revoked",
                       "The account behind this token is no longer a member "
                       "of the workspace")
    needed = {"autofill:discover": "profiles.read",
              "autofill:preview": "autofill.preview",
              "autofill:confirm": "documents.write"}.get(required_scope,
                                                         "documents.read")
    if not has_permission(member.role, needed):
        raise ApiError(403, "integration.permission_revoked",
                       "The account behind this token no longer holds the "
                       "required permission")

    from scaner.db.models import User
    user = db.get(User, record.user_id)
    if user is None or user.status != "active":
        raise ApiError(403, "integration.account_inactive",
                       "The account behind this token is not active")

    record.last_used_at = datetime.now(UTC)
    db.commit()
    return record


def revoke(db, *, user_id: str, workspace_id: str, token_id: str | None = None,
           client: str | None = None, raw_token: str | None = None) -> int:
    """Revoke credentials, recording what was revoked.

    Revocation is immediate and auditable, unlike the previous in-memory
    ``del`` which left no trace.
    """
    query = select(IntegrationToken).where(
        IntegrationToken.workspace_id == workspace_id,
        IntegrationToken.revoked_at.is_(None))
    if raw_token:
        query = query.where(IntegrationToken.token_hash == _hash(raw_token))
    else:
        query = query.where(IntegrationToken.user_id == user_id)
        if token_id:
            query = query.where(IntegrationToken.id == token_id)
        if client:
            query = query.where(IntegrationToken.client == client)

    now = datetime.now(UTC)
    revoked = 0
    for record in db.scalars(query).all():
        record.revoked_at = now
        audit(db, "integration.token_revoked", workspace_id, user_id,
              "integration_token", record.id)
        revoked += 1
    db.commit()
    return revoked


def describe(db, *, workspace_id: str, user_id: str) -> list[dict]:
    """List a user's credentials without disclosing any secret."""
    now = datetime.now(UTC)
    rows = db.scalars(select(IntegrationToken).where(
        IntegrationToken.workspace_id == workspace_id,
        IntegrationToken.user_id == user_id)
        .order_by(IntegrationToken.created_at.desc())).all()
    out = []
    for r in rows:
        expired = _aware(r.expires_at) <= now
        out.append({
            "id": r.id, "client": r.client, "label": r.label,
            "scopes": r.scopes.split(",") if r.scopes else [],
            "issued_at": r.created_at.isoformat() if r.created_at else "",
            "expires_at": r.expires_at.isoformat() if r.expires_at else "",
            "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
            "revoked": r.revoked_at is not None,
            "state": ("revoked" if r.revoked_at is not None
                      else "expired" if expired else "active"),
        })
    return out


def purge_expired(db) -> int:
    """Delete credentials long past expiry. Returns how many were removed."""
    cutoff = datetime.now(UTC) - timedelta(days=30)
    rows = [r for r in db.scalars(select(IntegrationToken)).all()
            if _aware(r.expires_at) < cutoff]
    for record in rows:
        db.delete(record)
    if rows:
        db.commit()
    return len(rows)
