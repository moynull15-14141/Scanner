import platform
import sys

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from scaner import __version__
from scaner.core.config import settings
from scaner.core.crypto import EnvKeyProvider, OSKeystoreProvider
from scaner.db.models import AuditRecord, Job
from scaner.db.session import get_db
from scaner.modules.identity_access.router import require_permission

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
def health(db: DbSession = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "version": __version__}


@router.get("/system/info")
def system_info(db: DbSession = Depends(get_db),
                session=Depends(require_permission("jobs.read"))):
    cipher_version = None
    if settings.db_key:
        try:
            cipher_version = db.execute(text("PRAGMA cipher_version")).scalar()
        except Exception:  # noqa: BLE001
            cipher_version = None
    return {
        "version": __version__, "env": settings.env,
        "python": sys.version.split()[0], "platform": platform.system(),
        "encryption": {
            "database_mode": settings.encryption_mode,
            "sqlcipher_version": cipher_version,
            "plaintext_synthetic_only": not bool(settings.db_key),
            "production_plaintext_fallback": False,
            "key_providers": [EnvKeyProvider().status(), OSKeystoreProvider().status()],
            "limitations": [
                "SQLCipher verified on Linux via sqlcipher3 wheel; Windows "
                "packaging compatibility unverified until packaging phase.",
                "OS key-store provider not implemented in PH-04.01.",
            ],
        },
        "workspace_id": session.workspace_id,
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
