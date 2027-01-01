"""Field matching for the Windows companion, from the canonical registry.

This module answers one question: given a Windows control, which SCANER field
does it look like? It deliberately answers nothing else.

In particular it does **not** decide whether a value may be reused. That is
the backend's shared readiness service, reached through
:mod:`companion.service`, and F-DESK-004 was this module deciding it locally
-- a private ``BLOCKED`` regex and a private alias table, so a value the
browser refused could be inserted by the desktop. The regex is gone, the
alias table is gone, and what remains here is matching.

The matching rules are the browser matcher's rules, not rules like them:
same registry, same tiers, same generic-alias discount, same disqualifiers,
same refusal to resolve a tie. ``tests/test_parity.py`` runs both
implementations over the same labels and compares the results, because
"equivalent" asserted in a docstring is how they diverged in the first place.
"""
from __future__ import annotations

import re
import unicodedata

from .shared import registry

#: Attribute signals are weaker evidence than a visible label, by the registry's
#: own penalty. On Windows the "label" is the control's Name or its help text;
#: the AutomationId and class name are the attributes.
LABEL_KINDS = ("label",)


def registry_version() -> str:
    return str(registry()["registry_version"])


def _fields() -> dict:
    return registry()["fields"]


def aliases(field_key: str) -> list[str]:
    entry = _fields().get(field_key)
    if not entry:
        return []
    return list(entry["aliases"]["en"]) + list(entry["aliases"]["bn"])


def all_aliases() -> dict[str, list[str]]:
    return {key: aliases(key) for key in _fields()}


def level(field_key: str) -> str:
    entry = _fields().get(field_key)
    return entry["level"] if entry else "person"


def is_document_field(field_key: str) -> bool:
    return level(field_key) == "document"


def confidence_tiers() -> dict:
    return dict(registry()["confidence"])


