"""The shared autofill contract.

One proposal/preview/confirmation path is reused by the browser extension, the
native messaging host, the Windows Desktop Companion, Quick Insert and PDF form
filling. There is deliberately **no second eligibility engine**: every consumer
calls the same ``_readiness`` service and the same field policy, so a value
that is refused in one surface cannot be accepted in another.

Guarantees
----------
* **Verified-only.** A value is proposed only when the shared readiness
  service rates it eligible. Unverified, conflicting, superseded, expired,
  inaccessible, not-current and wrong-profile values are refused there, not
  here (DEC-09).
* **Policy-blocked targets are never proposed.** Credentials, one-time codes,
  CAPTCHAs, signatures and legal acceptances are refused by
  :mod:`scaner.modules.forms.field_policy` regardless of how well verified the
  value is.
* **Single use.** A confirmation consumes its binding atomically, so a replayed
  nonce cannot fill twice.
* **Revalidated at confirmation.** Eligibility is recomputed when the fill is
  confirmed, not trusted from preview time. A field verified at preview and
  revoked a moment later is refused.
* **No value disclosure at rest.** The pending payload is encrypted; audit
  records name fields, never values.
* **No automatic submission.** The contract returns approved values; acting on
  them is the consumer's explicit, user-initiated step.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from scaner.core.config import settings
from scaner.core.crypto import decrypt_bytes, encrypt_bytes, get_master_key
from scaner.core.errors import ApiError
from scaner.db.models import (Document, PendingFill, ProfileDocumentLink,
                             ProfileField)
from scaner.core import field_registry
from scaner.modules.forms import field_policy
from scaner.modules.identity_access.service import audit

#: A preview is short-lived on purpose: it holds decrypted values.
PENDING_TTL_SECONDS = 120

TARGET_KINDS = ("pdf_acroform", "pdf_overlay", "browser_dom",
                "windows_uia", "quick_insert")


def _aware(value):
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _binding_hash(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()


def describe_instances(db, *, profile) -> dict[str, dict]:
    """Readable descriptors for a profile's document instances, display only.

    F-BRW-019: a panel that prints ``link_id`` next to a proposed value has
    not told the operator where that value came from. A descriptor names the
    evidence the way the operator named it ("Passport 2024"), and says whether
    that instance is the current one, superseded by a newer instance of the
    same type, or past its expiry date -- the distinction section 11 asks for
    when a person holds more than one passport.

    Deliberately **not** part of the binding hash and never written into the
    pending payload. A title is presentation: retitling a document must not
    silently invalidate a preview that draws on the same bytes, and a label
    must not become something a confirmation is checked against.
    """
    links = db.scalars(select(ProfileDocumentLink).where(
        ProfileDocumentLink.profile_id == profile.id,
        ProfileDocumentLink.workspace_id == profile.workspace_id)).all()
    current_types = {link.document_type for link in links if link.is_current}
    now = datetime.now(UTC)

    out: dict[str, dict] = {}
    for link in links:
        document = db.get(Document, link.document_id)
        readable = (document is not None
                    and document.workspace_id == profile.workspace_id)
        expires = _aware(document.expires_at) if readable else None

        if expires is not None and expires <= now:
            state = "expired"
        elif link.is_current:
            state = "current"
        elif link.document_type in current_types:
            state = "superseded"
        else:
            state = "not_current"

        out[link.id] = {
            "link_id": link.id,
            # An unreadable document is said to be unreadable rather than
            # given an invented label.
            "document_title": (document.title if readable else ""),
            "document_type": link.document_type,
            "role": link.role,
            "is_current": bool(link.is_current),
            "status": link.status,
            "state": state,
            "expires_at": expires.isoformat() if expires else None,
        }
    return out


def propose(db, *, profile, mappings: list[dict], target_kind: str,
            context: dict | None = None) -> dict:
    """Decide what may be filled. The single decision point for every surface.

    ``mappings`` is a list of ``{"target", "source_key", ...}``. Nothing is
    written and nothing is disclosed beyond the proposal itself.
    """
    from scaner.modules.profiles.router import _dec, _readiness

    if target_kind not in TARGET_KINDS:
        raise ApiError(422, "autofill.unknown_target_kind",
                       f"Unknown target kind: {target_kind}")

    readiness = {f["field_id"]: f for f in _readiness(db, profile)["fields"]}
    fields = db.scalars(select(ProfileField).where(
        ProfileField.profile_id == profile.id)).all()

    #: Display-only descriptors, so every refusal that turns on "which
    #: document instance" can name the instances instead of their identifiers.
    instances = describe_instances(db, profile=profile)

    proposed: dict[str, str] = {}
    blocked: list[dict] = []
    missing: list[str] = []
    #: Which document instance each proposed document-level value came from,
    #: so the caller can show provenance and so the check below can see
    #: whether one fill is drawing on two documents.
    provenance: dict[str, dict] = {}
    instances_used: dict[str, int] = {}

    for mapping in mappings:
        target = str(mapping.get("target", ""))
        if not target:
            continue

        # 1. Policy first. A forbidden target is refused before any value is
        #    even looked up, so a blocked field cannot leak through a timing
        #    or error-shape difference.
        record = field_policy.block_record(
            target, label=str(mapping.get("label", "")),
            field_type=str(mapping.get("field_type", "")))
        if record is not None:
            blocked.append(record)
            continue

        source_key = mapping.get("source_key")
        candidates = [f for f in fields if f.field_key == source_key]
        if not candidates:
            missing.append(target)
            continue

        # 2. Shared readiness. Verified alone is never sufficient.
        eligible = [f for f in candidates
                    if readiness.get(f.id, {}).get("eligible")]
        if not eligible:
            blocked.append({
                "target": target, "reason": "not_eligible",
                "category": "readiness",
                "explanation": readiness.get(candidates[0].id, {}).get(
                    "reasons", ["unverified"]),
                "policy": "shared_readiness"})
            continue

        # REC-06 addendum. A person may hold two passports, and both may be
        # perfectly eligible. Picking one silently is how two documents get
        # mixed into one form, so a document-level key with more than one
        # live instance is handed back to the operator rather than resolved
        # here. ``link_id`` on the mapping is the operator having chosen.
        requested_link = mapping.get("link_id") or ""
        if requested_link:
            eligible = [f for f in eligible if f.link_id == requested_link]
            if not eligible:
                blocked.append({
                    "target": target,
                    "reason": "document_instance_not_eligible",
                    "category": "provenance",
                    "instance": instances.get(requested_link),
                    "policy": "shared_readiness"})
                continue
        elif field_registry.is_document_field(str(source_key)) and \
                len({f.link_id for f in eligible}) > 1:
            blocked.append({
                "target": target, "reason": "multiple_document_instances",
                "category": "provenance",
                "explanation": sorted({f.link_id for f in eligible if f.link_id}),
                # The operator cannot resolve an ambiguity described only by
                # identifier, so the eligible instances are handed back
                # described. Choosing one is still the operator's act: the
                # chosen link_id comes back on the mapping.
                "choices": [instances[link] for link
                            in sorted({f.link_id for f in eligible if f.link_id})
                            if link in instances],
                "policy": "shared_readiness"})
            continue

        values = {_dec(f.value_encrypted) for f in eligible}
        if len(values) > 1:
            blocked.append({"target": target, "reason": "conflicting_values",
                            "category": "readiness",
                            "policy": "shared_readiness"})
            continue

        chosen = eligible[0]
        if chosen.link_id:
            instances_used[chosen.link_id] = instances_used.get(
                chosen.link_id, 0) + 1
            provenance[target] = {
                "link_id": chosen.link_id,
                "level": field_registry.level(str(source_key))}
        else:
            provenance[target] = {
                "link_id": "", "level": field_registry.level(str(source_key))}

        from scaner.modules.forms.router import transform
        proposed[target] = transform(
            _dec(eligible[0].value_encrypted),
            mapping.get("transform", "text"),
            mapping.get("option_map", {}))

    # One fill, one document instance. Two eligible passports can each be
    # filled from, but not in the same proposal and not without the operator
    # saying which -- "never combine values from different document instances
    # silently".
    if len(instances_used) > 1:
        for target in [t for t, p in provenance.items() if p["link_id"]]:
            blocked.append({
                "target": target, "reason": "mixed_document_instances",
                "category": "provenance",
                "explanation": sorted(instances_used),
                "choices": [instances[link] for link in sorted(instances_used)
                            if link in instances],
                "policy": "shared_readiness"})
            proposed.pop(target, None)
            provenance.pop(target, None)

    binding = _binding_hash({
        "profile": profile.id,
        "profile_version": profile.version,
        "target_kind": target_kind,
        "context": context or {},
        "proposed": proposed,
        "provenance": provenance,
    })
    return {"proposed": proposed, "blocked": blocked, "missing": missing,
            "provenance": provenance, "binding": binding,
            # Where each proposed value actually came from, said in words.
            # Outside the binding on purpose -- see describe_instances.
            "provenance_detail": {
                target: (instances.get(where["link_id"]) if where["link_id"]
                         else {"link_id": "", "state": "person",
                               "document_title": "", "document_type": "",
                               "role": "", "is_current": False,
                               "status": "", "expires_at": None})
                for target, where in provenance.items()},
            "instances": list(instances.values()),
            "target_kind": target_kind,
            "registry_version": field_registry.version(),
            "policy_version": "rec06"}


def create_pending(db, *, workspace_id: str, user_id: str, client: str,
                   profile_id: str, target_kind: str, binding: str,
                   proposed: dict, context: dict | None = None,
                   provenance: dict | None = None) -> str:
    """Record a single-use pending fill and return its nonce.

    The nonce is returned once; only its hash is stored, so a database reader
    cannot replay a pending fill.
    """
    nonce = secrets.token_urlsafe(24)
    payload = {"proposed": proposed, "context": context or {},
               "provenance": provenance or {}}
    sealed = encrypt_bytes(get_master_key(settings),
                           json.dumps(payload).encode("utf-8"))
    db.add(PendingFill(
        nonce_hash=hashlib.sha256(nonce.encode()).hexdigest(),
        workspace_id=workspace_id, user_id=user_id, client=client,
        target_kind=target_kind, profile_id=profile_id,
        binding_hash=binding, payload_encrypted=json.dumps(sealed),
        expires_at=datetime.now(UTC) + timedelta(seconds=PENDING_TTL_SECONDS)))
    db.commit()
    return nonce


def consume_pending(db, *, nonce: str, workspace_id: str, user_id: str,
                    binding: str, expect_client: str | None = None) -> dict:
    """Atomically consume a pending fill, or raise.

    The claim is a conditional UPDATE: only the caller whose statement flips
    ``consumed_at`` from NULL proceeds. Two concurrent confirmations of the
    same nonce cannot both succeed, and a replay after the first always fails.
    """
    digest = hashlib.sha256(nonce.encode()).hexdigest()
    row = db.scalar(select(PendingFill).where(
        PendingFill.nonce_hash == digest))
    if row is None:
        raise ApiError(409, "autofill.stale_preview",
                       "Preview not found, already used, or expired")
    if row.workspace_id != workspace_id or row.user_id != user_id:
        raise ApiError(409, "autofill.binding_mismatch",
                       "Preview belongs to a different user or workspace")
    if expect_client and row.client != expect_client:
        raise ApiError(409, "autofill.binding_mismatch",
                       "Preview was created by a different client")
    if _aware(row.expires_at) <= datetime.now(UTC):
        raise ApiError(409, "autofill.stale_preview", "Preview expired")
    if row.binding_hash != binding:
        # The target, profile or proposal changed between preview and
        # confirmation.
        raise ApiError(409, "autofill.binding_mismatch",
                       "Target or proposal changed since the preview")

    claimed = db.execute(
        update(PendingFill)
        .where(PendingFill.id == row.id, PendingFill.consumed_at.is_(None))
        .values(consumed_at=datetime.now(UTC))).rowcount
    if not claimed:
        db.rollback()
        raise ApiError(409, "autofill.replayed",
                       "This preview has already been confirmed")
    db.commit()

    sealed = json.loads(row.payload_encrypted)
    payload = json.loads(decrypt_bytes(get_master_key(settings), sealed))
    return payload


def confirm(db, *, nonce: str, binding: str, workspace_id: str, user_id: str,
            client: str, profile) -> dict:
    """Consume a pending fill and re-validate before releasing values.

    Revalidation matters: a field eligible at preview time may have been
    unverified, superseded or had its evidence withdrawn in the interval. The
    preview is not treated as an authorisation that outlives its own premise.
    """
    payload = consume_pending(db, nonce=nonce, workspace_id=workspace_id,
                              user_id=user_id, binding=binding,
                              expect_client=client)
    proposed = payload.get("proposed", {})
    context = payload.get("context", {})

    recomputed = propose(
        db, profile=profile,
        mappings=context.get("mappings", []),
        target_kind=context.get("target_kind", "browser_dom"),
        context=context.get("context", {}))

    # REC-04 carryover: approved values must not silently change between
    # preview and confirmation.
    #
    # REC-03 compared the two proposals field by field and released whatever
    # still matched, moving the rest into ``withdrawn``. That is a silent
    # change: the person approved one specific set of values on screen, and a
    # narrower set was filled without a fresh decision. Worse, a field whose
    # VALUE changed -- same target, different data -- also landed in
    # ``withdrawn`` while every other field went ahead, so a confirmation
    # could be partly honoured against a proposal nobody had seen.
    #
    # Any material difference now invalidates the whole preview. The
    # confirmation is already consumed (it is single-use), so the client must
    # preview again and the person must approve again, seeing what actually
    # changed.
    changes: list[dict] = []
    fresh = recomputed["proposed"]
    for target, value in proposed.items():
        if target not in fresh:
            changes.append({"target": target,
                            "change": "no_longer_eligible"})
        elif fresh[target] != value:
            # The reason, never the values: a diff of identity data does not
            # belong in an error payload or an audit record.
            changes.append({"target": target, "change": "value_changed"})
    for target in fresh:
        if target not in proposed:
            changes.append({"target": target, "change": "newly_eligible"})

    # REC-06 addendum. The same value can arrive from a different document
    # instance -- a second passport made current, the first superseded --
    # and a value-for-value comparison would not notice, because the
    # identifier may well be the same string. The provenance is part of what
    # the operator approved, so a change of instance invalidates the preview
    # exactly as a change of value does.
    previous_provenance = payload.get("provenance", {})
    for target, where in previous_provenance.items():
        now_from = recomputed["provenance"].get(target, {}).get("link_id", "")
        if now_from != where.get("link_id", ""):
            changes.append({"target": target,
                            "change": "document_instance_changed"})

    if changes:
        audit(db, "autofill.confirmation_invalidated", workspace_id, user_id,
              "profile", profile.id)
        db.commit()
        raise ApiError(
            409, "autofill.proposal_changed",
            "The approved values are no longer what this confirmation was "
            "given for, so nothing was filled. Preview again and approve the "
            "current proposal.",
            # Target names and the KIND of change only -- never the values on
            # either side, which are identity data.
            f"changes={json.dumps(changes)}; the confirmation has been "
            f"consumed and cannot be reused; no field was filled")

    audit(db, "autofill.confirmed", workspace_id, user_id, "profile",
          profile.id)
    db.commit()
    return {
        "approved_fields": dict(proposed),
        # The source of each released value, so a result summary can say what
        # was filled AND where it came from (F-BRW-019).
        "provenance_detail": {target: recomputed["provenance_detail"].get(target)
                              for target in proposed},
        # Kept in the response shape for clients built against REC-03; it is
        # now always empty, because a withdrawal invalidates the whole
        # confirmation instead of quietly shrinking it.
        "withdrawn": [],
        "blocked": recomputed["blocked"],
        "client": client,
        "automatic_submission": False,
        "note": ("Values are released for an explicit, user-initiated fill. "
                 "SCANER never submits a form and never marks a field "
                 "verified as a side effect of filling."),
    }


def invalidate_pending(db, *, nonce: str, workspace_id: str,
                       user_id: str) -> bool:
    """Consume a pending fill without releasing anything.

    Used when a preview must stop being valid before its TTL: the page
    navigated, the form changed, or the client gave up. The row is marked
    consumed by the same conditional UPDATE confirmation uses, so an
    invalidation races a confirmation safely -- exactly one of them wins, and
    if invalidation wins the confirmation then fails as replayed.

    Returns True when this call was the one that consumed it. A nonce that
    does not exist, belongs to someone else, or was already consumed returns
    False rather than raising, so a caller cannot use the error to discover
    which nonces are real.
    """
    digest = hashlib.sha256(nonce.encode()).hexdigest()
    row = db.scalar(select(PendingFill).where(
        PendingFill.nonce_hash == digest))
    if row is None or row.workspace_id != workspace_id \
            or row.user_id != user_id:
        return False
    claimed = db.execute(
        update(PendingFill)
        .where(PendingFill.id == row.id, PendingFill.consumed_at.is_(None))
        .values(consumed_at=datetime.now(UTC))).rowcount
    if claimed:
        audit(db, "autofill.preview_invalidated", workspace_id, user_id,
              "pending_fill", row.id)
    db.commit()
    return bool(claimed)


def purge_expired(db) -> int:
    """Remove pending fills past expiry so decrypted-at-rest payloads do not
    linger beyond their short life."""
    now = datetime.now(UTC)
    rows = [r for r in db.scalars(select(PendingFill)).all()
            if _aware(r.expires_at) <= now]
    for row in rows:
        db.delete(row)
    if rows:
        db.commit()
    return len(rows)
