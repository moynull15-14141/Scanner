import platform
import sys

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session as DbSession

from scaner import __version__
from scaner.core.config import settings
from scaner.core.crypto import EnvKeyProvider, OSKeystoreProvider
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