def normalise(text: str) -> str:
    """Exactly what ``fields.js`` does, in Python.

    Deliberately a port and not an improvement. An earlier version of this
    function folded every punctuation mark to a space and was, on its own
    terms, tidier -- but it made "Passport No." an exact alias match where
    the browser saw only a token match, so the same label scored 0.95 on the
    desktop and 0.85 in the browser. The parity test caught it. Whatever the
    two surfaces do, they do it identically; changes belong in both, and the
    test will say so.
    """
    text = unicodedata.normalize("NFC", str(text or ""))
    text = re.sub(r"[\u00a0\s]+", " ", text)
    text = re.sub(r"[*:?()\[\]]", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


#: Characters that end a token in both matchers: anything that is not a Latin
#: alphanumeric or a Bangla codepoint.
_BOUNDARY = r"[^a-z0-9\u0980-\u09ff]"


def token_match(text: str, alias: str) -> bool:
    """Whole-token containment, never substring -- the browser's rule, ported.

    A substring rule was tried in the browser and removed: "nickname" and
    "username" both contain "name", so a person's legal name landed in a
    login box. Latin word boundaries do not apply to Bangla, so the token
    edges are spelled out instead of relying on ``\b``.
    """
    if not text or not alias:
        return False
    escaped = re.escape(alias).replace(r"\ ", r"[\s_\-]+")
    pattern = "(^|" + _BOUNDARY + ")" + escaped + "($|" + _BOUNDARY + ")"
    return re.search(pattern, text, re.IGNORECASE) is not None


def disqualified(field_key: str, signals: list[dict]) -> bool:
    """A disqualifying word in any one signal, as the browser checks it.

    Per signal, not across the joined text: joining "company" and "name" from
    two different signals would disqualify a field neither signal did.
    """
    words = _fields().get(field_key, {}).get("disqualifiers", [])
    if not words:
        return False
    return any(word in signal.get("text", "")
               for signal in signals for word in words)


def match_signals(signals: list[dict]) -> dict:
    """Map signals to a source key, or report that it will not choose.

    Returns ``{"source_key", "confidence", "basis", "candidates",
    "ambiguous"}``. ``source_key`` is ``None`` when nothing matched or when
    two keys matched equally well -- an ambiguous match is returned with its
    candidates so the operator can pick, never resolved here.
    """
    tiers = confidence_tiers()
    prepared = [{"kind": s.get("kind", "attribute"),
                 "text": normalise(s.get("text", ""))}
                for s in signals if s.get("text")]
    generic = {normalise(a) for a in registry()["generic_aliases"]}

    hits: dict[str, dict] = {}
    for signal in prepared:
        for key in _fields():
            for alias in aliases(key):
                normalised_alias = normalise(alias)
                if signal["text"] == normalised_alias:
                    score, how = tiers["exact_label"], "exact"
                elif token_match(signal["text"], normalised_alias):
                    score, how = tiers["token_label"], "token"
                else:
                    continue
                if disqualified(key, prepared):
                    continue
                if normalised_alias in generic:
                    score *= tiers["generic_alias_weight"]
                if signal["kind"] not in LABEL_KINDS:
                    score -= tiers["non_label_signal_penalty"]
                existing = hits.get(key)
                if existing is None or score > existing["confidence"]:
                    hits[key] = {
                        "confidence": round(score, 4),
                        "basis": f'{how} match on {signal["kind"]} '
                                 f'"{signal["text"]}"'}

    if not hits:
        return {"source_key": None, "confidence": 0.0, "basis": "no match",
                "candidates": [], "ambiguous": False}

    ranked = sorted(hits.items(), key=lambda item: -item[1]["confidence"])
    best_key, best = ranked[0]
    tied = [key for key, hit in ranked
            if abs(hit["confidence"] - best["confidence"]) < 1e-9]
    if len(tied) > 1:
        return {"source_key": None, "confidence": tiers["ambiguous"],
                "basis": "two fields match equally well",
                "candidates": sorted(tied), "ambiguous": True}
    return {"source_key": best_key, "confidence": best["confidence"],
            "basis": best["basis"], "candidates": [key for key, _ in ranked],
            "ambiguous": False}


def signals_for(control) -> list[dict]:
    """The evidence a Windows control offers about what it is for.

    Name and help text are what the operator reads, so they count as labels.
    AutomationId and class name are developer strings: real evidence, weaker,
    and discounted by the registry's own penalty.
    """
    return [
        {"kind": "label", "text": getattr(control, "name", "")},
        {"kind": "label", "text": getattr(control, "help_text", "")},
        {"kind": "attribute", "text": getattr(control, "automation_id", "")},
        {"kind": "attribute", "text": getattr(control, "class_name", "")},
    ]


def match_control(control) -> dict:
    return match_signals(signals_for(control))


class SyntheticControl:
    """A stand-in for a Windows control, for tests and for the dry-run path.

    Kept from the previous implementation because the tests that use it are
    worth keeping; it now carries the identity fields the insertion path
    binds to, so a synthetic run exercises the same code as a real one.
    """

    def __init__(self, name, control_type="Edit", value="", *,
                 is_password=False, enabled=True, read_only=False,
                 automation_id="", class_name="", help_text="",
                 runtime_id="synthetic", process_id=0, window_handle=0,
                 patterns=("value",), offscreen=False):
        self.name = name
        self.control_type = control_type
        self.value = value
        self.is_password = is_password
        self.enabled = enabled
        self.read_only = read_only
        self.automation_id = automation_id
        self.class_name = class_name
        self.help_text = help_text
        self.runtime_id = runtime_id
        self.process_id = process_id
        self.window_handle = window_handle
        self.patterns_supported = tuple(patterns)
        self.offscreen = offscreen

    # -- the parts the insertion path calls -------------------------------
    def patterns(self) -> list[str]:
        return list(self.patterns_supported)

    def supports(self, pattern: str) -> bool:
        return pattern in self.patterns_supported

    def read_value(self) -> str:
        return self.value

    def set_value(self, value: str) -> None:
        if not self.supports("value"):
            raise RuntimeError("control does not support ValuePattern")
        if self.read_only or not self.enabled:
            raise RuntimeError("control is not writable")
        self.value = value

    def identity(self) -> dict:
        return control_identity(self)


def control_identity(control) -> dict:
    """What a preview is bound to: this control, in this window, right now.

    Runtime id alone is not enough -- it is only unique while the element
    lives -- so the process and window are part of the identity too. A
    control that matches on all three is the control the operator was looking
    at; anything else is a different target and the insertion is refused.
    """
    return {
        "runtime_id": str(getattr(control, "runtime_id", "")),
        "process_id": int(getattr(control, "process_id", 0) or 0),
        "window_handle": int(getattr(control, "window_handle", 0) or 0),
        "control_type": str(getattr(control, "control_type", "")),
        "automation_id": str(getattr(control, "automation_id", "")),
        "class_name": str(getattr(control, "class_name", "")),
        "name": str(getattr(control, "name", "")),
    }
