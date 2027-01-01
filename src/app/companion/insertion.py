"""Deciding whether to insert, inserting, and proving what happened.

Section 7 of the brief, and the half of F-DESK-001/002/003 that is not about
UI Automation plumbing. Three rules shape this module:

1. **A preview is bound to one control in one window.** Profile, source
   version, process, window, control identity and the approved value are all
   part of the binding. Focus moves, the window closes, the control is
   replaced: the binding no longer matches and nothing is written.

2. **Unknown fails closed.** A control whose password state, writability or
   supported patterns cannot be read is refused. The previous implementation
   read ``is_password`` with ``getattr`` off a dictionary, which is False for
   every dictionary ever written, and then typed into whatever it found.

3. **An insertion is proved by reading the control back.** Not by the absence
   of an exception. "Do not treat unsupported controls as successfully
   inserted" is the brief's phrasing; read-back is how this module knows.

The field policy is the server's, fetched and compiled here only so the panel
can mark fields before the operator acts. The server applies it again at
preview and at confirm, and that application -- not this one -- is the
control.
"""
from __future__ import annotations

import re
import time

from . import uia
from .adapter import control_identity

#: Categories the shared policy blocks outright. Mirrored here only to give
#: the operator a reason; the patterns themselves come from the server.
POLICY_EXPLANATIONS = {
    "credential": "Passwords and security credentials are never filled.",
    "one_time_code": "One-time codes are never filled.",
    "captcha": "CAPTCHA responses are never filled.",
    "signature": "Signature fields are never filled; software never signs.",
    "legal_acceptance": ("Consent and legally binding declarations are never "
                         "accepted on your behalf."),
}


class Policy:
    """The server's field policy, compiled for local marking."""

    def __init__(self, published: dict | None):
        self.version = ""
        self.loaded = False
        self.rules: list[tuple[str, re.Pattern, str]] = []
        self.blocked_types: set[str] = set()
        if not published:
            return
        self.version = str(published.get("policy_version", ""))
        self.blocked_types = {str(t).lower()
                              for t in published.get("blocked_field_types", [])}
        compiled, failed = [], 0
        for rule in published.get("blocked_patterns", []):
            try:
                compiled.append((
                    str(rule.get("category", "blocked")),
                    re.compile(str(rule.get("pattern", "")), re.IGNORECASE),
                    str(rule.get("explanation", ""))))
            except re.error:
                failed += 1
        self.rules = compiled
        # A partially compiled policy is not a policy. Saying so lets the
        # panel refuse bulk actions instead of marking some fields safe that
        # the server would refuse.
        self.loaded = bool(compiled) and failed == 0

    def verdict(self, text: str, control_type: str = "") -> tuple[str, str]:
        """``("", "")`` when nothing matched, else ``(category, reason)``."""
        if str(control_type).lower() in self.blocked_types:
            return "signature", POLICY_EXPLANATIONS["signature"]
        haystack = " ".join(part for part in (text, control_type) if part)
        for category, pattern, explanation in self.rules:
            if pattern.search(haystack):
                return category, explanation or POLICY_EXPLANATIONS.get(
                    category, "Blocked by the shared field policy.")
        return "", ""


def classify_control(control, policy: Policy) -> dict:
    """Whether this control may receive a value at all, and why not.

    Ordered so that the most serious refusals are reported first and nothing
    further is asked of a control we have already refused. Every branch
    returns a named reason; there is no path that returns "fine" by default.
    """
    if not policy.loaded:
        return _no("policy_not_loaded",
                   "SCANER could not load the shared field policy, so no "
                   "field can be marked safe to fill.")

    if uia.on_secure_desktop():
        return _no("secure_desktop",
                   "A Windows security prompt is on screen. SCANER never "
                   "types into one.")

    process = getattr(control, "process_name", "") or ""
    if process and process.lower() in uia.PROTECTED_PROCESSES:
        return _no("protected_process",
                   f"{process} owns a Windows authentication surface.")

    if getattr(control, "is_password", True):
        return _no("password_control",
                   "The control is a password field.")

    name = getattr(control, "name", "") or ""
    help_text = getattr(control, "help_text", "") or ""
    automation_id = getattr(control, "automation_id", "") or ""
    category, reason = policy.verdict(
        " ".join([name, help_text, automation_id]),
        getattr(control, "control_type", ""))
    if category:
        return _no(f"policy_{category}", reason, category=category)

    # What the control *is* comes before what state it is in. Both refuse,
    # but the order changes what the operator is told: a Submit button was
    # being reported as "read-only", which is true and useless. It is a
    # button, and that is the answer.
    control_type = str(getattr(control, "control_type", "") or "")
    if control_type and control_type not in uia.INSERTABLE_CONTROL_TYPES \
            and control_type != "Unknown":
        return _no("unsupported_control_type",
                   f"SCANER does not fill a {control_type} control.")

    if not getattr(control, "enabled", False):
        return _no("disabled", "The control is disabled.")
    if getattr(control, "read_only", True):
        return _no("read_only", "The control is read-only.")
    if getattr(control, "offscreen", True):
        return _no("offscreen", "The control is not on screen.")

    if not (control.supports("value") or control.supports("legacy")):
        return _no("no_insertion_pattern",
                   "The control offers no pattern SCANER can write through.")

    process_id = int(getattr(control, "process_id", 0) or 0)
    if process_id and not uia.process_is_accessible(process_id):
        # Usually an elevated target. Reported, never worked around: asking
        # for elevation the companion does not need is out of scope and
        # bypassing integrity levels is forbidden.
        return _no("target_process_not_accessible",
                   "That application runs with higher privileges than "
                   "SCANER, so SCANER cannot type into it.")

    return {"insertable": True, "reason": "", "explanation": "",
            "category": ""}


