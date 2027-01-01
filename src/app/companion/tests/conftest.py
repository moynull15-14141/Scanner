"""Make ``companion`` importable and give the tests a stand-in SCANER."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest                                              # noqa: E402

from companion import insertion                            # noqa: E402

def _published_policy() -> dict:
    """The policy the server actually publishes, not a look-alike.

    The companion's marking is only worth testing against the real thing.
    If the backend cannot be imported the tests say so rather than quietly
    falling back to a hand-written policy that might be kinder than the
    server's.
    """
    sys.path.insert(
        0, str(Path(__file__).resolve().parents[3] / "backend" / "src"))
    from scaner.modules.forms import field_policy
    return {
        "blocked_categories": [{"category": c, "explanation": why}
                               for c, _, why in field_policy.CATEGORIES],
        "blocked_patterns": [
            {"category": c, "pattern": p.pattern, "flags": "i",
             "explanation": why}
            for c, p, why in field_policy.CATEGORIES],
        "blocked_field_types": sorted(field_policy.BLOCKED_FIELD_TYPES),
        "allowed_interactive_types": sorted(
            field_policy.ALLOWED_INTERACTIVE_TYPES),
        "policy_version": "rec06",
    }


POLICY = _published_policy()


@pytest.fixture()
def policy():
    loaded = insertion.Policy(POLICY)
    assert loaded.loaded, "the test policy must compile"
    return loaded


class FakeService:
    """A SCANER backend that answers from a script, and records the calls."""

    def __init__(self, **overrides):
        self.calls = []
        self.people = overrides.get("people", [
            {"id": "p1", "display_name": "ARIF CHOWDHURY"}])
        self.detail = overrides.get("detail", {
            "fields": [
                {"field_key": "full_name", "eligible": True, "reasons": []},
                {"field_key": "document_number", "eligible": True,
                 "reasons": [],
                 "document_instance": {"link_id": "L1",
                                       "document_type": "passport_like",
                                       "document_title": "Passport"}},
                {"field_key": "email", "eligible": False,
                 "reasons": ["not_verified"]},
            ],
            "document_instances": [
                {"link_id": "L1", "document_type": "passport_like",
                 "document_title": "Passport", "is_current": True}],
        })
        self.preview_result = overrides.get("preview_result")
        self.confirm_result = overrides.get("confirm_result")
        self.raises = overrides.get("raises", {})
        self.last_proposed: dict = {}

    def _maybe_raise(self, name):
        if name in self.raises:
            raise self.raises[name]

    def status(self):
        self.calls.append(("status", None))
        self._maybe_raise("status")
        return {"status": "ok"}

    def policy(self):
        self.calls.append(("policy", None))
        self._maybe_raise("policy")
        return POLICY

    def profiles(self, query=""):
        self.calls.append(("profiles", query))
        self._maybe_raise("profiles")
        return self.people

    def profile_fields(self, profile_id):
        self.calls.append(("profile_fields", profile_id))
        self._maybe_raise("profile_fields")
        return self.detail

    def preview(self, **kwargs):
        self.calls.append(("preview", kwargs))
        self._maybe_raise("preview")
        if self.preview_result is not None:
            self.last_proposed = self.preview_result.get("proposed", {})
            return self.preview_result
        self.last_proposed = {m["target"]: "ARIF CHOWDHURY"
                              for m in kwargs["mappings"]}
        return {
            "nonce": "N1", "binding": "b-hash",
            "proposed": {m["target"]: "ARIF CHOWDHURY"
                         for m in kwargs["mappings"]},
            "provenance": {m["target"]: {"link_id": m.get("link_id", ""),
                                         "level": "person"}
                           for m in kwargs["mappings"]},
            "blocked": [], "missing": [],
        }

    def confirm(self, **kwargs):
        self.calls.append(("confirm", kwargs))
        self._maybe_raise("confirm")
        if self.confirm_result is not None:
            return self.confirm_result
        return {"approved_fields": dict(self.last_proposed)}

    def invalidate(self, nonce):
        self.calls.append(("invalidate", nonce))
        self._maybe_raise("invalidate")
        return {"invalidated": True}


@pytest.fixture()
def service():
    return FakeService()
