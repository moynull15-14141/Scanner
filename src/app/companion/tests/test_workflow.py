"""The Quick Insert workflow: what it offers, what it refuses, what it writes.

These tests drive the controller the panel sits on, so they cover the order
of operations the panel cannot be trusted to get right on its own — in
particular that nothing reaches a control before a server confirmation, and
that a preview taken while connected cannot be spent after the service has
gone away (REC-06 Addendum 01, task 8).
"""
import pytest

from companion import adapter, uia, workflow as wf
from companion.adapter import SyntheticControl
from companion.service import NotConnected, ServiceError

from conftest import FakeService


@pytest.fixture()
def here(monkeypatch):
    monkeypatch.setattr(uia, "foreground_window", lambda: 4242)
    monkeypatch.setattr(uia, "on_secure_desktop", lambda: False)
    monkeypatch.setattr(uia, "process_is_accessible", lambda pid: True)
    return 4242


@pytest.fixture()
def flow(service, here, tmp_path):
    flow = wf.Workflow(service=service,
                       mappings=wf.Mappings(tmp_path / "mappings.json"))
    assert flow.connect()["connected"] is True
    return flow


def ready(flow, control):
    """Get one control as far as an approved, previewable row."""
    flow.capture_target(control)
    flow.select_person(flow.search_people()[0])
    return flow.rows_for([control])


# -- connection --------------------------------------------------------------

def test_a_disconnected_companion_says_what_to_do(here, tmp_path):
    service = FakeService(raises={"status": NotConnected("not_connected")})
    flow = wf.Workflow(service=service,
                       mappings=wf.Mappings(tmp_path / "m.json"))
    state = flow.connect()
    assert state["connected"] is False
    assert state["reason"] == "not_connected"
    assert "Connect desktop companion" in state["explanation"]


def test_every_refusal_code_the_companion_can_report_has_guidance():
    for code in ("not_connected", "session_unreadable", "session_incomplete",
                 "session_not_loopback", "credential_refused",
                 "service_unreachable", "service_timeout"):
        assert wf.GUIDANCE.get(code), f"{code} has no operator guidance"


# -- the target ---------------------------------------------------------------

def test_the_target_is_the_control_captured_before_the_panel_opened(flow):
    field = SyntheticControl("Full name", runtime_id="the-field")
    captured = flow.capture_target(field)
    assert captured["identity"]["runtime_id"] == "the-field"
    assert captured["verdict"]["insertable"] is True


def test_a_blocked_target_is_marked_before_anything_is_offered(flow):
    captured = flow.capture_target(SyntheticControl("Password"))
    assert captured["verdict"]["insertable"] is False
    assert captured["verdict"]["reason"] == "policy_credential"


# -- rows ---------------------------------------------------------------------

def test_a_matched_eligible_field_is_offered(flow):
    rows = ready(flow, SyntheticControl("Full name"))
    assert rows[0]["source_key"] == "full_name"
    assert rows[0]["eligible"] is True
    assert flow.fillable(rows) == rows


def test_an_ineligible_field_is_shown_with_its_reason_and_not_filled(flow):
    rows = ready(flow, SyntheticControl("Email address"))
    assert rows[0]["source_key"] == "email"
    assert rows[0]["eligible"] is False
    assert rows[0]["eligibility_reasons"] == ["not_verified"]
    assert flow.fillable(rows) == []


def test_a_blocked_control_is_never_in_a_bulk_action(flow):
    rows = ready(flow, SyntheticControl("Password"))
    assert flow.fillable(rows) == []


def test_a_low_confidence_match_is_shown_but_kept_out_of_bulk(flow):
    rows = ready(flow, SyntheticControl("Name"))
    assert rows[0]["source_key"] == "full_name"
    assert flow.fillable(rows) == [], "a generic label is not a bulk match"


def test_a_document_field_carries_the_document_it_comes_from(flow):
    rows = ready(flow, SyntheticControl("Passport number"))
    assert rows[0]["source_key"] == "document_number"
    assert rows[0]["level"] == "document"
    assert rows[0]["document_instance"]["link_id"] == "L1"


# -- per-application correction -------------------------------------------------

def test_a_correction_is_remembered_for_that_application_only(flow, tmp_path):
    control = SyntheticControl("Applicant", automation_id="txt1")
    ready(flow, control)
    flow.correct(wf.control_key(control), "full_name")
    assert flow.rows[0]["source_key"] == "full_name"
    assert flow.rows[0]["basis"] == "chosen by you"

    application = flow.target_binding["application"]
    assert flow.mappings.for_application(application)[
        wf.control_key(control)]["source_key"] == "full_name"
    assert flow.mappings.for_application("some-other-app.exe") == {}


