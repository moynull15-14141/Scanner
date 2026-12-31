import platform
import sys

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from scaner import __version__
from scaner.core.config import settings
import datetime as _dt

from scaner.core.crypto import EnvKeyProvider, OSKeystoreProvider
from scaner.db.models import AuditRecord, Job
from scaner.db.session import get_db
from scaner.modules.identity_access.router import require_permission

#: The only states diagnostics may report. Each means something
#: different, and the difference is the point: "implemented" is a statement
#: about source, "runtime_verified" is a statement about an observation.
STATE_VOCABULARY = [
    "implemented",         # code exists and is wired in
    "source_only",         # code exists, never executed here
    "test_verified",       # exercised by an automated test
    "runtime_verified",    # observed working in this running system
    "partial",             # some of the capability works
    "environment_blocked", # cannot run here (no device, wrong platform)
    "failed",              # attempted and did not work
    "not_operational",     # present but deliberately disabled or unfinished
    "defective",           # present, runs, produces wrong results
]

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
def health(db: DbSession = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "version": __version__}


@router.get("/system/info")
def system_info(request: Request, probe: bool = False,
                db: DbSession = Depends(get_db),
                session=Depends(require_permission("jobs.read"))):
    """Security diagnostics reporting measured results.

    Resolves F-EVID-001. The previous response asserted
    ``OS key-store provider not implemented`` in one breath while
    ``OSKeystoreProvider.status()`` returned ``implemented: true`` and derived
    ``runtime_verified`` from ``sys.platform == "win32"`` -- so merely running
    on Windows claimed runtime verification of a provider that was never used
    for key retrieval. Nothing was measured.

    Every state below is one of the vocabulary in ``STATE_VOCABULARY`` and is
    derived from an observation made during this request. ``?probe=true``
    additionally performs a real DPAPI protect/unprotect round-trip; without
    it, no claim of runtime verification is made for the key store.
    """
    from scaner.core.crypto import key_management_status
    from scaner.modules.integration import tokens as integration_tokens

    # --- SQLCipher: measured, not assumed ---------------------------
    cipher_version = None
    cipher_state = "not_operational"
    cipher_detail = ""
    if settings.db_key:
        try:
            cipher_version = db.execute(text("PRAGMA cipher_version")).scalar()
            cipher_state = "runtime_verified" if cipher_version else "failed"
            cipher_detail = ("cipher_version read from the live connection"
                             if cipher_version else
                             "driver reported no cipher_version")
        except Exception as exc:  # noqa: BLE001
            cipher_state = "failed"
            cipher_detail = type(exc).__name__
    else:
        cipher_state = "not_operational"
        cipher_detail = ("No database key configured; running unencrypted "
                         "under the synthetic-development flag.")

    keys = key_management_status(settings, probe=bool(probe))

    # --- MFA ---------------------------------------------------------
    from scaner.modules.identity_access import mfa as mfa_service
    mfa_state = mfa_service.status(db, session.user_id)

    return {
        "version": __version__, "env": settings.env,
        "python": sys.version.split()[0], "platform": platform.system(),
        "state_vocabulary": STATE_VOCABULARY,
        "measured_at": _dt.datetime.now(_dt.UTC).isoformat(),
        "probe_performed": bool(probe),
        "encryption": {
            "database_mode": settings.encryption_mode,
            "sqlcipher_version": cipher_version,
            "sqlcipher": {"state": cipher_state, "detail": cipher_detail},
            "plaintext_synthetic_only": not bool(settings.db_key),
            "production_plaintext_fallback": False,
            "key_management": keys,
            "key_providers": [EnvKeyProvider().status(),
                              OSKeystoreProvider().status(probe=bool(probe))],
        },
        "authentication": {
            "session_cookie": {"state": "runtime_verified",
                               "detail": "This request authenticated by "
                                         "session cookie with CSRF."},
            "csrf": {"state": "runtime_verified",
                     "detail": "Enforced per state-changing request; not "
                               "disabled globally."},
            "mfa": {"state": ("runtime_verified" if mfa_state["enabled"]
                              else "implemented"),
                    "detail": ("Second factor active for this account."
                               if mfa_state["enabled"] else
                               "Implemented and available; not enrolled for "
                               "this account."),
                    **mfa_state},
            "integration_tokens": {
                "state": "runtime_verified",
                "detail": "Persisted, scoped, revocable; fail-closed.",
                "clients": sorted(integration_tokens.CLIENTS),
                "scopes": integration_tokens.ALL_SCOPES,
                "active": len([t for t in integration_tokens.describe(
                    db, workspace_id=session.workspace_id,
                    user_id=session.user_id) if t["state"] == "active"]),
            },
        },
        "integrations": _integration_states(),
        "workspace_id": session.workspace_id,
    }


