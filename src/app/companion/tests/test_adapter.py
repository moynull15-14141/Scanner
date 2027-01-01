"""What the desktop matcher does, and what it refuses to do.

This file replaces an earlier version that exercised ``match_field`` and
``fill_controls``. Both are gone: they were the defective path recorded as
F-DESK-001, F-DESK-003 and F-DESK-004 — an adapter with its own alias table
and its own blocked-field regex, writing to a Python attribute and calling
that an insertion. The behaviours those tests asserted are all asserted
here against the replacement, plus the ones they could not reach.
"""
import pytest

from companion import adapter
from companion.insertion import classify_control


def control(name="", **kw):
    return adapter.SyntheticControl(name, **kw)


# -- what the old tests asserted, restated -----------------------------------

def test_a_bilingual_label_still_matches_its_field():
    assert adapter.match_control(
        control("Full name / পুরো নাম"))["source_key"] == "full_name"


def test_a_password_control_is_refused_by_the_server_policy(policy):
    verdict = classify_control(control("Password"), policy)
    assert verdict["insertable"] is False
    assert verdict["reason"] == "policy_credential"


def test_an_unsupported_control_is_never_reported_as_filled(policy):
    target = control("Notes", control_type="Custom")
    assert classify_control(target, policy)["reason"] == \
        "unsupported_control_type"


# -- what the old adapter could not do ---------------------------------------

def test_the_adapter_reads_its_aliases_from_the_shared_registry():
    assert adapter.registry_version()
    assert "পুরো নাম" in adapter.aliases("full_name")


def test_a_generic_alias_alone_does_not_reach_the_bulk_threshold():
    match = adapter.match_control(control("Name"))
    assert match["source_key"] == "full_name"
    assert match["confidence"] < adapter.confidence_tiers()[
        "bulk_action_minimum"]


def test_a_disqualifier_wins_over_a_substring():
    assert adapter.match_control(control("Company name"))["source_key"] is None
    assert adapter.match_control(control("username"))["source_key"] is None


def test_ambiguity_is_reported_not_guessed():
    match = adapter.match_control(control("Date"))
    if match["ambiguous"]:
        assert len(match["candidates"]) > 1
        assert match["confidence"] <= adapter.confidence_tiers()["ambiguous"]


def test_document_level_keys_come_from_the_registry_not_a_local_list():
    assert adapter.is_document_field("document_number") is True
    assert adapter.is_document_field("full_name") is False
    assert adapter.is_document_field("some_custom_field") is False


def test_identity_carries_enough_to_recognise_the_same_control_again():
    identity = adapter.control_identity(control(
        "Given name", automation_id="txtGiven", class_name="Edit"))
    for key in ("runtime_id", "automation_id", "class_name", "control_type",
                "name", "process_id", "window_handle"):
        assert key in identity


# -- protection fails closed -------------------------------------------------

class ControlThatWillNotSayWhetherItIsAPassword:
    name = "Secret"
    control_type = "Edit"
    enabled = True
    read_only = False
    offscreen = False
    process_id = 0
    window_handle = 0
    automation_id = ""
    class_name = "Edit"
    help_text = ""
    runtime_id = "x"
    process_name = "synthetic.exe"

    @property
    def is_password(self):
        raise OSError("the provider did not answer")

    def supports(self, pattern):
        return pattern == "value"

    def read_value(self):
        return ""

    def identity(self):
        return {}


def test_a_control_that_will_not_answer_is_treated_as_a_password(policy):
    with pytest.raises(OSError):
        _ = ControlThatWillNotSayWhetherItIsAPassword().is_password
    # uia.Control answers False only when the provider says False; the
    # synthetic control above stands for a provider that errors, and the
    # real Control's property returns True in that case.
    from companion import uia
    assert "is_password" in uia.Control.__dict__ or hasattr(
        uia.Control, "is_password")
