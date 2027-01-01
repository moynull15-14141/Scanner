"""Local multi-factor authentication (TOTP).

Resolves F-SEC-003. The PRD requires MFA under C35 and no implementation
existed in ``identity_access``.

Why TOTP, and why implemented here
----------------------------------
SCANER is local-first and must work with no network: SMS and email codes are
therefore not options, and neither is a hosted identity provider. RFC 6238
TOTP works entirely offline, is supported by every common authenticator app,
and needs no new dependency -- it is HMAC-SHA1 over a counter, which the
standard library already provides. REC-03 forbids adding dependencies, so it
is implemented here rather than by pulling in ``pyotp``.

Security properties
-------------------
* The shared secret is encrypted at rest with the document master key, so a
  database reader cannot mint codes.
* Recovery codes are stored only as salted hashes and are single-use.
* Verification accepts a +/- 1 step window for clock skew, and no more.
* Replay within a step is refused: a code already used is not accepted again.
* Failed attempts are counted and throttled.
* A session that has not satisfied the second factor is marked
  ``mfa_satisfied = False`` and is refused everywhere except the endpoints
  needed to complete or recover MFA.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from datetime import UTC, datetime

from sqlalchemy import select

from scaner.core.config import settings
from scaner.core.crypto import decrypt_bytes, encrypt_bytes, get_master_key
from scaner.core.errors import ApiError
from scaner.db.models import UserMfa
from scaner.modules.identity_access.service import audit

STEP_SECONDS = 30
DIGITS = 6
#: Accept the neighbouring steps only. A wider window multiplies the chance of
#: a guessed or replayed code being accepted.
SKEW_STEPS = 1
MAX_FAILED_ATTEMPTS = 8
RECOVERY_CODE_COUNT = 10

ISSUER = "SCANER"


# --------------------------------------------------------------------------
# TOTP primitives (RFC 6238 / RFC 4226)
# --------------------------------------------------------------------------

def generate_secret() -> str:
    """A fresh base32 secret, the format authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _hotp(secret_b32: str, counter: int) -> str:
    padding = "=" * (-len(secret_b32) % 8)
    key = base64.b32decode(secret_b32.upper() + padding)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10 ** DIGITS)).zfill(DIGITS)


