"""Policy-based retention and data lifecycle.

Resolves F-DATA-004 and supports F-DATA-006.

What was wrong before
---------------------
``retention_run`` revoked expired share grants and closed expired collection
requests. It examined no document, never read ``retention_days`` from
workspace settings, and returned a hardcoded ``legal_hold_protected: true``
regardless of whether any document was under hold. A caller could not tell
from the response whether anything had been protected, skipped or failed —
or indeed whether any retention had happened at all.

What this does
--------------
Documents are selected by an explicit, recorded rule:

* ``retain_until`` in the past, when set — an explicit per-document decision;
* otherwise ``created_at`` older than the workspace's ``retention_days``,
  scoped by ``retention_class``;
* temporary documents past ``expires_at``, independent of retention days.

A document under ``legal_hold`` is never touched, and is counted as protected.
Every action, protection, skip and failure is reported and audited from what
actually happened.

On the limits of deletion
-------------------------
Removal here is **crypto-shredding**: the ciphertext file is unlinked and the
wrapped data key is destroyed, which makes the content unrecoverable without
the key. That is the honest claim. It is *not* a guarantee of physical erasure:

* SSDs remap blocks internally, so an unlinked file's cells may persist until
  wear levelling overwrites them;
* a filesystem snapshot, shadow copy or journal may retain prior content;
* **a document removed here still exists in any backup taken before the
  removal** — retention does not reach into archives.

These limits are reported in the response rather than left implied.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from scaner.db.models import CollectionRequest, Document, ShareGrant
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.service import audit

DEFAULT_RETENTION_DAYS = 365

#: Per-class multipliers applied to the workspace retention period.
#: ``permanent`` is never swept by age.
RETENTION_CLASSES = {
    "standard": 1.0,
    "extended": 3.0,
    "short": 0.25,
    "permanent": None,
}

PHYSICAL_ERASURE_LIMITS = [
    "Removal is crypto-shredding: the ciphertext file is unlinked and the "
    "wrapped data key is destroyed. Content is unrecoverable without the key.",
    "Physical erasure is NOT guaranteed. On SSDs, remapped blocks may retain "
    "data until wear levelling overwrites them.",
    "Filesystem snapshots, Windows shadow copies and journals may retain "
    "prior content outside this application's control.",
    "Documents removed here remain present in any backup taken before the "
    "removal. Retention does not reach into existing archives.",
]


def _settings_for(db, workspace_id: str) -> dict:
    """Delegates to the one settings reader (REC-08).

    This used to parse ``settings_json`` itself, which meant the retention
    engine and the settings endpoint could disagree about what a stored
    value meant. They now cannot: both read the same function.
    """
    from scaner.modules.admin.workspace_settings import read_settings

    return read_settings(db, workspace_id)


def _aware(value):
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _due(document: Document, now: datetime, retention_days: int
         ) -> tuple[bool, str]:
    """Decide whether a document is due for removal, and say why."""
    if document.storage_area == "temporary":
        expires = _aware(document.expires_at)
        if expires is not None and expires <= now:
            return True, "temporary_expired"

    retain_until = _aware(document.retain_until)
    if retain_until is not None:
        return (retain_until <= now), (
            "retain_until_elapsed" if retain_until <= now else "retain_until_future")

    multiplier = RETENTION_CLASSES.get(document.retention_class, 1.0)
    if multiplier is None:
        return False, "retention_class_permanent"
    cutoff = now - timedelta(days=retention_days * multiplier)
    created = _aware(document.created_at)
    if created is not None and created <= cutoff:
        return True, f"older_than_retention_period_{document.retention_class}"
    return False, "within_retention_period"


def run_retention(db, *, workspace_id: str, actor: str | None,
                  dry_run: bool = True) -> dict:
    """Apply retention. Returns a report derived from work actually performed."""
    now = datetime.now(UTC)
    config = _settings_for(db, workspace_id)
    try:
        retention_days = int(config.get("retention_days", DEFAULT_RETENTION_DAYS))
    except (TypeError, ValueError):
        retention_days = DEFAULT_RETENTION_DAYS

    removed: list[dict] = []
    protected: list[dict] = []
    skipped: list[dict] = []
    failed: list[dict] = []

    documents = db.scalars(select(Document).where(
        Document.workspace_id == workspace_id,
        Document.status == "active")).all()

    for document in documents:
        due, reason = _due(document, now, retention_days)
        if not due:
            skipped.append({"document_id": document.id, "reason": reason})
            continue
        if document.legal_hold:
            # A hold overrides every retention rule, including an explicit
            # retain_until in the past.
            protected.append({"document_id": document.id,
                              "reason": "legal_hold",
                              "would_have_applied": reason})
            continue
        if dry_run:
            removed.append({"document_id": document.id, "reason": reason,
                            "applied": False})
            continue
        try:
            doc_service._shred(db, document, actor=actor, action=reason)
            removed.append({"document_id": document.id, "reason": reason,
                            "applied": True})
        except Exception as exc:
            failed.append({"document_id": document.id, "reason": reason,
                           "error": f"{type(exc).__name__}: {exc}"})

    # --- sharing and collection tokens --------------------------------
    shares_revoked: list[str] = []
    for grant in db.scalars(select(ShareGrant).where(
            ShareGrant.workspace_id == workspace_id)).all():
        if not grant.revoked and _aware(grant.expires_at) < now:
            if not dry_run:
                grant.revoked = True
            shares_revoked.append(grant.id)

    collections_expired: list[str] = []
    for row in db.scalars(select(CollectionRequest).where(
            CollectionRequest.workspace_id == workspace_id)).all():
        if row.status == "open" and _aware(row.expires_at) < now:
            if not dry_run:
                row.status = "expired"
            collections_expired.append(row.id)

    if not dry_run:
        audit(db, "retention.run", workspace_id, actor, "workspace", workspace_id)
        db.commit()
    else:
        db.rollback()

    return {
        "dry_run": dry_run,
        "evaluated_at": now.isoformat(),
        "retention_days": retention_days,
        "documents_evaluated": len(documents),
        "documents_removed": len(removed),
        "documents_protected_by_legal_hold": len(protected),
        "documents_skipped": len(skipped),
        "documents_failed": len(failed),
        "shares_revoked": len(shares_revoked),
        "collections_expired": len(collections_expired),
        # Derived from work performed, not asserted.
        "legal_hold_protected": bool(protected),
        "removed": removed,
        "protected": protected,
        "failed": failed,
        "skipped_sample": skipped[:20],
        "limitations": PHYSICAL_ERASURE_LIMITS,
    }


def sweep_expired_temporary(db) -> dict:
    """Remove temporary documents past expiry across all workspaces.

    Resolves F-DATA-006: ``cleanup_expired_temporary`` existed but ran only as
    a side effect of another operation, so an expired temporary document that
    nobody touched stayed on disk indefinitely. The background worker calls
    this on an interval.
    """
    count = doc_service.cleanup_expired_temporary(db)
    return {"swept": count, "at": datetime.now(UTC).isoformat()}
