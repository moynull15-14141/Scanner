"""Mobile capture: the desktop half (REC-07 sections 6, 7 and 8).

The operator's side of pairing and review. The phone's side is a separate
application in ``capture_app.py`` listening on its own port; nothing in this
module is reachable from the LAN, and nothing in that module is reachable
with a desktop session.

The upload route that used to live here is gone. It accepted a raw body on
the main backend, which is the surface section 6.1 says must not be the one
exposed to the office network, and it buffered that body in full before
checking its size (F-MOB-005). Transfers now arrive at the capture service,
which streams with the limit enforced during the read.
"""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core import paths
from scaner.core.errors import ApiError
from scaner.core.qr import to_png
from scaner.db.models import MobileCaptureBatch, MobilePairing
from scaner.db.session import get_db
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

from . import capture_app, lan, service

router = APIRouter(prefix="/api/v1/mobile", tags=["mobile"])


def _data_dir():
    return paths.resolve_data_dir()


# ---------------------------------------------------------------------------
# LAN capture service
# ---------------------------------------------------------------------------

class EnableBody(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=lan.DEFAULT_PORT, ge=1024, le=65535)
    minutes: int = Field(default=lan.DEFAULT_TTL_MINUTES, ge=1,
                         le=lan.MAX_TTL_MINUTES)


@router.get("/lan")
def lan_status(session=Depends(require_permission("documents.read"))):
    """Whether anything is listening, measured rather than remembered."""
    return lan.status()


