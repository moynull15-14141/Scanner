"""Quick Insert, without the window dressing.

Everything the panel does, separated from tkinter so it can be tested and so
the UI cannot quietly acquire a rule of its own. The order of operations is
the point:

    capture target -> choose person -> choose document instance ->
    detect and match -> preview (server) -> explicit confirm (server) ->
    insert with read-back -> report

Each arrow is a refusal point. The target is captured *before* the panel
opens, because the panel takes focus the moment it appears and the control
the operator meant would otherwise be the panel's own search box.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import adapter, insertion, uia
from .service import NotConnected, Scaner, ServiceError
from .shared import data_dir

#: Per-application mappings: control key -> source key. No values, no person,
#: no credential -- the same rule the browser's per-site store follows.
MAPPINGS_FILENAME = "companion-mappings.json"
MAPPINGS_LIMIT = 100


def control_key(control) -> str:
    """A stable-enough name for one control within one application.

    Runtime ids change between runs, so they cannot key a remembered
    correction. The automation id, class and accessible name do not, and
    together they identify the control to a human as well.
    """
    return "|".join([
        str(getattr(control, "automation_id", "") or ""),
        str(getattr(control, "class_name", "") or ""),
        str(getattr(control, "control_type", "") or ""),
        adapter.normalise(getattr(control, "name", "") or ""),
    ])


def application_key(control) -> str:
    process = str(getattr(control, "process_name", "") or "")
    return process.lower() or "unknown"


class Mappings:
    """The remembered corrections, per application."""

    def __init__(self, path: Path | None = None):
        self.path = path or (data_dir() / MAPPINGS_FILENAME)

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text("utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                             encoding="utf-8")

    def for_application(self, application: str) -> dict:
        record = self._load().get(application, {})
        return dict(record.get("entries", {}))

    def remember(self, application: str, key: str, source_key: str,
                 *, registry_version: str) -> None:
        data = self._load()
        record = data.setdefault(application, {
            "version": 1, "registry_version": registry_version, "entries": {}})
        record["registry_version"] = registry_version
        record["entries"][key] = {"source_key": source_key,
                                  "saved_at": time.time()}
        if len(data) > MAPPINGS_LIMIT:
            oldest = sorted(data, key=lambda app: min(
                (e.get("saved_at", 0)
                 for e in data[app].get("entries", {}).values()),
                default=0))[0]
            data.pop(oldest, None)
        self._save(data)

    def forget(self, application: str) -> bool:
        data = self._load()
        if application in data:
            data.pop(application)
            self._save(data)
            return True
        return False


class Workflow:
    """One Quick Insert activation."""

    def __init__(self, service: Scaner | None = None,
                 mappings: Mappings | None = None, automation=None):
        self.service = service or Scaner()
        self.mappings = mappings or Mappings()
        self._automation = automation
        self.policy: insertion.Policy | None = None
        self.target = None
        self.target_binding: dict = {}
        self.profile: dict | None = None
        self.profile_detail: dict | None = None
        self.link_id: str = ""
        self.rows: list[dict] = []
        self.preview_state: dict = {}
        self.connection: dict = {"connected": False, "reason": "unknown"}

    # -- 1. connection ----------------------------------------------------
    def connect(self) -> dict:
        try:
            self.service.status()
            published = self.service.policy()
        except NotConnected as exc:
            self.connection = {"connected": False, "reason": exc.code,
                               "explanation": exc.detail or GUIDANCE.get(
                                   exc.code, "")}
            return self.connection
        except ServiceError as exc:
            self.connection = {"connected": False, "reason": exc.code,
                               "explanation": GUIDANCE.get(exc.code, "")}
            return self.connection
        self.policy = insertion.Policy(published)
        self.connection = {
            "connected": True, "reason": "",
            "policy_version": self.policy.version,
            "policy_loaded": self.policy.loaded,
            "registry_version": adapter.registry_version()}
        return self.connection

    # -- 2. the target, captured before the panel steals focus -------------
    def capture_target(self, control=None) -> dict:
        """Remember exactly which control the operator was in."""
        if control is None:
            control = uia.focused_control(self._automation)
        self.target = control
        identity = adapter.control_identity(control)
        verdict = (insertion.classify_control(control, self.policy)
                   if self.policy else
                   {"insertable": False, "reason": "policy_not_loaded",
                    "explanation": "The field policy has not been loaded."})
        self.target_binding = {
            "control": identity,
            "foreground_window": uia.foreground_window(),
            "application": application_key(control),
        }
        return {"identity": identity, "verdict": verdict,
                "application": self.target_binding["application"],
                "existing_value_present": bool(_safe_read(control))}

    # -- 3. the person, and which document instance ------------------------
    def search_people(self, query: str = "") -> list[dict]:
        return self.service.profiles(query)

    def select_person(self, profile: dict) -> dict:
        self.profile = profile
        self.profile_detail = self.service.profile_fields(profile["id"])
        self.link_id = ""
        instances = self.profile_detail.get("document_instances", [])
        current = [i for i in instances if i.get("is_current")]
        if len(current) == 1:
            self.link_id = current[0].get("link_id", "")
        return self.profile_detail

    def select_document_instance(self, link_id: str) -> None:
        self.link_id = link_id

    def field_states(self) -> dict:
        detail = self.profile_detail or {}
        return {f["field_key"]: f for f in detail.get("fields", [])}

    # -- 4. detection and matching ----------------------------------------
    def rows_for(self, controls: list) -> list[dict]:
        """One row per control: what it is, what matched, and what blocks it."""
        states = self.field_states()
        remembered = self.mappings.for_application(
            self.target_binding.get("application", "unknown"))
        rows = []
        for control in controls:
            match = adapter.match_control(control)
            verdict = insertion.classify_control(control, self.policy)
            key = control_key(control)
            saved = remembered.get(key, {}).get("source_key", "")
            basis = match["basis"]
            confidence = match["confidence"]
            source_key = match["source_key"]
            if saved and verdict["insertable"] and (
                    not source_key or confidence < 0.9):
                source_key = saved
                confidence = adapter.confidence_tiers()["chosen_by_operator"]
                basis = "remembered from your earlier correction here"
            state = states.get(source_key or "", {})
            rows.append({
                "control": control,
                "control_key": key,
                "name": getattr(control, "name", ""),
                "control_type": getattr(control, "control_type", ""),
                "source_key": source_key,
                "confidence": confidence,
                "basis": basis,
                "ambiguous": match["ambiguous"],
                "candidates": match["candidates"],
                "insertable": verdict["insertable"],
                "blocked_reason": verdict["reason"],
                "blocked_explanation": verdict["explanation"],
                "eligible": bool(state.get("eligible")),
                "eligibility_reasons": state.get("reasons", []),
                "level": adapter.level(source_key) if source_key else "",
                "document_instance": state.get("document_instance"),
                "existing_value_present": bool(_safe_read(control)),
            })
        self.rows = rows
        return rows

    def detect_focused(self) -> list[dict]:
        if self.target is None:
            self.capture_target()
        return self.rows_for([self.target])

    def detect_form(self) -> list[dict]:
        """Every control in the window the operator explicitly chose."""
        if self.target is None:
            self.capture_target()
        # The window captured when the operator pressed the shortcut, not
        # whichever window happens to be in front now. A control that carries
        # its own handle -- a Win32 EDIT does -- resolves either way, but one
        # drawn by an application's own toolkit reports handle 0, and then
        # uia.top_level_window falls back to the live foreground. With the
        # panel open, that foreground is the panel, so "every field in this
        # window" enumerated the panel and found one field. Measured against
        # a Chromium page: three inputs in the window, one listed. (F-QI-004)
        handle = int((self.target_binding or {}).get(
            "foreground_window", 0) or 0)
        window = None
        if not int(getattr(self.target, "window_handle", 0) or 0) and handle:
            window = uia.element_from_handle(handle, self._automation)
        if window is None:
            window = uia.top_level_window(self.target, self._automation)
        if window is None:
            return self.rows_for([self.target])
        controls = uia.descendants(window, self._automation)
        keep = [c for c in controls
                if str(getattr(c, "control_type", ""))
                in uia.INSERTABLE_CONTROL_TYPES]
        return self.rows_for(keep or [self.target])

    def correct(self, control_key_value: str, source_key: str,
                *, remember: bool = True) -> None:
        for row in self.rows:
            if row["control_key"] == control_key_value:
                row["source_key"] = source_key
                row["confidence"] = adapter.confidence_tiers()[
                    "chosen_by_operator"]
                row["basis"] = "chosen by you"
                row["ambiguous"] = False
                state = self.field_states().get(source_key, {})
                row["eligible"] = bool(state.get("eligible"))
                row["eligibility_reasons"] = state.get("reasons", [])
                row["document_instance"] = state.get("document_instance")
        if remember:
            self.mappings.remember(
                self.target_binding.get("application", "unknown"),
                control_key_value, source_key,
                registry_version=adapter.registry_version())

    def fillable(self, rows: list[dict] | None = None) -> list[dict]:
        """Rows a bulk action may act on.

        Stricter than the single-field action, deliberately: a bulk action
        must never sweep in something the operator would have been asked
        about.
        """
        minimum = adapter.confidence_tiers()["bulk_action_minimum"]
        return [r for r in (rows if rows is not None else self.rows)
                if r["source_key"] and r["insertable"] and r["eligible"]
                and not r["ambiguous"] and r["confidence"] >= minimum]

    # -- 5. preview and confirmation, both server-side ---------------------
    def preview(self, rows: list[dict]) -> dict:
        if not rows:
            return {"ok": False, "reason": "nothing_selected"}
        if self.profile is None:
            return {"ok": False, "reason": "no_person_selected"}
        mappings = []
        for row in rows:
            mapping = {"target": row["control_key"],
                       "source_key": row["source_key"],
                       "label": row["name"],
                       "field_type": row["control_type"]}
            if self.link_id and adapter.is_document_field(row["source_key"]):
                mapping["link_id"] = self.link_id
            mappings.append(mapping)
        context = {
            "target_kind": "windows_uia",
            "application": self.target_binding.get("application", ""),
            "window_handle": self.target_binding.get("foreground_window", 0),
            "control": self.target_binding.get("control", {}),
            "registry_version": adapter.registry_version(),
        }
        try:
            result = self.service.preview(
                profile_id=self.profile["id"], mappings=mappings,
                context=context, target_kind="windows_uia")
        except (NotConnected, ServiceError) as exc:
            return {"ok": False, "reason": exc.code,
                    "explanation": GUIDANCE.get(exc.code, "")}
        self.preview_state = {
            "nonce": result["nonce"], "binding": result["binding"],
            "proposed": result["proposed"],
            "provenance": result.get("provenance", {}),
            "blocked": result.get("blocked", []),
            "missing": result.get("missing", []),
            # Each row keeps the control's identity as it was when the
            # operator approved it. Anything else at insertion time is a
            # different target.
            "rows": {row["control_key"]: {
                **row,
                "identity_at_preview": adapter.control_identity(
                    row["control"])} for row in rows},
            "taken_at": time.time(),
            "window": self.target_binding.get("foreground_window", 0),
        }
        return {"ok": True, **self.preview_state}

    def discard_preview(self, reason: str = "discarded") -> dict:
        state = self.preview_state
        self.preview_state = {}
        if not state:
            return {"discarded": False}
        try:
            self.service.invalidate(state["nonce"])
        except (NotConnected, ServiceError):
            pass
        return {"discarded": True, "reason": reason}

    def confirm_and_insert(self, *, allow_overwrite: bool = False) -> dict:
        """Confirm with the server, then insert, then read each control back."""
        state = self.preview_state
        if not state:
            return {"ok": False, "reason": "no_preview"}

        # Re-check the window before spending the confirmation: a preview
        # taken against one window must not be confirmed into another.
        if uia.foreground_window() != state["window"]:
            self.discard_preview("focus_changed")
            return {"ok": False, "reason": "focus_changed",
                    "explanation": ("The window changed after the preview, so "
                                    "nothing was inserted.")}

        try:
            released = self.service.confirm(
                profile_id=self.profile["id"], nonce=state["nonce"],
                binding=state["binding"])
        except (NotConnected, ServiceError) as exc:
            self.preview_state = {}
            return {"ok": False, "reason": exc.code,
                    "explanation": exc.detail or GUIDANCE.get(exc.code, "")}
        self.preview_state = {}

        approved = released.get("approved_fields", {})
        report = {"ok": True, "inserted": [], "skipped": [], "blocked": [],
                  "failed": [], "automatic_submission": False}

        for target, value in approved.items():
            row = state["rows"].get(target)
            if row is None:
                report["skipped"].append(
                    {"target": target, "reason": "target_no_longer_known"})
                continue
            # The binding carries the identity recorded at PREVIEW time, not
            # a fresh reading. Re-deriving it here would compare the control
            # with itself and pass every time, which is the shape of check
            # that looks thorough and proves nothing.
            binding = {
                "profile_id": self.profile["id"],
                "profile_version": (self.profile_detail or {}).get(
                    "profile_version", ""),
                "registry_version": adapter.registry_version(),
                "source_key": row["source_key"],
                "control": row["identity_at_preview"],
                "foreground_window": state["window"],
            }
            outcome = insertion.insert(
                row["control"], value, binding=binding, policy=self.policy,
                allow_overwrite=allow_overwrite)
            entry = {"target": target, "source_key": row["source_key"],
                     "name": row["name"], "reason": outcome["reason"],
                     "explanation": outcome["explanation"],
                     "provenance": state["provenance"].get(target, {})}
            if outcome["filled"]:
                report["inserted"].append(entry)
            elif outcome["reason"] in ("already_filled",):
                report["skipped"].append(entry)
            elif outcome["reason"].startswith("policy_") or outcome["reason"] \
                    in ("password_control", "secure_desktop",
                        "protected_process", "read_only", "disabled",
                        "unsupported_control_type", "no_insertion_pattern",
                        "offscreen", "target_process_not_accessible"):
                report["blocked"].append(entry)
            else:
                report["failed"].append(entry)

        for blocked in state["blocked"]:
            report["blocked"].append({
                "target": blocked.get("target", ""),
                "reason": blocked.get("reason", ""),
                "explanation": _explain_block(blocked)})
        for missing in state["missing"]:
            report["skipped"].append({"target": missing,
                                      "reason": "not_held_for_this_person"})
        return report


def _safe_read(control) -> str:
    try:
        return control.read_value()
    except Exception:                                      # noqa: BLE001
        return ""


def _explain_block(blocked: dict) -> str:
    reason = blocked.get("reason", "")
    if reason == "multiple_document_instances":
        return ("This person holds more than one current document with that "
                "field. Choose which document it should come from.")
    if reason == "mixed_document_instances":
        return ("The selected fields come from different documents. One fill "
                "uses one document.")
    if reason == "not_eligible":
        return ("SCANER will not reuse that value: "
                + ", ".join(blocked.get("explanation", [])))
    return blocked.get("explanation", "") if isinstance(
        blocked.get("explanation"), str) else ""


#: Operator-facing guidance per refusal code. Every code the companion can
#: report has an entry; a test asserts that, because a bare code is not an
#: actionable error.
GUIDANCE = {
    "not_connected": ("SCANER has not connected the companion. In SCANER, "
                      "choose Connect desktop companion."),
    "session_unreadable": ("The companion's session file could not be read. "
                           "Reconnect the companion in SCANER."),
    "session_incomplete": ("The companion's session file holds no "
                           "credential. Reconnect it in SCANER."),
    "session_not_loopback": ("The session file points somewhere other than "
                             "this machine. SCANER will not send a "
                             "credential there."),
    "credential_refused": ("SCANER refused the companion's credential. It "
                           "may have expired or been revoked; reconnect the "
                           "companion."),
    "service_unreachable": ("SCANER is not running, or is not listening on "
                            "this machine. Start SCANER and try again."),
    "service_timeout": "SCANER did not answer in time. Try again.",
    "no_preview": "Preview the values before confirming.",
    "nothing_selected": "Select at least one field first.",
    "no_person_selected": "Choose the person whose details these are.",
    "focus_changed": ("The window changed after the preview, so nothing was "
                      "inserted. Preview again."),
    "autofill.stale_preview": ("That preview has expired or was already "
                               "used. Preview again."),
    "autofill.proposal_changed": ("The approved values changed, so nothing "
                                  "was inserted. Preview again."),
    "autofill.replayed": "That preview was already confirmed.",
    "autofill.binding_mismatch": ("The target changed since the preview, so "
                                  "nothing was inserted."),
}
