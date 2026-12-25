"""Which fields autofill may never touch.

Resolves the Universal Autofill Safety Correction (REC-03 section 7) and the
defect it uncovered, registered as **F-SEC-007**.

The defect
----------
The previous rule was a single expression::

    BLOCKED = re.compile(r"password|otp|captcha|signature|pin", re.I)

It did not match *consent*, *declaration*, *agreement*, *acceptance* or
*terms*. The REC-02 verification workflow mapped a verified profile value
``consent_given`` onto a form target named ``consent`` and asserted only that
an **unverified** field was blocked -- so the consent checkbox was proposed and
filled, and the run still reported success.

That is a policy violation, not a cosmetic gap. A consent or declaration field
is a legally binding act by a person. Software may present it; it must never
assert it on the person's behalf, however confidently the underlying value was
verified. "The profile says consent_given=yes" is not consent: it is a record
that consent was given somewhere else, at some other time, for some other
purpose.

The rule
--------
Classification is by category so that a block can be *explained* rather than
reported as an opaque "blocked_field_type". Matching is deliberately broad and
applies to the target name, any label and any declared field type, because a
false block merely asks a person to type a value themselves, whereas a false
allow forges a signature or a legal declaration.

This module is the single policy used by native PDF forms, flat-form overlays,
the browser contract and the desktop contract, so the four cannot drift apart.
"""
from __future__ import annotations

import re

#: Category -> (pattern, why it is refused).
#:
#: Ordered most-specific first so the reported category is the useful one.
#: ``\b`` is wrong here: Python treats ``_`` as a word character, so
#: ``\botp\b`` does NOT match ``otp_code``. Field names are overwhelmingly
#: snake_case, so the boundary must treat ``_`` as a separator.
_L = r"(?<![A-Za-z0-9])"   # left token boundary
_R = r"(?![A-Za-z0-9])"    # right token boundary


def _tok(word: str) -> str:
    """A pattern matching ``word`` as a whole token, underscores included."""
    return _L + word + _R


CATEGORIES: list[tuple[str, re.Pattern, str]] = [
    ("credential", re.compile(
        r"pass[\W_]*(word|phrase)|" + _tok("pwd") + r"|" + _tok("pin") + r"|"
        r"passcode|secret|security[\W_]*(code|question|answer)|"
        + _tok("cvv") + r"|" + _tok("cvc") + r"|"
        r"card[\W_]*(number|verification)|credential|private[\W_]*key|"
        r"api[\W_]*key|" + _tok("token"), re.I),
     "Credentials are never autofilled."),

    ("one_time_code", re.compile(
        _tok("otp") + r"|" + _tok("totp") + r"|one[\W_]*time|"
        + _tok("2fa") + r"|two[\W_]*factor|mfa[\W_]*code|"
        r"verification[\W_]*code|auth(entication)?[\W_]*code|"
        r"sms[\W_]*code", re.I),
     "One-time codes must be entered by the person, every time."),

    ("captcha", re.compile(r"captcha|recaptcha|hcaptcha|human[\W_]*verif", re.I),
     "A CAPTCHA exists to prove a human is present; filling it defeats it."),

    ("signature", re.compile(
        r"signature|signed[\W_]*by|" + _tok(r"sign(ature)?") +
        r"|" + _tok(r"initials?") + r"|e[\W_]*sign", re.I),
     "A signature is a personal act and is never produced by software."),

    ("legal_acceptance", re.compile(
        r"consent|declaration|declare|agree(ment|d)?|accept(ance|ed)?|"
        r"terms|conditions|t&c|privacy[\W_]*policy|authoris|authoriz|"
        r"undertak|affirm|certif|attest|acknowledg|oath|sworn|"
        r"i[\W_]*confirm|confirm[\W_]*that|opt[\W_]*in", re.I),
     "Consent, declarations and acceptances are legally binding acts by a "
     "person. SCANER presents them; it never asserts them."),
]

#: Field types that are a legal act regardless of the field's name.
BLOCKED_FIELD_TYPES = {"/Sig", "signature"}

#: Normal interactive controls that remain supported. A checkbox is only
#: refused when its *name* falls into a blocked category above -- plain
#: non-sensitive checkboxes and radios are allowed.
ALLOWED_INTERACTIVE_TYPES = {"/Btn", "/Ch", "checkbox", "radio", "select"}

#: Retained for callers that only need the old boolean behaviour.
BLOCKED = re.compile("|".join(p.pattern for _, p, _ in CATEGORIES), re.I)


def classify(target: str, *, label: str = "", field_type: str = ""
             ) -> tuple[str, str] | None:
    """Return ``(category, reason)`` when a target must not be filled.

    ``None`` means the field carries no policy objection. Eligibility of the
    *value* is a separate question, answered by the readiness service.
    """
    if field_type and str(field_type).strip() in BLOCKED_FIELD_TYPES:
        return ("signature",
                "The field is a signature field; software never signs.")
    haystack = " ".join(str(part) for part in (target, label, field_type) if part)
    for category, pattern, reason in CATEGORIES:
        if pattern.search(haystack):
            return category, reason
    return None


def is_blocked(target: str, *, label: str = "", field_type: str = "") -> bool:
    """True when policy forbids filling ``target``."""
    return classify(target, label=label, field_type=field_type) is not None


def block_record(target: str, *, label: str = "", field_type: str = ""
                 ) -> dict | None:
    """A structured block entry for an API response, or ``None``."""
    verdict = classify(target, label=label, field_type=field_type)
    if verdict is None:
        return None
    category, reason = verdict
    return {"target": target, "reason": "blocked_field_type",
            "category": category, "explanation": reason,
            "policy": "universal_autofill_safety"}