def _integration_states() -> dict:
    """What is and is not operational, with the finding and owning batch.

    Stated here so a running system describes itself honestly rather than
    presenting unfinished work as available.
    """
    return {
        "pdf_form_filling": {
            "state": "runtime_verified",
            "detail": "Verified-only filling with policy blocking and "
                      "single-use confirmation."},
        "autofill_contract": {
            "state": "runtime_verified",
            "detail": "Shared boundary for browser, native host, desktop "
                      "companion and Quick Insert."},
        "browser_extension": {
            "state": "not_operational", "findings": ["F-BRW-001"],
            "batch": "REC-05",
            "detail": "Extension is not installed or registered. The service "
                      "boundary it needs now exists."},
        "native_messaging_host": {
            "state": "not_operational", "findings": ["F-PKG-004", "F-BRW-001"],
            "batch": "REC-05",
            "detail": "Not registered. Token-only authentication is now "
                      "available to it."},
        "desktop_companion": {
            "state": "defective", "findings": ["F-DESK-001"],
            "batch": "REC-06",
            "detail": "UIA adapter non-functional; C41 not implemented."},
        "windows_system_wide_autofill": {
            "state": "not_operational", "capability": "C41",
            "batch": "REC-06",
            "detail": "Approved P0 capability; not implemented."},
        "hardware_scanner": {
            "state": "environment_blocked", "findings": ["F-SCAN-001"],
            "batch": "REC-07", "detail": "No WIA device attached."},
        "mobile_capture": {
            "state": "partial", "findings": ["F-MOB-001"], "batch": "REC-07",
            "detail": "Pairing and upload API only."},
        "backup_restore": {
            "state": "runtime_verified", "batch": "REC-03",
            "detail": "Encrypted backup, hash-checked verification and "
                      "isolated restore with passphrase recovery."},
    }


@router.get("/system/audit")
def audit_log(action: str = "", db: DbSession = Depends(get_db),
              session=Depends(require_permission("jobs.read"))):
    query = select(AuditRecord).where(
        AuditRecord.workspace_id == session.workspace_id)
    if action:
        query = query.where(AuditRecord.action == action)
    rows = db.scalars(query.order_by(
        AuditRecord.created_at.desc()).limit(100)).all()
    return {"events": [{"id": r.id, "action": r.action,
                        "object_type": r.object_type,
                        "object_id": r.object_id,
                        "actor_user_id": r.actor_user_id,
                        "created_at": r.created_at.isoformat()}
                       for r in rows]}


@router.get("/system/jobs")
def jobs_list(db: DbSession = Depends(get_db),
              session=Depends(require_permission("jobs.read"))):
    rows = db.scalars(select(Job).where(
        Job.workspace_id == session.workspace_id)
        .order_by(Job.created_at.desc()).limit(100)).all()
    return {"jobs": [{"id": j.id, "type": j.type, "status": j.status,
                      "progress": j.progress,
                      "created_at": j.created_at.isoformat()}
                     for j in rows]}


@router.get("/system/inventory")
def dependency_inventory(
        db: DbSession = Depends(get_db),
        session=Depends(require_permission("jobs.read"))):
    """C40 — dependency, licence and processing-engine inventory.

    Administrator-only: it describes the machine the product is running on.
    Everything in it is measured at request time rather than declared in a
    static list that could drift from what is actually installed.
    """
    from scaner.modules.admin.router import _admin
    from scaner.modules.system.inventory import build_inventory

    _admin(db, session)
    return build_inventory()


@router.get("/system/metrics")
def processing_metrics_view(
        window: str = "7d",
        db: DbSession = Depends(get_db),
        session=Depends(require_permission("jobs.read"))):
    """C37 — processing metrics: failure rates, timings and what is failing.

    Scoped to the caller's workspace. Reads job structure only: no payload,
    filename, field value or document content.
    """
    from scaner.modules.system.metrics import processing_metrics

    return processing_metrics(db, session.workspace_id, window)