def _no(reason: str, explanation: str, category: str = "") -> dict:
    return {"insertable": False, "reason": reason,
            "explanation": explanation, "category": category}


def bind(control, *, profile_id: str, profile_version, source_key: str,
         registry_version: str) -> dict:
    """What the confirmation will be checked against."""
    identity = control_identity(control)
    return {
        "profile_id": profile_id,
        "profile_version": profile_version,
        "registry_version": registry_version,
        "source_key": source_key,
        "control": identity,
        "foreground_window": uia.foreground_window(),
    }


def identity_matches(previous: dict, current: dict) -> list[str]:
    """Which parts of the target's identity changed, if any."""
    return [key for key in ("runtime_id", "process_id", "window_handle",
                            "control_type", "automation_id", "class_name")
            if str(previous.get(key, "")) != str(current.get(key, ""))]


def insert(control, value: str, *, binding: dict, policy: Policy,
           allow_overwrite: bool = False) -> dict:
    """Insert one approved value, or report exactly why nothing happened.

    Every refusal below has an observed cause. None of them is a guess, and
    none of them returns a filled result.
    """
    result = {"filled": False, "reason": "", "explanation": "",
              "read_back": "", "source_key": binding.get("source_key", "")}

    current = control_identity(control)
    changed = identity_matches(binding.get("control", {}), current)
    if changed:
        result.update(reason="target_changed",
                      explanation=("The focused control is not the one you "
                                   "previewed (" + ", ".join(changed) + ")."))
        return result

    if uia.foreground_window() != binding.get("foreground_window"):
        result.update(reason="window_changed",
                      explanation="A different window is in front now.")
        return result

    verdict = classify_control(control, policy)
    if not verdict["insertable"]:
        result.update(reason=verdict["reason"],
                      explanation=verdict["explanation"])
        return result

    existing = control.read_value()
    if existing and not allow_overwrite:
        result.update(reason="already_filled", read_back=existing,
                      explanation=("The control already holds a value. SCANER "
                                   "does not overwrite without your "
                                   "approval."))
        return result

    try:
        control.set_value(value)
    except Exception as exc:                               # noqa: BLE001
        result.update(reason="insertion_failed",
                      explanation=str(exc) or type(exc).__name__)
        return result

    # The only evidence that counts. Read it more than once before calling it
    # a failure: a Win32 EDIT answers immediately, but a control drawn by an
    # application's own toolkit reports through a provider that updates after
    # the fact -- a Chromium input measured here returned the old value at
    # 0 ms and the new one at 50 ms. Reading once declared a successful
    # insertion failed, which is the one kind of wrong answer this function
    # exists to avoid. The loop is bounded and still fails closed: if the
    # value never appears, the result is "not_accepted" exactly as before.
    # (F-QI-003)
    read_back = control.read_value()
    deadline = time.monotonic() + 0.6
    while read_back != value and time.monotonic() < deadline:
        time.sleep(0.05)
        read_back = control.read_value()
    result["read_back"] = read_back
    if read_back != value:
        result.update(
            reason="not_accepted",
            explanation=("The control did not take the value. It is reported "
                         "as failed, not filled."))
        return result

    result["filled"] = True
    return result