@router.post("/lan/enable")
def lan_enable(body: EnableBody, request: Request,
               db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.write"))):
    """Turn on the capture service. Off by default, always."""
    check_csrf(request, session)
    state = lan.enable(data_dir=_data_dir(), host=body.host, port=body.port,
                       ttl_minutes=body.minutes)
    audit(db, "mobile.lan_enabled", session.workspace_id, session.user_id,
          "capture_service", f"{body.host}:{body.port}")
    db.commit()
    return state


@router.post("/lan/disable")
def lan_disable(request: Request, db: DbSession = Depends(get_db),
                session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    state = lan.disable(reason="operator")
    # Turning the service off revokes every approved device with it: a
    # credential that outlived its listener would be a credential waiting
    # for the next time somebody turns the service on.
    rows = db.scalars(select(MobilePairing).where(
        MobilePairing.workspace_id == session.workspace_id,
        MobilePairing.status == "approved")).all()
    for row in rows:
        service.revoke_pairing(db, row, user_id=session.user_id)
        capture_app.forget_credential(row.id)
    audit(db, "mobile.lan_disabled", session.workspace_id, session.user_id,
          "capture_service", "")
    db.commit()
    return dict(state, pairings_revoked=len(rows))


@router.get("/ca-certificate")
def ca_certificate(session=Depends(require_permission("documents.read"))):
    """The certificate the phone must trust before anything is transferred.

    Section 6.2 forbids telling anyone to ignore a certificate warning, so
    the operator installs this instead. It is a public certificate: the
    private key stays in the workspace directory and is never served.
    """
    return Response(content=lan.tls.ca_pem(_data_dir()),
                    media_type="application/x-x509-ca-cert",
                    headers={"Content-Disposition":
                             'attachment; filename="scaner-capture-ca.crt"'})


# ---------------------------------------------------------------------------
# Pairing
# ---------------------------------------------------------------------------

@router.post("/pairings", status_code=201)
def create_pairing(request: Request, db: DbSession = Depends(get_db),
                   session=Depends(require_permission("documents.write"))):
    """Open a pairing session and return a scannable code.

    The response carries the request secret once, so the desktop can render
    the QR code; it is not the credential that transfers anything. The URL
    puts the secret in a fragment, which browsers do not send to servers --
    keeping it out of access logs and out of anything between the phone and
    this machine (section 6.3).
    """
    check_csrf(request, session)
    base = lan.base_url()          # refuses when capture is off
    pairing, secret = service.create_pairing(
        db, workspace_id=session.workspace_id, user_id=session.user_id)
    db.commit()
    return {"id": pairing.id, "status": pairing.status,
            "expires_at": pairing.expires_at.isoformat(),
            "expires_in_minutes": service.PAIRING_TTL_MINUTES,
            "capture_url": f"{base}/c#{secret}",
            "qr_endpoint": f"/api/v1/mobile/pairings/{pairing.id}/qr.png",
            "code": secret,
            "next": "Scan the code on the phone. It will ask to pair, and "
                    "you approve it here."}


class QrBody(BaseModel):
    code: str = Field(min_length=8, max_length=200)


@router.post("/pairings/{pairing_id}/qr.png")
def pairing_qr(pairing_id: str, body: QrBody, request: Request,
               db: DbSession = Depends(get_db),
               session=Depends(require_permission("documents.read"))):
    """Render the pairing code as a PNG.

    A POST, which is unusual for an image, for one reason: the code travels
    in the body. As a query parameter it would sit in the desktop
    browser's network log and in any server log that records query strings,
    which is the thing section 6.3 asks to avoid wherever possible.

    The secret is supplied by the caller rather than read from storage,
    because only its hash is stored -- by design. Rendering is stateless:
    this endpoint confirms the code belongs to a pairing that is still
    open, then draws it.
    """
    check_csrf(request, session)
    code = body.code
    pairing = db.get(MobilePairing, pairing_id)
    if pairing is None or pairing.workspace_id != session.workspace_id:
        raise ApiError(404, "mobile.not_found", "Pairing not found")
    if pairing.status in service.TERMINAL:
        raise ApiError(409, "mobile.pairing_closed",
                       f"That pairing is {pairing.status}")
    if service._hash(code) != pairing.token_hash:
        raise ApiError(403, "mobile.pairing_invalid",
                       "That code does not belong to this pairing")
    base = lan.base_url()
    return Response(content=to_png(f"{base}/c#{code}", ec_level="M",
                                   scale=8),
                    media_type="image/png",
                    headers={"Cache-Control": "no-store"})


@router.get("/pairings")
def list_pairings(db: DbSession = Depends(get_db),
                  session=Depends(require_permission("documents.read"))):
    """Active pairings and anything waiting for approval (section 8)."""
    rows = db.scalars(select(MobilePairing)
                      .where(MobilePairing.workspace_id ==
                             session.workspace_id)
                      .order_by(MobilePairing.created_at.desc())).all()
    out = []
    for row in rows:
        service._expire_if_due(row)
        out.append({
            "id": row.id, "status": row.status,
            "device_label": row.device_label,
            "created_at": row.created_at.isoformat() if row.created_at
            else None,
            "requested_at": row.requested_at.isoformat()
            if row.requested_at else None,
            "approved_at": row.approved_at.isoformat() if row.approved_at
            else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at
            else None,
            "capture_expires_at": row.capture_expires_at.isoformat()
            if row.capture_expires_at else None,
            "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at
            else None,
            "awaiting_approval": row.status == "pending_approval",
            "received_documents": len(json.loads(
                row.received_document_ids_json or "[]")),
        })
    db.commit()
    return {"pairings": out,
            "awaiting_approval": [p for p in out if p["awaiting_approval"]]}


def _scoped_pairing(db, pairing_id, session) -> MobilePairing:
    row = db.get(MobilePairing, pairing_id)
    if row is None or row.workspace_id != session.workspace_id:
        raise ApiError(404, "mobile.not_found", "Pairing not found")
    return row


@router.post("/pairings/{pairing_id}/approve")
def approve(pairing_id: str, request: Request,
            db: DbSession = Depends(get_db),
            session=Depends(require_permission("documents.write"))):
    """Approve a device that has asked. The device cannot do this itself."""
    check_csrf(request, session)
    pairing = _scoped_pairing(db, pairing_id, session)
    credential = service.approve_pairing(db, pairing,
                                         user_id=session.user_id)
    # Staged in memory for the phone's next poll. It is never returned
    # here: the desktop has no use for it, and a credential in an API
    # response is a credential in a log somewhere.
    capture_app.stage_credential(pairing.id, credential)
    db.commit()
    return {"id": pairing.id, "status": pairing.status,
            "device_label": pairing.device_label,
            "capture_expires_at": pairing.capture_expires_at.isoformat(),
            "credential_returned": False,
            "next": "The phone will pick up its permission within a few "
                    "seconds."}


@router.post("/pairings/{pairing_id}/reject")
def reject(pairing_id: str, request: Request,
           db: DbSession = Depends(get_db),
           session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    pairing = _scoped_pairing(db, pairing_id, session)
    service.reject_pairing(db, pairing, user_id=session.user_id)
    capture_app.forget_credential(pairing.id)
    db.commit()
    return {"id": pairing.id, "status": pairing.status}


@router.post("/pairings/{pairing_id}/revoke")
def revoke(pairing_id: str, request: Request,
           db: DbSession = Depends(get_db),
           session=Depends(require_permission("documents.write"))):
    """Revoke, and clear the credential with it.

    The old implementation flipped a status field and left the secret in
    place, and its confirm endpoint would set the status back to confirmed
    without looking at what it currently was -- so revoking could be undone
    by the next confirm. Both halves are fixed: the credential is cleared,
    and a terminal state is terminal.
    """
    check_csrf(request, session)
    pairing = _scoped_pairing(db, pairing_id, session)
    service.revoke_pairing(db, pairing, user_id=session.user_id)
    capture_app.forget_credential(pairing.id)
    db.commit()
    return {"id": pairing.id, "status": pairing.status,
            "capture_credential_cleared": True}


# ---------------------------------------------------------------------------
# The desktop review queue (section 7)
# ---------------------------------------------------------------------------

@router.get("/incoming")
def incoming(include_reviewed: bool = False,
             db: DbSession = Depends(get_db),
             session=Depends(require_permission("documents.read"))):
    """Transfers waiting for a decision, newest first."""
    query = select(MobileCaptureBatch).where(
        MobileCaptureBatch.workspace_id == session.workspace_id)
    if not include_reviewed:
        query = query.where(MobileCaptureBatch.status.in_(("open",
                                                           "complete")))
    rows = db.scalars(query.order_by(
        MobileCaptureBatch.created_at.desc())).all()
    return {"batches": [service.batch_view(db, row) for row in rows],
            "pending": sum(1 for r in rows if r.status == "complete"),
            "note": "Accepting a transfer puts its pages into the ordinary "
                    "document pipeline. It does not verify them."}


@router.get("/incoming/{batch_id}")
def incoming_detail(batch_id: str, db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.read"))):
    batch = db.get(MobileCaptureBatch, batch_id)
    if batch is None or batch.workspace_id != session.workspace_id:
        raise ApiError(404, "mobile.batch_not_found", "No such transfer")
    return service.batch_view(db, batch)


class ReviewBody(BaseModel):
    note: str = ""


@router.post("/incoming/{batch_id}/accept")
def accept(batch_id: str, body: ReviewBody, request: Request,
           db: DbSession = Depends(get_db),
           session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    batch = db.get(MobileCaptureBatch, batch_id)
    if batch is None or batch.workspace_id != session.workspace_id:
        raise ApiError(404, "mobile.batch_not_found", "No such transfer")
    view = service.accept_batch(db, batch, user_id=session.user_id,
                                note=body.note)
    db.commit()
    return view


@router.post("/incoming/{batch_id}/reject")
def reject_transfer(batch_id: str, body: ReviewBody, request: Request,
                    db: DbSession = Depends(get_db),
                    session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    batch = db.get(MobileCaptureBatch, batch_id)
    if batch is None or batch.workspace_id != session.workspace_id:
        raise ApiError(404, "mobile.batch_not_found", "No such transfer")
    view = service.reject_batch(db, batch, user_id=session.user_id,
                                note=body.note)
    db.commit()
    return view
