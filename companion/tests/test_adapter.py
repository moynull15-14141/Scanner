import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from companion.adapter import SyntheticControl, fill_controls, match_field
from companion.clipboard import ClipboardGuard


def test_match_and_fill():
    assert match_field("Full name / পুরো নাম")[0] == "full_name"
    assert match_field("Password")[2] is True
    controls = [SyntheticControl("Full name"),
                SyntheticControl("Email", value="existing@example.com"),
                SyntheticControl("OTP")]
    report = fill_controls(controls, {"full_name": "ARIF CHOWDHURY",
                                      "email": "new@example.com"})
    assert controls[0].value == "ARIF CHOWDHURY"
    assert controls[1].value == "existing@example.com"  # not overwritten
    assert report["unsupported"] == ["OTP"]


class FakeClipboard:
    def __init__(self):
        self.text = "user data"

    def get_text(self):
        return self.text

    def set_text(self, value):
        self.text = value


def test_clipboard_clear_preserves_unrelated():
    backend = FakeClipboard()
    guard = ClipboardGuard(backend)
    timer = guard.copy_with_clear("secret", clear_after_seconds=0.01)
    backend.set_text("user copied something else")
    timer.join()
    assert backend.text == "user copied something else"
