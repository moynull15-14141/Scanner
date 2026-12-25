"""Mobile capture, QR pairing & secure transfer (PH-11.04).

Local development only: pairing tokens are short-lived, single-session,
explicitly confirmed on desktop, expiring and revocable. Incoming
documents land in a review queue; never auto-verified or auto-attached.
"""
import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import MobilePairing
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

router = APIRouter(prefix="/api/v1/mobile", tags=["mobile"])


@router.post("/pairings", status_code=201)
def create_pairing(request: Request, db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    token = secrets.token_urlsafe(24)
    pairing = MobilePairing(
        workspace_id=session.workspace_id,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=datetime.now(UTC) + timedelta(minutes=10))
    db.add(pairing)
    db.flush()
    audit(db, "mobile.pairing_created", session.workspace_id,
          session.user_id, "pairing", pairing.id)
    db.commit()
    # QR payload for the desktop UI to render; local address only.
    return {"id": pairing.id, "token": token, "status": pairing.status,
            "qr_payload": f"scaner://pair?token={token}",
            "expires_in_minutes": 10}


def _pairing(db, token):
    row = db.scalar(select(MobilePairing).where(
        MobilePairing.token_hash ==
        hashlib.sha256(token.encode()).hexdigest()))
    if row is None or row.status == "revoked" or \
            row.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise ApiError(403, "mobile.pairing_invalid",
                       "Pairing invalid, expired or revoked")
    return row


@router.post("/pairings/{pairing_id}/confirm")
def confirm_pairing(pairing_id: str, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    row = db.get(MobilePairing, pairing_id)
    if row is None or row.workspace_id != session.workspace_id:
        raise ApiError(404, "mobile.not_found", "Pairing not found")
    row.status = "confirmed"
    audit(db, "mobile.pairing_confirmed", session.workspace_id,
          session.user_id, "pairing", row.id)
    db.commit()
    return {"status": row.status}


@router.post("/pairings/{pairing_id}/revoke")
def revoke_pairing(pairing_id: str, request: Request,
                   db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    row = db.get(MobilePairing, pairing_id)
    if row is None or row.workspace_id != session.workspace_id:
        raise ApiError(404, "mobile.not_found", "Pairing not found")
    row.status = "revoked"
    db.commit()
    return {"status": row.status}


@router.post("/upload")
async def mobile_upload(request: Request,
                        filename: str = "mobile-capture.jpg",
                        db: DbSession = Depends(get_db)):
    token = request.headers.get("x-scaner-pairing", "")
    row = _pairing(db, token)
    if row.status != "confirmed":
        raise ApiError(403, "mobile.not_confirmed",
                       "Desktop confirmation required before transfer")
    data = await request.body()
    document = doc_service.create_document(
        db, workspace_id=row.workspace_id, user_id=None, data=data,
        filename=filename, title="Mobile capture (pending review)",
        document_type="incoming_unreviewed", storage_area="persistent",
        retention_class="standard",
        metadata_json=json.dumps({"source": "mobile_pairing",
                                  "pairing_id": row.id,
                                  "review_status": "pending"}))
    received = json.loads(row.received_document_ids_json)
    received.append(document.id)
    row.received_document_ids_json = json.dumps(received)
    audit(db, "mobile.document_received", row.workspace_id, None,
          "document", document.id)
    db.commit()
    return {"document_id": document.id, "review_status": "pending",
            "verified": False}


@router.get("/incoming")
def incoming(db: DbSession = Depends(get_db),
             session=Depends(require_permission("documents.read"))):
    rows = db.scalars(select(MobilePairing).where(
        MobilePairing.workspace_id == session.workspace_id)).all()
    return {"pairings": [{"id": r.id, "status": r.status,
                          "received": json.loads(
                              r.received_document_ids_json)}
                         for r in rows]}
