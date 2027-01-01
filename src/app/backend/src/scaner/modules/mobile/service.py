"""Pairing and capture-batch logic, shared by both surfaces.

The desktop API and the narrow capture service both operate on the same
pairings and the same batches, so the rules live here once. Neither surface
gets to decide on its own whether a transfer is allowed.

Two rules are worth stating plainly, because the previous implementation
broke both:

* A terminal state is terminal. ``confirm_pairing`` used to set
  ``status = "confirmed"`` without reading the current status, so a revoked
  pairing could be confirmed straight back into service -- revocation was a
  suggestion.

* The secret in the QR code is not the secret that transfers a page. The
  code carries a *request* secret, which lets a device ask to be paired and
  does nothing else; approval mints a separate, shorter-lived capture
  credential. Section 6.3: a QR code is not permission to access the
  document vault.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.models import (Document, MobileCaptureBatch, MobileCapturePage,
                              MobilePairing)
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.service import audit

#: How long a QR code is worth scanning for.
PAIRING_TTL_MINUTES = 10
#: How long an approved device may keep transferring before the operator
#: has to approve again. Deliberately short: the credential is on a phone.
#:
#: Settable because an operator working through a thick stack of documents
#: needs longer than one working through two, and because a verification run
#: needs to watch a window actually close. It is clamped: a value outside
#: the range is a typo or an attempt to disable expiry, and neither should
#: take effect silently.
def _capture_ttl() -> int:
    raw = os.environ.get("SCANER_CAPTURE_TTL_MINUTES", "")
    try:
        minutes = int(raw)
    except ValueError:
        return 30
    return max(1, min(minutes, 240))


CAPTURE_TTL_MINUTES = _capture_ttl()
#: Pages in one batch. A passport is two sides; a bank statement is not a
#: reason to let a paired phone upload indefinitely.
MAX_PAGES_PER_BATCH = 30
#: Per-page ceiling, enforced before the body is read (section 6.5).
MAX_PAGE_BYTES = 12 * 1024 * 1024

TERMINAL = ("rejected", "revoked", "expired")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; compare in UTC or not at all."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def device_label(user_agent: str) -> str:
    """A short, recognisable label. Never the whole user agent.

    A full user agent is a fingerprint, and section 9 forbids keeping
    unnecessary device detail. The operator needs enough to tell "my phone"
    from "something else on this network", which is the platform and
    nothing more.
    """
    agent = user_agent or ""
    for needle, label in (("iPhone", "iPhone"), ("iPad", "iPad"),
                          ("Android", "Android phone"),
                          ("Windows", "Windows device"),
                          ("Macintosh", "Mac"), ("Linux", "Linux device")):
        if needle in agent:
            browser = "browser"
            for name in ("CriOS", "Chrome", "EdgiOS", "Edg", "Firefox",
                         "Safari"):
                if name in agent:
                    browser = {"CriOS": "Chrome", "EdgiOS": "Edge",
                               "Edg": "Edge"}.get(name, name)
                    break
            return f"{label} ({browser})"[:80]
    return "Unrecognised device"


# --- pairings -------------------------------------------------------------

def create_pairing(db: DbSession, *, workspace_id: str,
                   user_id: str) -> tuple[MobilePairing, str]:
    """Open a pairing session. Returns the row and the request secret."""
    request_secret = secrets.token_urlsafe(24)
    pairing = MobilePairing(
        workspace_id=workspace_id,
        token_hash=_hash(request_secret),
        status="awaiting_device",
        expires_at=_now() + timedelta(minutes=PAIRING_TTL_MINUTES))
    db.add(pairing)
    db.flush()
    audit(db, "mobile.pairing_created", workspace_id, user_id, "pairing",
          pairing.id)
    return pairing, request_secret


def _expire_if_due(pairing: MobilePairing) -> bool:
    deadline = _aware(pairing.expires_at)
    if pairing.status not in TERMINAL and pairing.status != "approved" \
            and deadline is not None and deadline < _now():
        pairing.status = "expired"
        return True
    return False


def by_request_secret(db: DbSession, secret: str) -> MobilePairing:
    """Find a pairing by the secret from the QR code. Fails closed."""
    if not secret:
        raise ApiError(403, "mobile.pairing_invalid",
                       "No pairing code was presented")
    row = db.scalar(select(MobilePairing)
                    .where(MobilePairing.token_hash == _hash(secret)))
    if row is None:
        raise ApiError(403, "mobile.pairing_invalid",
                       "That pairing code is not recognised")
    _expire_if_due(row)
    if row.status in TERMINAL:
        raise ApiError(403, "mobile.pairing_invalid",
                       f"That pairing is {row.status}")
    return row


def request_pairing(db: DbSession, *, secret: str, user_agent: str,
                    fingerprint: str) -> MobilePairing:
    """A device asks to be paired (section 6.3 step 4).

    This is all a scanned QR code can do. It does not approve anything, and
    the device cannot approve itself -- there is no code path from here to
    ``approved``.
    """
    pairing = by_request_secret(db, secret)
    digest = _hash(fingerprint) if fingerprint else ""
    if pairing.status == "approved":
        # Already approved, and a *different* device is presenting the same
        # code. Treat that as what it looks like.
        if pairing.device_fingerprint and digest and \
                digest != pairing.device_fingerprint:
            audit(db, "mobile.pairing_fingerprint_mismatch",
                  pairing.workspace_id, None, "pairing", pairing.id)
            db.commit()
            raise ApiError(403, "mobile.device_mismatch",
                           "This pairing is already in use by another "
                           "device.")
        return pairing
    if pairing.status == "pending_approval" and \
            pairing.device_fingerprint and digest and \
            digest != pairing.device_fingerprint:
        raise ApiError(409, "mobile.another_device_waiting",
                       "Another device is already waiting for approval on "
                       "this pairing code.")
    pairing.status = "pending_approval"
    pairing.device_label = device_label(user_agent)
    pairing.device_fingerprint = digest
    pairing.requested_at = _now()
    audit(db, "mobile.pairing_requested", pairing.workspace_id, None,
          "pairing", pairing.id)
    db.commit()
    return pairing


def approve_pairing(db: DbSession, pairing: MobilePairing, *,
                    user_id: str) -> str:
    """Approve a waiting device and mint its capture credential.

    Returns the capture secret, once. Only the hash is kept, so it cannot
    be re-read from the database or from any later API response.
    """
    _expire_if_due(pairing)
    if pairing.status in TERMINAL:
        raise ApiError(409, "mobile.pairing_not_approvable",
                       f"That pairing is {pairing.status} and cannot be "
                       f"approved.")
    if pairing.status != "pending_approval":
        # Nothing has asked yet. Approving in advance would mean the
        # operator approves a device they have not seen, which is the
        # blind-confirm shape section 6.3 is written against.
        raise ApiError(409, "mobile.no_device_waiting",
                       "No device has asked to pair with this code yet. "
                       "Scan the code on the phone first.")
    capture_secret = secrets.token_urlsafe(32)
    pairing.status = "approved"
    pairing.capture_hash = _hash(capture_secret)
    pairing.capture_expires_at = _now() + timedelta(minutes=_capture_ttl())
    pairing.approved_at = _now()
    pairing.approved_by = user_id
    audit(db, "mobile.pairing_approved", pairing.workspace_id, user_id,
          "pairing", pairing.id)
    return capture_secret


def reject_pairing(db: DbSession, pairing: MobilePairing, *,
                   user_id: str) -> None:
    if pairing.status in TERMINAL:
        return
    pairing.status = "rejected"
    pairing.capture_hash = None
    audit(db, "mobile.pairing_rejected", pairing.workspace_id, user_id,
          "pairing", pairing.id)


def revoke_pairing(db: DbSession, pairing: MobilePairing, *,
                   user_id: str | None) -> None:
    """Revoke, and mean it.

    The capture credential is cleared as well as the status changed. A
    status check alone would have left a working secret in place, and the
    old implementation's confirm path would have accepted it back.
    """
    pairing.status = "revoked"
    pairing.capture_hash = None
    pairing.capture_expires_at = None
    pairing.revoked_at = _now()
    audit(db, "mobile.pairing_revoked", pairing.workspace_id, user_id,
          "pairing", pairing.id)


def by_capture_secret(db: DbSession, secret: str) -> MobilePairing:
    """Authorize a transfer. The only door pages come through."""
    if not secret:
        raise ApiError(401, "mobile.not_authorized",
                       "No capture credential was presented")
    row = db.scalar(select(MobilePairing)
                    .where(MobilePairing.capture_hash == _hash(secret)))
    if row is None:
        raise ApiError(401, "mobile.not_authorized",
                       "That capture credential is not recognised")
    if row.status != "approved":
        raise ApiError(403, "mobile.not_authorized",
                       f"This pairing is {row.status}")
    deadline = _aware(row.capture_expires_at)
    if deadline is None or deadline < _now():
        raise ApiError(403, "mobile.capture_expired",
                       "This device's capture window has expired. Ask the "
                       "desktop to approve it again.")
    row.last_seen_at = _now()
    return row


# --- batches --------------------------------------------------------------

def open_batch(db: DbSession, pairing: MobilePairing, *,
               declared_pages: int) -> MobileCaptureBatch:
    if declared_pages < 1 or declared_pages > MAX_PAGES_PER_BATCH:
        raise ApiError(422, "mobile.invalid_page_count",
                       f"A batch holds between 1 and "
                       f"{MAX_PAGES_PER_BATCH} pages")
    batch = MobileCaptureBatch(
        workspace_id=pairing.workspace_id, pairing_id=pairing.id,
        status="open", declared_pages=declared_pages)
    db.add(batch)
    db.flush()
    audit(db, "mobile.batch_opened", pairing.workspace_id, None, "batch",
          batch.id)
    return batch


def get_batch(db: DbSession, batch_id: str,
              pairing: MobilePairing) -> MobileCaptureBatch:
    batch = db.get(MobileCaptureBatch, batch_id)
    if batch is None or batch.pairing_id != pairing.id:
        raise ApiError(404, "mobile.batch_not_found", "No such batch")
    if batch.status in ("accepted", "rejected"):
        raise ApiError(409, "mobile.batch_closed",
                       f"This batch has already been {batch.status} on the "
                       f"desktop.")
    return batch


def store_page(db: DbSession, batch: MobileCaptureBatch, *, page_no: int,
               data: bytes, filename: str) -> dict:
    """Store or replace the page at `page_no`.

    Replacing is how a retake works (section 6.4): the page at position
    three becomes the new capture of page three, not a fourth page. The
    superseded document is withdrawn rather than left in the queue.
    """
    if page_no < 1 or page_no > batch.declared_pages:
        raise ApiError(422, "mobile.page_out_of_range",
                       f"This batch declared {batch.declared_pages} pages; "
                       f"page {page_no} is outside it.")
    if len(data) > MAX_PAGE_BYTES:
        raise ApiError(413, "mobile.page_too_large",
                       "That page is larger than the 12 MB per-page limit")

    # validate_upload checks the signature, the pixel count and that the
    # image actually decodes. It runs before anything is written.
    meta = doc_service.validate_upload(data, filename)
    if not meta["mime_type"].startswith("image/"):
        raise ApiError(415, "mobile.not_an_image",
                       "Only image pages can be captured from a phone")

    existing = db.scalar(select(MobileCapturePage).where(
        MobileCapturePage.batch_id == batch.id,
        MobileCapturePage.page_no == page_no))

    digest = hashlib.sha256(data).hexdigest()
    if existing is not None and existing.sha256 == digest:
        # The same bytes at the same position: a retried request, not a new
        # page. Returning the existing record keeps a retry idempotent
        # instead of producing a duplicate (section 6.5).
        return {"page_no": page_no, "document_id": existing.document_id,
                "duplicate_of_existing": True,
                "replaced_count": existing.replaced_count}

    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename or "page")[:80]
    document = doc_service.create_document(
        db, workspace_id=batch.workspace_id, user_id=None, data=data,
        filename=f"mobile-p{page_no:03d}-{safe}",
        title=f"Mobile capture page {page_no} (pending review)",
        document_type="incoming_unreviewed", storage_area="persistent",
        retention_class="standard",
        metadata_json=json.dumps({
            "source": "mobile_capture",
            "pairing_id": batch.pairing_id,
            "batch_id": batch.id,
            "page": page_no,
            "device_label": db.get(MobilePairing,
                                   batch.pairing_id).device_label,
            "mime_type": meta["mime_type"],
            "width": meta.get("width"), "height": meta.get("height"),
            # Section 7: accepted or not, a capture is unverified.
            "review_status": "pending",
            "verified": False,
        }))

    replaced = 0
    if existing is not None:
        replaced = existing.replaced_count + 1
        superseded = db.get(Document, existing.document_id)
        if superseded is not None:
            superseded.status = "superseded"
        existing.document_id = document.id
        existing.sha256 = digest
        existing.received_at = _now()
        existing.replaced_count = replaced
        audit(db, "mobile.page_retaken", batch.workspace_id, None, "batch",
              batch.id)
    else:
        db.add(MobileCapturePage(batch_id=batch.id, page_no=page_no,
                                 document_id=document.id, sha256=digest))
        audit(db, "mobile.page_received", batch.workspace_id, None, "batch",
              batch.id)

    received = json.loads(
        db.get(MobilePairing, batch.pairing_id).received_document_ids_json
        or "[]")
    received.append(document.id)
    db.get(MobilePairing, batch.pairing_id).received_document_ids_json = \
        json.dumps(received[-200:])
    return {"page_no": page_no, "document_id": document.id,
            "duplicate_of_existing": False, "replaced_count": replaced}


def delete_page(db: DbSession, batch: MobileCaptureBatch,
                page_no: int) -> None:
    row = db.scalar(select(MobileCapturePage).where(
        MobileCapturePage.batch_id == batch.id,
        MobileCapturePage.page_no == page_no))
    if row is None:
        raise ApiError(404, "mobile.page_not_found", "No such page")
    document = db.get(Document, row.document_id)
    if document is not None:
        document.status = "discarded"
    db.delete(row)
    audit(db, "mobile.page_discarded", batch.workspace_id, None, "batch",
          batch.id)


def reorder_batch(db: DbSession, batch: MobileCaptureBatch,
                  order: list[int]) -> list[int]:
    """Renumber the batch's pages into `order`.

    ``order`` lists current page numbers in their new sequence. Ordering is
    applied in two passes through a temporary negative range, because
    (batch_id, page_no) is unique and a direct swap would collide halfway.
    """
    rows = {r.page_no: r for r in db.scalars(select(MobileCapturePage).where(
        MobileCapturePage.batch_id == batch.id)).all()}
    if sorted(order) != sorted(rows):
        raise ApiError(422, "mobile.invalid_order",
                       "The new order must list every page of this batch "
                       "exactly once")
    for index, current in enumerate(order, start=1):
        rows[current].page_no = -index
    db.flush()
    for row in rows.values():
        row.page_no = -row.page_no
    db.flush()
    audit(db, "mobile.batch_reordered", batch.workspace_id, None, "batch",
          batch.id)
    return order


def complete_batch(db: DbSession,
                   batch: MobileCaptureBatch) -> MobileCaptureBatch:
    pages = db.scalars(select(MobileCapturePage).where(
        MobileCapturePage.batch_id == batch.id)).all()
    if not pages:
        raise ApiError(422, "mobile.batch_empty",
                       "This batch has no pages to transfer")
    batch.status = "complete"
    batch.completed_at = _now()
    audit(db, "mobile.batch_completed", batch.workspace_id, None, "batch",
          batch.id)
    return batch


def batch_view(db: DbSession, batch: MobileCaptureBatch) -> dict:
    """The review-queue entry for one batch (section 7)."""
    pages = db.scalars(select(MobileCapturePage)
                       .where(MobileCapturePage.batch_id == batch.id)
                       .order_by(MobileCapturePage.page_no)).all()
    pairing = db.get(MobilePairing, batch.pairing_id)
    return {
        "batch_id": batch.id,
        "status": batch.status,
        "declared_pages": batch.declared_pages,
        "received_pages": len(pages),
        "short_transfer": len(pages) < batch.declared_pages,
        "created_at": batch.created_at.isoformat() if batch.created_at
        else None,
        "completed_at": batch.completed_at.isoformat() if batch.completed_at
        else None,
        "reviewed_at": batch.reviewed_at.isoformat() if batch.reviewed_at
        else None,
        "review_note": batch.review_note,
        "provenance": {
            "pairing_id": batch.pairing_id,
            "device_label": pairing.device_label if pairing else "",
            "approved_at": pairing.approved_at.isoformat()
            if pairing and pairing.approved_at else None,
            "pairing_status": pairing.status if pairing else "unknown",
        },
        "pages": [{"page_no": p.page_no, "document_id": p.document_id,
                   "received_at": p.received_at.isoformat()
                   if p.received_at else None,
                   "retaken": p.replaced_count > 0,
                   "replaced_count": p.replaced_count} for p in pages],
        # Stated on every view, because the one thing a reviewer must not
        # assume is that an accepted capture is a verified document.
        "verified": False,
    }


def accept_batch(db: DbSession, batch: MobileCaptureBatch, *, user_id: str,
                 note: str = "") -> dict:
    """Accept the batch into the ordinary document intake pipeline.

    Acceptance promotes the pages out of the incoming queue and nothing
    else. It does not verify identity, does not attach to a profile and
    does not authorize reuse -- section 7, and section 3's workflow, put
    human verification after this point, not before it.
    """
    if batch.status not in ("complete", "open"):
        raise ApiError(409, "mobile.batch_not_reviewable",
                       f"This batch is {batch.status}")
    pages = db.scalars(select(MobileCapturePage)
                       .where(MobileCapturePage.batch_id == batch.id)
                       .order_by(MobileCapturePage.page_no)).all()
    if not pages:
        raise ApiError(422, "mobile.batch_empty", "Nothing to accept")
    for page in pages:
        document = db.get(Document, page.document_id)
        if document is None:
            continue
        document.document_type = "scan"
        meta = json.loads(document.metadata_json or "{}")
        meta["review_status"] = "accepted"
        meta["accepted_at"] = _now().isoformat()
        meta["accepted_by"] = user_id
        # Left false on purpose. See the docstring.
        meta["verified"] = False
        document.metadata_json = json.dumps(meta)
    batch.status = "accepted"
    batch.reviewed_at = _now()
    batch.reviewed_by = user_id
    batch.review_note = note[:300]
    audit(db, "mobile.batch_accepted", batch.workspace_id, user_id, "batch",
          batch.id)
    return batch_view(db, batch)


def reject_batch(db: DbSession, batch: MobileCaptureBatch, *, user_id: str,
                 note: str = "") -> dict:
    """Reject the batch and withdraw its pages from the queue."""
    if batch.status in ("accepted", "rejected"):
        raise ApiError(409, "mobile.batch_not_reviewable",
                       f"This batch is already {batch.status}")
    pages = db.scalars(select(MobileCapturePage).where(
        MobileCapturePage.batch_id == batch.id)).all()
    for page in pages:
        document = db.get(Document, page.document_id)
        if document is not None:
            document.status = "discarded"
            meta = json.loads(document.metadata_json or "{}")
            meta["review_status"] = "rejected"
            document.metadata_json = json.dumps(meta)
    batch.status = "rejected"
    batch.reviewed_at = _now()
    batch.reviewed_by = user_id
    batch.review_note = note[:300]
    audit(db, "mobile.batch_rejected", batch.workspace_id, user_id, "batch",
          batch.id)
    return batch_view(db, batch)
