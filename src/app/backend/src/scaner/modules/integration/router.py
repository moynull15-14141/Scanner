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

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core import paths
from scaner.core.errors import ApiError
from scaner.db.models import (Document, Profile, ProfileDocumentLink,
                              ProfileField)
from scaner.db.session import get_db
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.forms import field_policy
from scaner.modules.identity_access.service import audit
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


def _acl_principals(path: Path) -> list[str]:
    """Every principal with an ACE on this file, as icacls reports them.

    Read back rather than assumed. ``/inheritance:r`` is supposed to drop
    inherited entries, but a file created in a directory with an unusual
    inheritance policy, a roaming profile, or a redirected AppData can still
    end up with an entry nobody asked for -- and an inherited ACE grants the
    same access as an explicit one.
    """
    try:
        completed = subprocess.run(["icacls", str(path)],
                                   capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ["__unreadable__"]
    if completed.returncode != 0:
        return ["__unreadable__"]
    principals = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("Successfully") or \
                line.lower().startswith("processed"):
            continue
        if str(path) in line:
            line = line.replace(str(path), "").strip()
        if ":" not in line:
            continue
        principals.append(line.rsplit(":", 1)[0].strip())
    return [p for p in principals if p]


def _restrict_to_owner(path: Path) -> str:
    """Narrow a credential file to the signed-in user, or say it failed.

    ``chmod(0o600)`` is close to meaningless on Windows -- it toggles the
    read-only attribute and nothing else -- so a mode set at creation does not
    by itself keep another account on the machine out of this file. The real
    mechanism is an ACL.

    REC-06 section 3 changed what happens when the ACL cannot be established.
    REC-05 returned the outcome and let the caller report it, which meant a
    credential that stayed readable by other accounts was a line in a
    connection report. The caller now refuses to provision the credential at
    all: a warning about a readable token is not a mitigation, and the
    operator cannot act on it after the file already exists.

    Returns a status string; anything other than ``acl_owner_only`` or
    ``posix_mode_0600`` means the file is not protected.
    """
    try:
        path.chmod(0o600)
    except OSError:
        pass
    if sys.platform != "win32":
        return "posix_mode_0600"
    account = os.environ.get("USERNAME", "")
    if not account:
        return "unrestricted_no_account_name"
    try:
        completed = subprocess.run(
            ["icacls", str(path), "/inheritance:r",
             "/grant:r", f"{account}:(R,W)"],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"unrestricted_{type(exc).__name__}"
    if completed.returncode != 0:
        return "unrestricted_icacls_failed"

    # Verify, including inheritance. The grant above is what we asked for;
    # this is what the file says.
    principals = _acl_principals(path)
    if principals == ["__unreadable__"]:
        return "unrestricted_acl_unreadable"
    domain = os.environ.get("USERDOMAIN", "")
    expected = {account.lower(), (domain + "\\" + account).lower()}
    unexpected = [p for p in principals if p.lower() not in expected]
    if unexpected:
        return "unrestricted_other_principals"
    if not principals:
        return "unrestricted_no_principals"
    return "acl_owner_only"


#: The two outcomes that mean the credential file is genuinely protected.
PROTECTED = ("acl_owner_only", "posix_mode_0600")


class ConnectBody(BaseModel):
    ttl_seconds: int = tokens.DEFAULT_TTL_SECONDS
    browser: str = ""


@router.post("/session/browser", status_code=201)
def connect_browser_extension(
        body: ConnectBody, request: Request,
        db: DbSession = Depends(get_db),
        session=Depends(require_permission(tokens.ISSUE_PERMISSION))):
    """Connect browser extension: mint the token and hand it to the host.

    This is the only place the browser side gets a credential, and the point
    of it is that the browser never sees one. The token is written to a file
    in the workspace directory, which the native messaging host reads per
    request. The extension cannot read that file; it can only ask the host to
    act, and the host decides what the request is allowed to be.

    The alternative -- returning the token to the extension to keep in
    chrome.storage -- is what section 5 rules out. Extension storage is
    readable by anything that compromises the extension, survives restarts,
    and is not covered by the workspace's encryption, so a token there outlives
    both the session it was minted in and any sign of the breach.

    The raw token is deliberately NOT in the response. A caller that wanted it
    could mint its own through /token; this route exists to put a credential
    somewhere the browser cannot reach, so returning it here would defeat the
    one thing it does.
    """
    check_csrf(request, session)
    return _provision_session(
        db, session, client="browser_extension", filename="session.json",
        token_field="extension_token", ttl_seconds=body.ttl_seconds,
        label=f"browser extension{(' - ' + body.browser) if body.browser else ''}",
        audit_event="integration.browser_connected",
        reader="the native messaging host",
        note=("Written by SCANER for the native messaging host. Deleting "
              "this file disconnects the browser extension."))


def _provision_session(db, session, *, client: str, filename: str,
                       token_field: str, ttl_seconds: int, label: str,
                       audit_event: str, reader: str, note: str) -> dict:
    """Mint a scoped credential into a protected file, or provision nothing.

    Shared by the browser extension and the Windows companion, which is the
    point: section 3 requires the companion to reuse the browser's
    integration authentication, and a second copy of this would be a second
    place for the file protection to be got wrong.

    Fail-closed, per REC-06 section 3. If the file cannot be narrowed to this
    user -- including when an inherited ACE leaves another principal with
    access -- the token is revoked, the file is deleted, and the caller is
    told why. A credential on disk that other accounts can read is not
    improved by mentioning it in a status field.
    """
    raw, record = tokens.issue(
        db, workspace_id=session.workspace_id, user_id=session.user_id,
        client=client,
        scopes=["autofill:discover", "autofill:preview", "autofill:confirm"],
        ttl_seconds=ttl_seconds, label=label, session_id=session.id)

    target = Path(paths.resolve_data_dir()) / filename
    payload = {
        token_field: raw,
        "token_id": record.id,
        "base_url": f"http://127.0.0.1:{os.environ.get('SCANER_PORT', '8765')}",
        "client": client,
        "scopes": record.scopes.split(","),
        "issued_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": record.expires_at.isoformat(),
        "note": note,
    }

    # Write beside the target and replace it, so a reader never sees a
    # half-written file and an interrupted write cannot leave the previous
    # token readable alongside a broken one.
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.partial")
    try:
        handle = os.open(str(temporary),
                         os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
        os.replace(temporary, target)
        protection = _restrict_to_owner(target)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        tokens.revoke_record(db, record)
        db.commit()
        raise ApiError(500, "integration.session_not_written",
                       f"The {client} session file could not be written. The "
                       "client cannot connect until it is.",
                       detail=f"error={type(exc).__name__}") from None

    if protection not in PROTECTED:
        # Refuse rather than warn. Order matters: delete the file first so the
        # credential is off disk even if the revocation write fails.
        target.unlink(missing_ok=True)
        tokens.revoke_record(db, record)
        audit(db, "integration.session_refused_unprotected",
              session.workspace_id, session.user_id, "integration_token",
              record.id)
        db.commit()
        raise ApiError(
            500, "integration.session_not_protected",
            "SCANER could not restrict the credential file to your Windows "
            "account, so no credential was provisioned. Nothing was written "
            "and the token has been revoked.",
            detail=f"file_protection={protection}")

    audit(db, audit_event, session.workspace_id, session.user_id,
          "integration_token", record.id)
    db.commit()

    return {
        "connected": True,
        "token_id": record.id,
        "client": client,
        "scopes": payload["scopes"],
        "expires_at": payload["expires_at"],
        "session_file": str(target),
        "file_protection": protection,
        "note": (f"The token was written for {reader}. It is not returned "
                 "here."),
    }


@router.post("/session/companion", status_code=201)
def connect_desktop_companion(
        body: ConnectBody, request: Request,
        db: DbSession = Depends(get_db),
        session=Depends(require_permission(tokens.ISSUE_PERMISSION))):
    """Connect desktop companion: the same mechanism as the browser's.

    Deliberately the same call, the same scopes and the same protected-file
    rule -- section 6 says reuse the scoped integration authentication, and
    the companion inserting into arbitrary Windows applications is not a
    reason to give it a broader credential than the browser gets.
    """
    check_csrf(request, session)
    return _provision_session(
        db, session, client="desktop_companion",
        filename="companion-session.json", token_field="companion_token",
        ttl_seconds=body.ttl_seconds,
        label="windows desktop companion",
        audit_event="integration.companion_connected",
        reader="the Windows desktop companion",
        note=("Written by SCANER for the Windows desktop companion. Deleting "
              "this file disconnects it."))


@router.post("/session/companion/disconnect")
def disconnect_desktop_companion(
        request: Request, db: DbSession = Depends(get_db),
        session=Depends(require_permission(tokens.ISSUE_PERMISSION))):
    """Revoke the companion credential and remove its file, in that order."""
    check_csrf(request, session)
    revoked = tokens.revoke(db, workspace_id=session.workspace_id,
                            user_id=session.user_id,
                            client="desktop_companion")
    target = Path(paths.resolve_data_dir()) / "companion-session.json"
    existed = target.exists()
    target.unlink(missing_ok=True)
    audit(db, "integration.companion_disconnected", session.workspace_id,
          session.user_id, "integration_token", "")
    db.commit()
    return {"disconnected": True, "tokens_revoked": revoked,
            "session_file_removed": existed}


@router.post("/session/browser/disconnect")
def disconnect_browser_extension(
        request: Request, db: DbSession = Depends(get_db),
        session=Depends(require_permission(tokens.ISSUE_PERMISSION))):
    """Disconnect: revoke the credential and remove the file.

    Both, in that order. Removing the file alone would leave a live token that
    a copy of the file could still use; revoking alone would leave the host
    presenting a credential that is refused, which reads to the operator as a
    broken installation rather than a disconnected one.
    """
    check_csrf(request, session)
    revoked = tokens.revoke(db, user_id=session.user_id,
                            workspace_id=session.workspace_id,
                            client="browser_extension")
    target = Path(paths.resolve_data_dir()) / "session.json"
    existed = target.exists()
    try:
        target.unlink(missing_ok=True)
    except OSError as exc:
        raise ApiError(500, "integration.session_not_removed",
                       "The credential was revoked but its file could not be "
                       "removed. Delete it manually.",
                       detail={"session_file": str(target),
                               "error": type(exc).__name__}) from None
    audit(db, "integration.browser_disconnected", session.workspace_id,
          session.user_id, "integration_token", "browser_extension")
    db.commit()
    return {"connected": False, "tokens_revoked": revoked,
            "session_file_removed": existed}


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
        proposed=result["proposed"], provenance=result["provenance"],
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


@router.get("/profiles/{profile_id}/fields")
def discover_fields(profile_id: str, db: DbSession = Depends(get_db),
                    token=Depends(integration_client("autofill:discover"))):
    """What this profile could fill, and where each value came from.

    Discovery discloses *which* fields exist, whether each is eligible, why it
    is not, and which document instance it came from. It never discloses a
    value: those are released only by preview-then-confirm. A client needs the
    shape of the profile to let someone choose a person, a document instance
    and individual fields (REC-05 sections 3 and 4); it does not need the data
    to do that, and section 5 forbids exposing the whole profile.

    So every field here carries metadata and provenance and no value, not even
    a truncated or masked one -- a masked date of birth is still a disclosure,
    and a length is still a disclosure.
    """
    from scaner.modules.profiles.router import _readiness

    profile = db.get(Profile, profile_id)
    if profile is None or profile.workspace_id != token.workspace_id:
        raise ApiError(404, "profiles.not_found", "Profile not found")

    readiness = {f["field_id"]: f for f in _readiness(db, profile)["fields"]}
    links = {link.id: link for link in db.scalars(select(ProfileDocumentLink)
             .where(ProfileDocumentLink.profile_id == profile.id)).all()}
    titles = {}
    for link in links.values():
        document = db.get(Document, link.document_id)
        # The title is operator-authored and names the evidence ("Passport
        # 2024"). It is what makes a document instance choosable. If the
        # document is not readable under this workspace, say so rather than
        # inventing a label.
        titles[link.id] = (document.title if document is not None
                           and document.workspace_id == token.workspace_id
                           else "")

    fields = []
    for field in db.scalars(select(ProfileField).where(
            ProfileField.profile_id == profile.id)).all():
        state = readiness.get(field.id, {})
        link = links.get(field.link_id) if field.link_id else None
        policy = field_policy.classify(field.field_key)
        fields.append({
            "field_key": field.field_key,
            "scope": field.scope,
            "eligible": bool(state.get("eligible")),
            "reasons": state.get("reasons", []),
            "human_verified": bool(field.human_verified),
            "status": field.status,
            # Provenance, so a client can show WHERE a value came from
            # before anyone agrees to fill it.
            "document_instance": ({
                "link_id": link.id,
                "document_title": titles.get(link.id, ""),
                "document_type": link.document_type,
                "role": link.role,
                "is_current": bool(link.is_current),
                "status": link.status,
            } if link is not None else None),
            # A profile field whose own key is a blocked category must never
            # be offered as a fill source, however verified it is. consent_given
            # is the case F-SEC-007 was registered for.
            "policy_blocked": policy is not None,
            "policy_category": policy[0] if policy else None,
        })

    return {"profile_id": profile.id, "display_name": profile.display_name,
            "profile_version": profile.version, "status": profile.status,
            "fields": fields,
            "document_instances": [{
                "link_id": link.id,
                "document_title": titles.get(link.id, ""),
                "document_type": link.document_type,
                "role": link.role,
                "is_current": bool(link.is_current),
                "status": link.status,
            } for link in links.values()],
            "note": "Field metadata and provenance only; no values are "
                    "disclosed by discovery."}


class InvalidateBody(BaseModel):
    nonce: str


@router.post("/autofill/invalidate")
def autofill_invalidate(body: InvalidateBody, db: DbSession = Depends(get_db),
                        token=Depends(integration_client("autofill:preview"))):
    """Discard a preview now, rather than waiting for it to expire.

    A preview holds decrypted values for up to PENDING_TTL_SECONDS. When the
    page navigates, the form changes or the extension loses confidence in what
    it previewed, that window should close immediately instead of being left
    to a timer -- section 5 requires previews to be invalidated on navigation
    and DOM change, and "it expires in two minutes" is not invalidation.

    Idempotent, and deliberately silent about whether the nonce existed: a
    client that can ask "was this a real preview?" can enumerate them.
    """
    return {"invalidated": contract.invalidate_pending(
        db, nonce=body.nonce, workspace_id=token.workspace_id,
        user_id=token.user_id)}


@router.get("/policy")
def autofill_policy(token=Depends(integration_client("autofill:discover"))):
    """The field policy, so a client can explain a refusal without guessing.

    The patterns themselves are published, not just the category names. A
    browser extension has to mark a password or consent field in its own list
    the moment it detects one, before any round trip -- and the only ways to do
    that are to ship a second copy of the rule or to be told the rule. A second
    copy drifts: REC-03 registered F-SEC-007 because one copy of this rule
    missed "consent" entirely, and the extension's content script still
    carries its own narrower regex today.

    So the client is handed the same expressions the server enforces. The
    client's check stays advisory -- every proposal is re-checked here, and
    ``propose`` refuses a blocked target before it looks up a value -- but
    advisory and identical beats advisory and divergent. The syntax used by
    these patterns (inline lookahead and lookbehind, case-insensitive flag) is
    valid in both Python and JavaScript; keep it that way.
    """
    from scaner.modules.forms import field_policy
    return {
        "blocked_categories": [
            {"category": c, "explanation": why}
            for c, _, why in field_policy.CATEGORIES],
        "blocked_patterns": [
            {"category": c, "pattern": p.pattern, "flags": "i",
             "explanation": why}
            for c, p, why in field_policy.CATEGORIES],
        "blocked_field_types": sorted(field_policy.BLOCKED_FIELD_TYPES),
        "policy_version": "rec05",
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
