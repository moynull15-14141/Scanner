"""SCANER-REC-07: device security and negative-test evidence.

Section 6.5 and section 9 list the refusals a capture surface has to make
and the safety properties it has to preserve. This script does not re-test
any of them: it maps each listed requirement onto the tests and the runtime
observations that actually cover it, runs them, and records which
requirement came out covered and which did not.

Writing a second harness that asserted the same things a second time would
produce a second number, not more evidence -- and a requirement nothing
covers would still look covered, because the script author would be the
person choosing what to assert. Driving the real suite by requirement makes
an uncovered requirement visible as an empty selection.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
BACKEND = ROOT / "src" / "app" / "backend"
PYTHON = BACKEND / ".venv" / "Scripts" / "python.exe"
EVIDENCE = ROOT / "audit" / "SCANER-REC-07" / "evidence"

#: requirement -> (brief reference, pytest -k expression)
#: The expression selects by test name, so a renamed test shows up as an
#: empty selection rather than quietly dropping out of the evidence.
REQUIREMENTS: list[tuple[str, str, str]] = [
    ("Early request-size enforcement; no unbounded buffering", "6.5",
     "oversized_page_is_refused_before_it_is_buffered or "
     "oversized_chunked_page_is_cut_during_the_read"),
    ("Missing or invalid Content-Length", "6.5",
     "nonsense_content_length or an_empty_page_is_refused"),
    ("Unsupported formats refused", "6.5",
     "unsupported_and_malformed_payloads_are_refused or "
     "valid_pdf_is_still_refused_because_it_is_not_an_image"),
    ("MIME / file-signature mismatch judged by signature", "6.5",
     "png_named_jpg_is_judged_by_its_bytes or "
     "identify_bytes_reads_the_bytes_not_the_name or "
     "stored_extension_matches_the_actual_bytes"),
    ("Malformed images refused", "6.5",
     "unsupported_and_malformed_payloads_are_refused"),
    ("Duplicate transfer attempts", "6.5",
     "resending_the_same_page_is_idempotent"),
    ("Concurrent uploads", "6.5", "concurrent_uploads_keep_their_positions"),
    ("Expired tokens", "6.5",
     "an_expired_pairing_is_refused or "
     "an_expired_capture_window_stops_transfers"),
    ("Revoked tokens", "6.5",
     "a_revoked_pairing_cannot_transfer or "
     "revoking_cannot_be_undone_by_approving_again or "
     "turning_capture_off_revokes_approved_devices"),
    ("Unauthorized devices", "6.5",
     "an_unknown_credential_is_refused or no_credential_at_all_is_refused "
     "or an_upload_without_a_credential_is_refused or "
     "a_code_from_another_pairing_is_refused"),
    ("Unconfirmed devices", "6.5",
     "an_unapproved_pairing_cannot_transfer or "
     "the_request_secret_cannot_transfer_anything"),
    ("Rate and request limits", "6.2", "the_rate_limit_bites"),
    ("The mobile client never approves its own pairing", "6.3",
     "the_phone_cannot_approve_itself or "
     "approval_requires_a_device_to_have_asked or "
     "the_capture_page_does_not_approve_its_own_pairing"),
    ("Pairing credentials excluded from URLs and history", "6.3",
     "the_pairing_code_never_appears_in_a_url or "
     "the_secret_rides_in_the_fragment_not_the_path or "
     "the_capture_page_keeps_the_secret_out_of_the_url"),
    ("The backend is not exposed to enable capture", "6.1",
     "the_capture_service_carries_nothing_but_capture or "
     "a_desktop_session_buys_nothing_on_the_capture_port or "
     "the_old_upload_routes_do_not_exist_on_the_main_backend"),
    ("Page ordering preserved across transfer and retries", "6.4",
     "pages_can_be_reordered_and_the_order_sticks or "
     "several_pages_each_arrive_as_their_own_document or "
     "a_partial_order_is_refused"),
    ("Every selected file is uploaded, not just the first", "6.4",
     "the_page_sends_every_selected_file"),
    ("Immutable originals preserved byte for byte", "9",
     "the_original_bytes_are_preserved_exactly"),
    ("Document provenance recorded", "9",
     "a_stored_page_keeps_its_device_provenance or "
     "a_completed_transfer_reaches_the_queue_with_its_provenance"),
    ("A capture is unverified until human review", "9",
     "accepting_enters_the_pipeline_but_verifies_nothing or "
     "accepting_a_transfer_still_does_not_verify_it or "
     "a_mobile_capture_lands_in_review_and_not_in_reuse"),
    ("A discovered scanner can be selected, never substituted", "5.2",
     "a_discovered_device_can_actually_be_selected or "
     "an_unknown_device_is_refused_not_substituted"),
    ("Unsupported scanner settings visibly rejected", "5.3",
     "unsupported_settings_are_visibly_rejected or "
     "requested_and_applied_settings_are_both_recorded"),
    ("COM and driver faults never become unhandled failures", "5.2",
     "com_errors_become_named_application_errors or "
     "discovery_never_raises_even_when_an_adapter_fails or "
     "real_wia_enumeration_is_reachable_and_never_raises"),
    ("Partial results kept and labelled", "5.4",
     "cancellation_keeps_the_pages_already_acquired"),
    ("The synthetic scanner is distinguishable from hardware", "5.1",
     "synthetic_device_is_never_mistaken_for_hardware or "
     "synthetic_pages_say_they_are_synthetic"),
]

FILES = ["tests/test_mobile.py", "tests/test_scanner.py",
         "tests/test_rec04_intake.py", "tests/test_qr.py"]


def redact(text: str) -> str:
    for value, token in ((os.environ.get("COMPUTERNAME"), "<HOST>"),
                         (os.environ.get("USERNAME"), "<owner>")):
        if value:
            text = text.replace(value, token)
    return re.sub(r"[A-Za-z]:\\\\[^\\s\"']+", "<path>", text)


def run(expression: str) -> dict:
    completed = subprocess.run(
        [str(PYTHON), "-m", "pytest", *FILES, "-q", "-k", expression,
         "--no-header", "-p", "no:cacheprovider"],
        cwd=str(BACKEND), capture_output=True, text=True, timeout=900)
    tail = (completed.stdout or "").strip().splitlines()
    summary = tail[-1] if tail else ""
    passed = int((re.search(r"(\d+) passed", summary) or [0, 0])[1] or 0)
    failed = int((re.search(r"(\d+) failed", summary) or [0, 0])[1] or 0)
    errors = int((re.search(r"(\d+) error", summary) or [0, 0])[1] or 0)
    return {"passed": passed, "failed": failed, "errors": errors,
            "summary": redact(summary), "exit_code": completed.returncode}


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    rows = []
    print("\nSCANER-REC-07 -- device security and negative-test evidence\n")
    for requirement, section, expression in REQUIREMENTS:
        result = run(expression)
        covered = result["passed"] > 0 and result["failed"] == 0 \
            and result["errors"] == 0
        state = "COVERED" if covered else (
            "UNCOVERED" if result["passed"] == 0 else "FAILING")
        rows.append({"requirement": requirement, "section": section,
                     "selection": expression, "state": state, **result})
        print(f"  [{state:9}] s{section:<4} {requirement}")
        print(f"              {result['summary']}")

    covered = sum(1 for r in rows if r["state"] == "COVERED")
    report = {
        "requirements": rows,
        "covered": covered,
        "total": len(rows),
        "note": "Each row runs the real suite filtered to the tests that "
                "cover that requirement. UNCOVERED means the selection "
                "matched nothing -- a requirement with no test behind it, "
                "or a test that has been renamed. It is not a pass.",
    }
    (EVIDENCE / "device-security.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    lines = [f"{r['state']:9}  s{r['section']:<4}  {r['requirement']}"
             f"   [{r['passed']} passed, {r['failed']} failed]"
             for r in rows]
    (EVIDENCE / "device-security.txt").write_text(
        "SCANER-REC-07 device security and negative-test evidence\n"
        "=========================================================\n\n"
        + "\n".join(lines)
        + f"\n\n{covered}/{len(rows)} requirements covered\n",
        encoding="utf-8")
    print(f"\n{covered}/{len(rows)} requirements covered")
    print(f"evidence: {EVIDENCE / 'device-security.json'}")
    return 0 if covered == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