def test_a_remembered_mapping_is_not_applied_to_a_blocked_control(flow):
    control = SyntheticControl("Password", automation_id="txtPw")
    ready(flow, control)
    flow.mappings.remember(flow.target_binding["application"],
                           wf.control_key(control), "full_name",
                           registry_version=adapter.registry_version())
    rows = flow.rows_for([control])
    assert rows[0]["insertable"] is False
    assert flow.fillable(rows) == []


# -- preview and confirmation ----------------------------------------------------

def test_nothing_is_written_by_a_preview(flow):
    control = SyntheticControl("Full name")
    rows = ready(flow, control)
    result = flow.preview(rows)
    assert result["ok"] is True
    assert control.read_value() == "", "a preview must not touch the control"


def test_a_value_reaches_the_control_only_after_confirmation(flow):
    control = SyntheticControl("Full name")
    flow.preview(ready(flow, control))
    report = flow.confirm_and_insert()
    assert report["ok"] is True
    assert len(report["inserted"]) == 1
    assert control.read_value() == "ARIF CHOWDHURY"
    assert report["automatic_submission"] is False


def test_there_is_no_path_from_nothing_to_an_insertion(flow):
    assert flow.confirm_and_insert() == {"ok": False, "reason": "no_preview"}


def test_a_preview_is_single_use(flow):
    control = SyntheticControl("Full name")
    flow.preview(ready(flow, control))
    assert flow.confirm_and_insert()["ok"] is True
    assert flow.confirm_and_insert()["reason"] == "no_preview"


def test_a_focus_change_after_the_preview_spends_nothing(flow, monkeypatch):
    control = SyntheticControl("Full name")
    flow.preview(ready(flow, control))
    monkeypatch.setattr(uia, "foreground_window", lambda: 99)
    report = flow.confirm_and_insert()
    assert report["ok"] is False
    assert report["reason"] == "focus_changed"
    assert control.read_value() == ""
    assert ("confirm", ) not in [(c[0],) for c in flow.service.calls], \
        "the confirmation must not be spent once the window has changed"


def test_a_replaced_control_is_refused_at_insertion(flow):
    control = SyntheticControl("Full name", runtime_id="first")
    flow.preview(ready(flow, control))
    control.runtime_id = "the-window-was-rebuilt"
    report = flow.confirm_and_insert()
    assert report["inserted"] == []
    assert report["failed"][0]["reason"] == "target_changed"
    assert control.read_value() == ""


def test_a_server_side_block_is_reported_not_worked_around(flow, here,
                                                           tmp_path):
    service = FakeService(preview_result={
        "nonce": "N1", "binding": "b", "proposed": {},
        "provenance": {}, "missing": [],
        "blocked": [{"target": "k", "reason": "multiple_document_instances"}]})
    flow = wf.Workflow(service=service,
                       mappings=wf.Mappings(tmp_path / "m.json"))
    flow.connect()
    control = SyntheticControl("Passport number")
    flow.preview(ready(flow, control))
    report = flow.confirm_and_insert()
    assert report["inserted"] == []
    assert report["blocked"][0]["reason"] == "multiple_document_instances"
    assert "Choose which document" in report["blocked"][0]["explanation"]


def test_a_value_the_server_did_not_release_is_never_inserted(flow):
    control = SyntheticControl("Full name")
    flow.preview(ready(flow, control))
    flow.service.confirm_result = {"approved_fields": {}}
    report = flow.confirm_and_insert()
    assert report["inserted"] == []
    assert control.read_value() == ""


# -- Addendum 01, task 8: a disconnected service leaves nothing usable ----------

def test_a_preview_cannot_be_confirmed_once_the_service_has_gone(flow):
    control = SyntheticControl("Full name")
    flow.preview(ready(flow, control))
    flow.service.raises["confirm"] = ServiceError("service_unreachable")
    report = flow.confirm_and_insert()
    assert report["ok"] is False
    assert report["reason"] == "service_unreachable"
    assert control.read_value() == ""
    # and the preview is gone, so the action cannot be retried offline
    assert flow.preview_state == {}
    assert flow.confirm_and_insert()["reason"] == "no_preview"


def test_a_discarded_preview_is_invalidated_on_the_server(flow):
    flow.preview(ready(flow, SyntheticControl("Full name")))
    nonce = flow.preview_state["nonce"]
    assert flow.discard_preview("panel_closed")["discarded"] is True
    assert ("invalidate", nonce) in flow.service.calls
    assert flow.preview_state == {}


def test_discarding_still_clears_the_preview_when_the_service_is_gone(flow):
    flow.preview(ready(flow, SyntheticControl("Full name")))
    flow.service.raises["invalidate"] = ServiceError("service_unreachable")
    flow.discard_preview("panel_closed")
    assert flow.preview_state == {}
