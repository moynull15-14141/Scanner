"""Portable adapter logic shared by Windows UIA and synthetic tests."""
import re

BLOCKED = re.compile(r"password|otp|captcha|signature|pin|consent", re.I)
ALIASES = {
    "full_name": ["full name", "name", "পুরো নাম", "নাম"],
    "date_of_birth": ["date of birth", "dob", "জন্ম তারিখ"],
    "document_number": ["passport number", "document number"],
    "email": ["email", "ইমেইল"],
    "phone": ["phone", "mobile", "ফোন"],
}


def match_field(label: str):
    label = (label or "").strip().lower()
    if BLOCKED.search(label):
        return None, 0.0, True
    matches = [key for key, aliases in ALIASES.items()
               if any(a in label for a in aliases)]
    if len(matches) == 1:
        return matches[0], 0.95, False
    if len(matches) > 1:
        return matches[0], 0.4, False  # ambiguous: manual correction
    return None, 0.0, False


class SyntheticControl:
    def __init__(self, label, control_type="Edit", value="",
                 is_password=False):
        self.label, self.control_type = label, control_type
        self.value, self.is_password = value, is_password


def fill_controls(controls, approved: dict) -> dict:
    report = {"filled": [], "skipped": [], "failed": [], "unsupported": []}
    for control in controls:
        source, _conf, blocked = match_field(control.label)
        if blocked or control.is_password:
            report["unsupported"].append(control.label)
            continue
        if source not in approved:
            report["skipped"].append(control.label)
            continue
        if control.value:
            report["skipped"].append(control.label)  # never overwrite
            continue
        control.value = approved[source]
        report["filled"].append(control.label)
    return report
