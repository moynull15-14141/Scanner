"""Insertion refuses by default and only ever claims what it read back.

The companion's old insertion path reported success for writes that never
happened (F-DESK-003). Every test here is written so that it would fail if
that behaviour came back.
"""
import pytest

from companion import adapter, insertion, uia
from companion.adapter import SyntheticControl


@pytest.fixture()
def here(monkeypatch):
    """Pin the foreground window so the binding checks are about identity."""
    monkeypatch.setattr(uia, "foreground_window", lambda: 4242)
    monkeypatch.setattr(uia, "on_secure_desktop", lambda: False)
    monkeypatch.setattr(uia, "process_is_accessible", lambda pid: True)
    return 4242


def binding_for(control, **over):
    data = {"profile_id": "p1", "profile_version": "v1",
            "registry_version": adapter.registry_version(),
            "source_key": "full_name",
            "control": adapter.control_identity(control),
            "foreground_window": 4242}
    data.update(over)
    return data


# -- classification ----------------------------------------------------------

@pytest.mark.parametrize("label,reason", [
    ("Password", "policy_credential"),
    ("Confirm password", "policy_credential"),
    ("PIN", "policy_credential"),
    ("OTP code", "policy_one_time_code"),
    ("Enter the CAPTCHA", "policy_captcha"),
    ("Signature", "policy_signature"),
    ("I agree to the terms", "policy_legal_acceptance"),
])
def test_the_prohibited_categories_are_refused(label, reason, policy, here):
    verdict = insertion.classify_control(SyntheticControl(label), policy)
    assert verdict["insertable"] is False
    assert verdict["reason"] == reason
    assert verdict["explanation"], "a refusal without a reason is not usable"


def test_a_control_marked_as_a_password_is_refused_whatever_it_is_called(
        policy, here):
    control = SyntheticControl("Given name")
    control.is_password = True
    assert insertion.classify_control(control, policy)["reason"] == \
        "password_control"


@pytest.mark.parametrize("attribute,reason", [
    ("disabled", "disabled"),
    ("read_only", "read_only"),
    ("offscreen", "offscreen"),
])
def test_controls_that_cannot_receive_a_value_are_refused(
        attribute, reason, policy, here):
    control = SyntheticControl("Given name")
    if attribute == "disabled":
        control.enabled = False
    else:
        setattr(control, attribute, True)
    assert insertion.classify_control(control, policy)["reason"] == reason


def test_an_unknown_control_type_fails_closed(policy, here):
    assert insertion.classify_control(
        SyntheticControl("Given name", control_type="Slider"),
        policy)["reason"] == "unsupported_control_type"


def test_a_control_with_no_insertion_pattern_is_refused(policy, here):
    control = SyntheticControl("Given name")
    control.patterns_supported = []
    assert insertion.classify_control(control, policy)["reason"] == \
        "no_insertion_pattern"


def test_nothing_is_insertable_without_a_loaded_policy(here):
    empty = insertion.Policy(None)
    assert empty.loaded is False
    assert insertion.classify_control(
        SyntheticControl("Given name"), empty)["reason"] == "policy_not_loaded"


def test_a_partly_compiled_policy_counts_as_no_policy():
    broken = insertion.Policy({"policy_version": "x", "blocked_patterns": [
        {"category": "credential", "pattern": r"(?i)password"},
        {"category": "captcha", "pattern": "("},
    ]})
    assert broken.loaded is False


def test_the_secure_desktop_is_refused_before_anything_else(policy,
                                                            monkeypatch):
    monkeypatch.setattr(uia, "on_secure_desktop", lambda: True)
    assert insertion.classify_control(
        SyntheticControl("Given name"), policy)["reason"] == "secure_desktop"


def test_a_protected_process_is_refused(policy, here):
    control = SyntheticControl("Given name")
    control.process_name = "consent.exe"
    assert insertion.classify_control(control, policy)["reason"] == \
        "protected_process"


# -- insertion ---------------------------------------------------------------

def test_a_value_is_only_reported_as_inserted_once_it_reads_back(policy, here):
    control = SyntheticControl("Full name")
    outcome = insertion.insert(control, "ARIF CHOWDHURY",
                               binding=binding_for(control), policy=policy)
    assert outcome["filled"] is True
    assert outcome["read_back"] == "ARIF CHOWDHURY"
    assert control.read_value() == "ARIF CHOWDHURY"


def test_a_control_that_swallows_the_value_is_reported_as_failed(policy, here):
    class Swallows(SyntheticControl):
        def set_value(self, value):
            return None                      # accepts the call, keeps nothing

    control = Swallows("Full name")
    outcome = insertion.insert(control, "ARIF CHOWDHURY",
                               binding=binding_for(control), policy=policy)
    assert outcome["filled"] is False
    assert outcome["reason"] == "not_accepted"


def test_a_control_that_raises_is_reported_as_failed_not_filled(policy, here):
    class Raises(SyntheticControl):
        def set_value(self, value):
            raise OSError("the provider refused the write")

    control = Raises("Full name")
    outcome = insertion.insert(control, "ARIF", binding=binding_for(control),
                               policy=policy)
    assert outcome["filled"] is False
    assert outcome["reason"] == "insertion_failed"


def test_existing_data_is_never_silently_overwritten(policy, here):
    control = SyntheticControl("Email", value="typed@example.com")
    outcome = insertion.insert(control, "new@example.com",
                               binding=binding_for(control), policy=policy)
    assert outcome["reason"] == "already_filled"
    assert control.read_value() == "typed@example.com"


def test_existing_data_is_replaced_only_on_explicit_approval(policy, here):
    control = SyntheticControl("Email", value="typed@example.com")
    outcome = insertion.insert(control, "new@example.com",
                               binding=binding_for(control), policy=policy,
                               allow_overwrite=True)
    assert outcome["filled"] is True
    assert control.read_value() == "new@example.com"


@pytest.mark.parametrize("field,changed", [
    ("runtime_id", "a-different-element"),
    ("automation_id", "txtSomethingElse"),
    ("control_type", "Document"),
    ("class_name", "RichEdit"),
    ("process_id", 9999),
])
def test_a_different_target_is_refused(field, changed, policy, here):
    control = SyntheticControl("Full name")
    binding = binding_for(control)
    binding["control"][field] = changed
    outcome = insertion.insert(control, "ARIF", binding=binding, policy=policy)
    assert outcome["filled"] is False
    assert outcome["reason"] == "target_changed"
    assert control.read_value() == ""


def test_a_changed_foreground_window_is_refused(policy, here, monkeypatch):
    control = SyntheticControl("Full name")
    binding = binding_for(control)
    monkeypatch.setattr(uia, "foreground_window", lambda: 77)
    outcome = insertion.insert(control, "ARIF", binding=binding, policy=policy)
    assert outcome["reason"] == "window_changed"
    assert control.read_value() == ""


def test_a_control_that_became_a_password_after_the_preview_is_refused(
        policy, here):
    control = SyntheticControl("Given name")
    binding = binding_for(control)
    control.is_password = True               # the page changed under us
    outcome = insertion.insert(control, "ARIF", binding=binding, policy=policy)
    assert outcome["reason"] == "password_control"
    assert control.read_value() == ""
