"""The clipboard fallback: narrow, disclosed, and never a way around a block.

REC-06 §8 allows a clipboard fallback only for an ordinary destination the
operator explicitly authorized. These tests pin the "only": a value that was
refused for the target must not come back as a copy.
"""
import pytest

from companion import clipboard


class FakeClipboard:
    """A clipboard that records what it was told, and nothing else."""

    def __init__(self, text=""):
        self.text = text
        self.history = []

    def get_text(self):
        return self.text

    def set_text(self, value, *, exclude_from_history=True):
        self.text = value
        self.history.append(exclude_from_history)


# -- the fallback's gate -----------------------------------------------------

def test_an_unsupported_but_ordinary_destination_may_be_offered():
    backend = FakeClipboard()
    result = clipboard.offer(
        "ARIF CHOWDHURY", backend=backend, seconds=1,
        classification={"insertable": False,
                        "reason": "unsupported_control_type",
                        "explanation": "SCANER does not fill a Custom control."})
    assert result["copied"] is True
    assert backend.text == "ARIF CHOWDHURY"
    assert result["disclosure"] == clipboard.DISCLOSURE.format(
        seconds="1 second")
    assert result["guidance"] == clipboard.PASTE_GUIDANCE


@pytest.mark.parametrize("reason", [
    "policy_credential", "policy_one_time_code", "policy_captcha",
    "policy_signature", "policy_legal_acceptance", "password_control",
    "secure_desktop", "protected_process", "policy_not_loaded",
])
def test_a_blocked_destination_is_never_served_by_the_clipboard(reason):
    backend = FakeClipboard(text="whatever the operator had")
    result = clipboard.offer("0123456", backend=backend, seconds=1,
                             classification={"insertable": False,
                                             "reason": reason,
                                             "explanation": ""})
    assert result["copied"] is False
    assert result["reason"] == "refused_blocked_destination"
    assert backend.text == "whatever the operator had"


def test_an_unidentified_destination_is_refused():
    backend = FakeClipboard()
    result = clipboard.offer("ARIF", backend=backend, seconds=1,
                             classification={"insertable": False,
                                             "reason": "target_changed",
                                             "explanation": ""})
    assert result["copied"] is False
    assert result["reason"] == "refused_unidentified_destination"
    assert backend.text == ""


# -- cleanup -----------------------------------------------------------------

def test_the_copy_is_cleared_but_only_while_it_is_still_ours():
    backend = FakeClipboard()
    guard = clipboard.ClipboardGuard(backend)
    timer = guard.copy_with_clear("ARIF", clear_after_seconds=0.01)
    timer.join(2)
    assert backend.text == ""


def test_clearing_never_deletes_what_the_operator_copied_afterwards():
    backend = FakeClipboard()
    guard = clipboard.ClipboardGuard(backend)
    timer = guard.copy_with_clear("ARIF", clear_after_seconds=0.05)
    backend.set_text("the operator copied something else")
    timer.join(2)
    assert backend.text == "the operator copied something else"


def test_the_shell_is_asked_to_keep_the_value_out_of_history_and_the_cloud():
    backend = FakeClipboard()
    clipboard.offer("ARIF", backend=backend, seconds=1,
                    classification={"insertable": False,
                                    "reason": "unsupported_control_type",
                                    "explanation": ""})
    assert backend.history == [True]


def test_the_history_limitation_is_disclosed_not_assumed_away():
    text = clipboard.DISCLOSURE.lower()
    assert "history" in text
    assert "clipboard" in text


# -- no value is ever logged --------------------------------------------------

def test_no_function_in_this_module_writes_a_value_to_a_log():
    import inspect
    source = inspect.getsource(clipboard)
    for suspect in ("logger.", "logging.", "print("):
        assert suspect not in source, f"{suspect} appears in clipboard.py"


def test_a_second_fallback_does_not_restore_the_first_value():
    """Clean-up must not put the previous approved value back.

    Observed in the REC-06 runtime run: the clean-up restored whatever was
    on the clipboard before, and what was there before was the previous
    approved value, so "cleared" left a verified value sitting on the
    clipboard.
    """
    backend = FakeClipboard()
    first = clipboard.ClipboardGuard(backend)
    first.copy_with_clear("BX0481927", clear_after_seconds=0.01).join(2)
    assert backend.text == ""

    second = clipboard.ClipboardGuard(backend)
    backend.set_text("BX0481927")                # as if the first were still up
    timer = second.copy_with_clear("ARIF CHOWDHURY", clear_after_seconds=0.01)
    timer.join(2)
    assert backend.text == "", "the earlier approved value must not come back"


def test_content_the_operator_had_is_still_restored():
    backend = FakeClipboard(text="a shopping list")
    guard = clipboard.ClipboardGuard(backend)
    guard.copy_with_clear("ARIF CHOWDHURY", clear_after_seconds=0.01).join(2)
    assert backend.text == "a shopping list"


def test_the_clean_up_keeps_digests_not_values():
    backend = FakeClipboard()
    clipboard.ClipboardGuard(backend).copy_with_clear(
        "BX0481927", clear_after_seconds=0.01).join(2)
    assert "BX0481927" not in clipboard._PLACED
    assert all(len(entry) == 64 for entry in clipboard._PLACED)