def totp_at(secret_b32: str, when: float | None = None) -> str:
    """The code for a moment in time; also used by tests to be deterministic."""
    moment = time.time() if when is None else when
    return _hotp(secret_b32, int(moment // STEP_SECONDS))


def verify_totp(secret_b32: str, code: str, when: float | None = None
                ) -> int | None:
    """Return the matching counter, or ``None``.

    The counter is returned (not just a boolean) so the caller can refuse a
    code that has already been used within its own step.
    """
    if not code or not code.strip().isdigit():
        return None
    supplied = code.strip()
    moment = time.time() if when is None else when
    current = int(moment // STEP_SECONDS)
    for drift in range(-SKEW_STEPS, SKEW_STEPS + 1):
        # compare_digest: constant time, so a near-miss is not distinguishable
        # from a far-miss by timing.
        if hmac.compare_digest(_hotp(secret_b32, current + drift), supplied):
            return current + drift
    return None


def provisioning_uri(secret_b32: str, account: str) -> str:
    """``otpauth://`` URI for enrolment in an authenticator app."""
    from urllib.parse import quote
    label = quote(f"{ISSUER}:{account}", safe="")
    return (f"otpauth://totp/{label}?secret={secret_b32}"
            f"&issuer={quote(ISSUER)}&algorithm=SHA1"
            f"&digits={DIGITS}&period={STEP_SECONDS}")


# --------------------------------------------------------------------------
# Recovery codes
# --------------------------------------------------------------------------

def _hash_recovery(code: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


def generate_recovery_codes() -> tuple[list[str], str]:
    """Return ``(plain_codes, serialised_hashes)``. Plain codes shown once."""
    salt = secrets.token_hex(16)
    codes = ["-".join(secrets.token_hex(2).upper() for _ in range(3))
             for _ in range(RECOVERY_CODE_COUNT)]
    stored = {"salt": salt,
              "hashes": [_hash_recovery(c, salt) for c in codes],
              "used": []}
    return codes, json.dumps(stored)


def _recovery_state(record: UserMfa) -> dict:
    """The stored recovery material, as a mapping, whatever is on disk.

    The column's default is the string ``"[]"`` (models.py, migration
    b2c3d4e5f6a7), so a record that exists but has never been confirmed
    holds a JSON *list* where the rest of this module expects a mapping.
    ``status()`` called ``.get`` on it and raised AttributeError, which the
    API returned as HTTP 500 for any account part-way through enrolment
    (F-MFA-002). REC-03's tests never asked for the status while an
    enrolment was pending, so nothing caught it; the Phase M enrolment panel
    asks for exactly that, immediately after starting one.
    """
    try:
        stored = json.loads(record.recovery_hashes_json or "{}")
    except json.JSONDecodeError:
        return {}
    return stored if isinstance(stored, dict) else {}


def _consume_recovery(record: UserMfa, code: str) -> bool:
    stored = _recovery_state(record)
    salt = stored.get("salt", "")
    if not salt:
        return False
    digest = _hash_recovery(code.strip().upper(), salt)
    if digest not in stored.get("hashes", []) or digest in stored.get("used", []):
        return False
    stored.setdefault("used", []).append(digest)   # single use
    record.recovery_hashes_json = json.dumps(stored)
    return True


# --------------------------------------------------------------------------
# Secret storage
# --------------------------------------------------------------------------

def _seal(secret_b32: str) -> str:
    return json.dumps(encrypt_bytes(get_master_key(settings),
                                    secret_b32.encode("utf-8")))


def _open(record: UserMfa) -> str:
    return decrypt_bytes(get_master_key(settings),
                         json.loads(record.secret_encrypted)).decode("utf-8")


# --------------------------------------------------------------------------
# Enrolment and verification
# --------------------------------------------------------------------------

def get_record(db, user_id: str) -> UserMfa | None:
    return db.scalar(select(UserMfa).where(UserMfa.user_id == user_id))


def is_enabled(db, user_id: str) -> bool:
    record = get_record(db, user_id)
    return record is not None and record.status == "active"


def begin_enrollment(db, *, user_id: str, username: str,
                     workspace_id: str | None = None) -> dict:
    """Start enrolment. The factor is not active until a code is confirmed."""
    record = get_record(db, user_id)
    if record is not None and record.status == "active":
        raise ApiError(409, "mfa.already_enrolled",
                       "Multi-factor authentication is already enabled. "
                       "Reset it before enrolling again.")
    secret = generate_secret()
    if record is None:
        record = UserMfa(user_id=user_id)
        db.add(record)
    record.method = "totp"
    record.secret_encrypted = _seal(secret)
    record.status = "pending"
    record.failed_attempts = 0
    record.confirmed_at = None
    db.flush()
    audit(db, "mfa.enrollment_started", workspace_id, user_id, "user", user_id)
    db.commit()
    return {"secret": secret,
            "provisioning_uri": provisioning_uri(secret, username),
            "digits": DIGITS, "period_seconds": STEP_SECONDS,
            "algorithm": "SHA1",
            "note": ("Enrolment is not complete until a generated code is "
                     "confirmed. The secret is shown once.")}


def confirm_enrollment(db, *, user_id: str, code: str,
                       workspace_id: str | None = None) -> dict:
    """Activate the factor and issue single-use recovery codes."""
    record = get_record(db, user_id)
    if record is None or record.status == "active":
        raise ApiError(409, "mfa.not_enrolling",
                       "No enrolment is in progress")
    counter = verify_totp(_open(record), code)
    if counter is None:
        record.failed_attempts += 1
        db.commit()
        raise ApiError(401, "mfa.invalid_code", "That code is not valid")
    codes, stored = generate_recovery_codes()
    record.status = "active"
    record.failed_attempts = 0
    record.confirmed_at = datetime.now(UTC)
    # The code that activated the factor is spent: it must not then also
    # satisfy a session (F-SEC-009).
    record.last_counter = counter
    record.last_verified_at = datetime.now(UTC)
    record.recovery_hashes_json = stored
    audit(db, "mfa.enabled", workspace_id, user_id, "user", user_id)
    db.commit()
    return {"enabled": True, "recovery_codes": codes,
            "note": ("Store these recovery codes now. Each works once and "
                     "they are not recoverable: only their hashes are kept.")}


def verify(db, *, user_id: str, code: str, workspace_id: str | None = None
           ) -> dict:
    """Verify a TOTP code or a recovery code. Throttled; replay refused."""
    record = get_record(db, user_id)
    if record is None or record.status != "active":
        raise ApiError(409, "mfa.not_enabled",
                       "Multi-factor authentication is not enabled")
    if record.failed_attempts >= MAX_FAILED_ATTEMPTS:
        raise ApiError(429, "mfa.locked_out",
                       "Too many failed attempts. Use a recovery code or ask "
                       "an administrator to reset the second factor.")

    counter = verify_totp(_open(record), code)
    if counter is not None:
        # Refuse replay of a code already consumed.
        #
        # F-SEC-009: this used to derive the previous step from
        # ``last_verified_at`` -- the wall-clock moment of the last success --
        # and compare it with the counter the code matched. Those are not the
        # same thing once SKEW_STEPS allows drift: a code for step N+1
        # presented during step N matches counter N+1 but is recorded at step
        # N, so int(last/STEP) == counter is false and the code can be
        # replayed for the rest of the window. The counter that was consumed
        # is now stored and compared directly.
        last_counter = getattr(record, "last_counter", None)
        if last_counter is not None and counter <= last_counter:
            record.failed_attempts += 1
            db.commit()
            raise ApiError(401, "mfa.code_already_used",
                           "That code has already been used. Wait for the "
                           "next one.")
        record.failed_attempts = 0
        record.last_counter = counter
        record.last_verified_at = datetime.now(UTC)
        audit(db, "mfa.verified", workspace_id, user_id, "user", user_id)
        db.commit()
        return {"verified": True, "method": "totp"}

    if _consume_recovery(record, code):
        record.failed_attempts = 0
        record.last_verified_at = datetime.now(UTC)
        audit(db, "mfa.recovery_code_used", workspace_id, user_id,
              "user", user_id)
        db.commit()
        return {"verified": True, "method": "recovery_code",
                "note": "That recovery code is now spent."}

    record.failed_attempts += 1
    audit(db, "mfa.failed", workspace_id, user_id, "user", user_id)
    db.commit()
    raise ApiError(401, "mfa.invalid_code", "That code is not valid")


def reset(db, *, user_id: str, actor_id: str,
          workspace_id: str | None = None) -> dict:
    """Disable the factor. Administrator action; always audited."""
    record = get_record(db, user_id)
    if record is None:
        return {"reset": False, "reason": "not_enrolled"}
    db.delete(record)
    audit(db, "mfa.reset", workspace_id, actor_id, "user", user_id)
    db.commit()
    return {"reset": True}


def status(db, user_id: str) -> dict:
    record = get_record(db, user_id)
    if record is None:
        return {"enabled": False, "state": "not_enrolled", "method": None}
    stored = _recovery_state(record)
    remaining = len(stored.get("hashes", [])) - len(stored.get("used", []))
    return {"enabled": record.status == "active", "state": record.status,
            "method": record.method,
            "recovery_codes_remaining": max(0, remaining),
            "locked_out": record.failed_attempts >= MAX_FAILED_ATTEMPTS,
            "confirmed_at": record.confirmed_at.isoformat()
            if record.confirmed_at else None}
