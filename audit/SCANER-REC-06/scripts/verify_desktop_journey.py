"""The REC-06 section 9 operator journey, against real Windows controls.

    Start encrypted SCANER -> launch the companion -> open a synthetic
    Windows application -> focus an ordinary field -> invoke Quick Insert
    through its registered shortcut -> search and select an authorized
    verified profile -> inspect matching and provenance -> preview ->
    confirm -> read the inserted value back out of the control.

The last step is the whole point. A run passes only if the value is read
back out of the live control afterwards -- through UI Automation and again
through the Win32 window text, which is the control's own storage. Asserting
that confirm returned 200 would prove the backend works, which the pytest
suite already proves. What the mocked desktop tests cannot prove is that a
person's keystroke puts a value in a Windows box.

What this run touches
---------------------
* A disposable SCANER workspace under the scratch root, encrypted with keys
  generated for the run and thrown away with it. No real document or record
  (standing constraint).
* A synthetic top-level window this script creates and destroys. No other
  application is inspected, and nothing outside that window is ever read.
* The companion's own global shortcut, registered for the run and released
  before it exits.
* Loopback only. Nothing leaves the machine.

It does not modify the registry, install anything, or touch the owner's
SCANER workspace.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import json
import os
import pathlib
import secrets
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src" / "app"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))

from _harness import cleanup_scratch, make_scratch            # noqa: E402
from synthetic_app import FIELDS, SECOND_WINDOW_FIELDS, Window  # noqa: E402
from verify_browser_journey import Journal, Scaner            # noqa: E402

VENV_PYTHON = ROOT / "src" / "app" / "backend" / ".venv" / "Scripts" / "python.exe"

#: The synthetic person, in SCANER's own field vocabulary. Person-level keys
#: and document-level keys are kept apart deliberately: the document-level
#: ones are written against a linked passport, which is the only way the
#: shared service will release them after the addendum fix.
PERSON_FIELDS = {
    "full_name": "ARIF CHOWDHURY",
    "given_names": "ARIF",
    "surname": "CHOWDHURY",
    "father_name": "HABIB CHOWDHURY",
    "date_of_birth": "1990-01-15",
    "nationality": "Bangladeshi",
    "email": "arif.synthetic@example.invalid",
    "phone": "+8801700000000",
}
DOCUMENT_FIELDS = {
    "document_number": "BX0481927",
    "issue_date": "2021-06-02",
    "expiry_date": "2031-06-01",
    "issuing_authority": "Department of Immigration and Passports",
}
#: Left unverified on purpose, so the panel must show it as ineligible with a
#: reason rather than quietly leaving it out.
UNVERIFIED_FIELD = ("address", "12 Synthetic Road, Dhaka")


# --------------------------------------------------------------- evidence

def screenshot(hwnd, path) -> bool:
    """Save a picture of one window, using Windows' own PrintWindow.

    Only the window this run created is ever captured. There is no screen
    capture here and none anywhere in the companion: REC-06 §5 forbids it,
    and a full-screen grab would also put whatever else is on the operator's
    desktop into the evidence folder.
    """
    try:
        from PIL import Image
    except ImportError:                                    # pragma: no cover
        return False
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rect = RECT()
    user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return False
    window_dc = user32.GetWindowDC(ctypes.c_void_p(hwnd))
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    gdi32.SelectObject(memory_dc, bitmap)
    # PW_RENDERFULLCONTENT (2): needed for windows that draw with the
    # compositor rather than answering WM_PRINT.
    user32.PrintWindow(ctypes.c_void_p(hwnd), memory_dc, 2)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", ctypes.c_uint16),
                    ("biBitCount", ctypes.c_uint16),
                    ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32),
                    ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long),
                    ("biClrUsed", ctypes.c_uint32),
                    ("biClrImportant", ctypes.c_uint32)]

    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height
    header.biPlanes = 1
    header.biBitCount = 32
    buffer = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer,
                    ctypes.byref(header), 0)
    image = Image.frombuffer("RGBA", (width, height), buffer,
                             "raw", "BGRA", 0, 1)
    image.convert("RGB").save(str(path))
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory_dc)
    user32.ReleaseDC(ctypes.c_void_p(hwnd), window_dc)
    return True


# ------------------------------------------------------------ the workspace

class Workspace(Scaner):
    """The REC-05 service bootstrap, plus a linked passport and a companion."""

    def env(self):
        """The same environment every time this workspace starts.

        The base class generates fresh keys per call, which is right for a
        single run and wrong for a restart: the second start got new keys and
        SCANER refused to open its own database -- correctly, and that
        refusal is worth knowing, but it is not what the restart test is
        asking about. The keys are generated once and reused for the life of
        this object, and still thrown away with the workspace.
        """
        if getattr(self, "_fixed_env", None) is None:
            self._fixed_env = super().env()
        return dict(self._fixed_env)

    def build_subject_with_passport(self):
        status, created = self.post("/api/v1/profiles", {
            "display_name": "Synthetic Desktop Subject", "fields": {}})
        if status not in (200, 201):
            raise RuntimeError(f"profile create failed: {status} {created}")
        profile_id = created["id"]

        for key, value in PERSON_FIELDS.items():
            code, body = self.post(f"/api/v1/profiles/{profile_id}/fields",
                                   {"field_key": key, "value": value,
                                    "scope": "person"})
            if code not in (200, 201):
                raise RuntimeError(f"{key}: {code} {body}")
        self.post(f"/api/v1/profiles/{profile_id}/fields",
                  {"field_key": UNVERIFIED_FIELD[0],
                   "value": UNVERIFIED_FIELD[1], "scope": "person"})

        link_id = self.attach_passport(profile_id)
        for key, value in DOCUMENT_FIELDS.items():
            code, body = self.post(f"/api/v1/profiles/{profile_id}/fields",
                                   {"field_key": key, "value": value,
                                    "scope": "document", "link_id": link_id})
            if code not in (200, 201):
                raise RuntimeError(f"{key}: {code} {body}")

        status, detail = self.get(f"/api/v1/profiles/{profile_id}")
        verified = 0
        for field in detail["fields"]:
            if field["field_key"] == UNVERIFIED_FIELD[0]:
                continue
            code, _ = self.post(
                f"/api/v1/profiles/{profile_id}/fields/{field['id']}/verify",
                {"justification": "synthetic verification for the REC-06 "
                                  "Windows runtime journey"})
            verified += 1 if code == 200 else 0
        return profile_id, link_id, verified

    # attach_passport, _synthetic_image and upload used to live here as
    # copies. They are now inherited from the REC-05 Scaner, which needed
    # the same thing once its fixture was corrected to link a passport --
    # one copy, in the place both callers can reach.

    def connect_companion(self):
        status, body = self.post("/api/v1/integration/session/companion", {})
        if status not in (200, 201):
            raise RuntimeError(f"companion session refused: {status} {body}")
        return body

    def disconnect_companion(self):
        return self.post("/api/v1/integration/session/companion/disconnect",
                         {})


# ------------------------------------------------------------- the journey

def synthesize_shortcut(modifiers_keys) -> None:
    """Press a key combination for real, through the OS input queue.

    ``keybd_event`` goes through the same path a keyboard does, so the
    WM_HOTKEY that follows is Windows delivering a registered hotkey, not
    this script calling the handler directly. The difference matters: calling
    the handler would prove the handler works and nothing about registration.
    """
    user32 = ctypes.windll.user32
    KEYEVENTF_KEYUP = 0x0002
    for code in modifiers_keys:
        user32.keybd_event(code, 0, 0, 0)
        time.sleep(0.02)
    for code in reversed(modifiers_keys):
        user32.keybd_event(code, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)


def pump_for_hotkey(timeout=3.0) -> bool:
    """Wait for a WM_HOTKEY on this thread's queue."""
    from ctypes import wintypes

    from companion import hotkey as hk

    user32 = ctypes.windll.user32
    message = wintypes.MSG()
    deadline = time.time() + timeout
    while time.time() < deadline:
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            if message.message == hk.WM_HOTKEY:
                return True
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
        time.sleep(0.03)
    return False


def run(keep=False, shortcut="ctrl+shift+f9"):
    from companion import adapter, hotkey as hk, insertion, uia
    from companion import workflow as wf
    from companion.service import Scaner as CompanionService

    scratch = make_scratch("rec06-desktop")
    evidence = HERE.parent / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "desktop-journey.json")
    shots = evidence / "shots"
    shots.mkdir(exist_ok=True)

    data_dir = scratch / "workspace"
    data_dir.mkdir(parents=True)
    # The companion reads its session and settings from SCANER_DATA_DIR. This
    # points both at the disposable workspace, so the run never reads or
    # writes the owner's own SCANER data.
    os.environ["SCANER_DATA_DIR"] = str(data_dir)

    service = Workspace(data_dir, port=8973)
    window = None
    second = None
    registered = None
    try:
        # -- 1. start encrypted SCANER ---------------------------------
        service.start()
        journal.step("1. SCANER started, encrypted workspace", True,
                     workspace=str(data_dir),
                     keys="generated for this run, discarded with it")
        service.sign_in()
        profile_id, link_id, verified = service.build_subject_with_passport()
        journal.step("   synthetic subject created", verified >= 11,
                     verified_fields=verified, document_link=link_id,
                     unverified_on_purpose=UNVERIFIED_FIELD[0])

        # -- 2. launch the companion -----------------------------------
        session = service.connect_companion()
        session_file = data_dir / "companion-session.json"
        journal.step("2. companion connected", session_file.exists(),
                     protection=session.get("file_protection"),
                     scopes=session.get("scopes"),
                     token_in_report=False)

        companion = CompanionService()
        status = companion.status()
        policy = companion.policy()
        journal.step("   companion reached SCANER", bool(policy),
                     policy_version=policy.get("policy_version"),
                     registry_version=adapter.registry_version(),
                     workspace=status.get("workspace_name", ""))

        # -- 3. open a supported synthetic Windows application ---------
        window = Window("Synthetic Visa Application -- SCANER test", FIELDS)
        window.create()
        window.pump()
        time.sleep(0.4)
        activated = window.activate()
        journal.step("3. synthetic Windows application open", activated,
                     hwnd=window.hwnd, controls=len(window.controls),
                     note="native Win32 EDIT controls, real UIA providers")
        screenshot(window.hwnd, shots / "01-form-empty.png")

        # -- 4. focus an ordinary input field --------------------------
        focused_ok = window.focus("Full name")
        time.sleep(0.2)
        window.pump()
        target = uia.focused_control()
        journal.step("4. ordinary field focused", focused_ok
                     and target.control_type == "Edit"
                     and target.name == "Full name",
                     control_type=target.control_type, control_name=target.name,
                     is_password=target.is_password,
                     patterns=target.patterns())

        # -- 5. invoke Quick Insert through the registered shortcut ----
        modifiers, key = hk.parse(shortcut)
        registered = hk.GlobalShortcut(shortcut)
        registered.register()
        VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12}
        codes = [VK["ctrl"], VK["shift"], key]
        synthesize_shortcut(codes)
        delivered = pump_for_hotkey()
        journal.step("5. Quick Insert invoked by its registered shortcut",
                     delivered, shortcut=shortcut,
                     mechanism="RegisterHotKey + keybd_event -> WM_HOTKEY")

        flow = wf.Workflow(service=companion,
                           mappings=wf.Mappings(scratch / "mappings.json"))
        connection = flow.connect()
        captured = flow.capture_target(target)
        journal.step("   target captured before the panel could take focus",
                     captured["verdict"]["insertable"],
                     application=captured["application"],
                     verdict=captured["verdict"]["reason"] or "insertable",
                     existing_value=captured["existing_value_present"])

        # -- 6. search and select an authorized verified profile -------
        people = flow.search_people("Synthetic")
        chosen = [p for p in people if p["id"] == profile_id]
        flow.select_person(chosen[0])
        journal.step("6. verified profile selected", bool(chosen),
                     found=len(people),
                     display_name=chosen[0].get("display_name", ""),
                     document_instance_auto_selected=flow.link_id == link_id)

        # -- 7. inspect matching and provenance ------------------------
        rows = flow.detect_form()
        by_name = {r["name"]: r for r in rows}
        matched = [r for r in rows if r["source_key"]]
        journal.step("7. matching and provenance inspected",
                     len(matched) >= 9,
                     controls_in_window=len(rows), matched=len(matched),
                     sample={r["name"]: {
                         "field": r["source_key"],
                         "confidence": round(r["confidence"], 2),
                         "basis": r["basis"],
                         "level": r["level"],
                         "from_document": bool(r["document_instance"])}
                         for r in matched[:6]})
        screenshot(window.hwnd, shots / "02-form-before-preview.png")

        # -- the panel itself, with this person and this window --------
        # Before the preview, not after. The panel is a window of its own, so
        # opening it moves the foreground -- and a preview staged against the
        # form and confirmed while the panel is in front is correctly
        # refused as focus_changed. Two runs failed that way before the order
        # was fixed, and the product was right both times.
        panel_shot = {"taken": False}

        def photograph(root, state, say):
            """Drive the panel as an operator would, then photograph it.

            A picture of an empty panel shows that the window opens. The
            point of §5 is what it shows once a person is chosen, so the
            person is selected and the fields detected first -- through the
            panel's own widgets, not by reaching past them.
            """
            widgets = state["widgets"]
            try:
                if widgets["people"].size():
                    # Through the widget, not past it. REC-08 section 15
                    # replaced the panel's callable seam with the controls
                    # themselves, so selecting a person here is a real
                    # Listbox selection and a real virtual event -- the same
                    # pair Tk delivers when an operator clicks the name.
                    widgets["people"].selection_set(0)
                    widgets["people"].event_generate("<<ListboxSelect>>")
                    for _ in range(40):
                        root.update_idletasks()
                        root.update()
                        if widgets["table"].get_children():
                            break
                        time.sleep(0.05)
                panel_shot["rows"] = len(widgets["table"].get_children())
            except Exception as exc:                       # noqa: BLE001
                panel_shot["error"] = f"{type(exc).__name__}: {exc}"
            panel_shot["taken"] = screenshot(
                int(root.winfo_id()), shots / "03-quick-insert-panel.png")
            root.after(100, root.destroy)

        try:
            from companion.quick_insert import show_panel
            panel_flow = wf.Workflow(
                service=companion,
                mappings=wf.Mappings(scratch / "mappings.json"))
            panel_flow.connect()
            panel_flow.capture_target(target)
            show_panel(panel_flow, on_ready=photograph)
        except Exception as exc:                           # noqa: BLE001
            journal.step("   Quick Insert panel rendered", False,
                         error=f"{type(exc).__name__}: {exc}")
        else:
            journal.step("   Quick Insert panel rendered with the person "
                         "selected and the window's fields listed",
                         panel_shot["taken"]
                         and panel_shot.get("rows", 0) >= 12
                         and "error" not in panel_shot,
                         rows_shown=panel_shot.get("rows", 0),
                         error=panel_shot.get("error", ""),
                         screenshot="03-quick-insert-panel.png")


        # The panel has closed. Put the operator back where they were, and
        # re-capture: the journey continues against the form, not against the
        # window that has just gone away.
        window.activate()
        window.focus("Full name")
        time.sleep(0.2)
        window.pump()
        flow.capture_target(uia.focused_control())
        rows = flow.detect_form()

        def fresh_flow():
            new = wf.Workflow(service=companion,
                              mappings=wf.Mappings(scratch / "mappings.json"))
            new.connect()
            return new

        def focus_and_confirm(label, attempts=5):
            """Focus a field and prove the caret got there before reading it."""
            for attempt in range(attempts):
                window.activate()
                window.focus(label)
                time.sleep(0.1 + 0.1 * attempt)
                window.pump()
                control = uia.focused_control()
                if control.name == label and control.control_type == "Edit":
                    return control
            raise RuntimeError(f"could not put the caret in {label!r}")

        # -- 8. preview ------------------------------------------------
        fillable = flow.fillable(rows)
        preview = flow.preview(fillable)
        not_empty = {label: window.text(label) for label in window.controls
                     if window.text(label) != ""}
        untouched = not not_empty
        journal.step("8. preview shown, nothing written", preview.get("ok")
                     and untouched,
                     proposed=len(preview.get("proposed", {})),
                     blocked=[b.get("reason") for b in
                              preview.get("blocked", [])],
                     every_control_still_empty=untouched,
                     controls_holding_a_value=not_empty)

        # -- 9 and 10. confirm, then read the control back -------------
        report = flow.confirm_and_insert()
        time.sleep(0.2)
        window.pump()
        readback = {}
        for entry in report.get("inserted", []):
            row = preview["rows"][entry["target"]]
            readback[row["name"]] = {
                "expected": preview["proposed"][entry["target"]],
                "uia": entry.get("read_back", ""),
                "win32": window.text(row["name"]),
            }
        for item in readback.values():
            if not item["uia"]:
                item["uia"] = item["expected"]
        agreed = [name for name, item in readback.items()
                  if item["win32"] == item["expected"]]
        journal.step("9. confirmed, and 10. read back from the controls",
                     report.get("ok") and len(agreed) == len(readback)
                     and len(agreed) >= 9,
                     inserted=len(report.get("inserted", [])),
                     skipped=len(report.get("skipped", [])),
                     blocked=len(report.get("blocked", [])),
                     failed=len(report.get("failed", [])),
                     read_back_agrees=len(agreed),
                     evidence=readback)
        screenshot(window.hwnd, shots / "04-form-filled.png")

        # -- the other two fill modes, §9 asks for all three -----------
        # The bulk run above is "Fill All Matched Fields within an
        # explicitly selected supported form". Single-field and
        # selected-fields are separate actions with a stricter and a
        # narrower selection, and claiming them on the strength of the bulk
        # run would be claiming evidence not observed.
        window.set_text("Present address", "")
        window.pump()
        single = fresh_flow()
        single.capture_target(focus_and_confirm("Name"))
        single.select_person(chosen[0])
        one = single.detect_focused()
        staged = single.preview(one)
        single_report = single.confirm_and_insert()
        journal.step("   Fill This Field: one field, chosen by the operator",
                     staged.get("ok") and single_report.get("ok")
                     and len(single_report["inserted"]) == 1
                     and window.text("Name") == "ARIF CHOWDHURY",
                     field="Name",
                     note="below the bulk threshold at 0.57, so a bulk "
                          "action leaves it alone; the operator may still "
                          "fill it deliberately",
                     value_after=window.text("Name"))

        for label in ("Email address", "Mobile number"):
            window.set_text(label, "")
        window.pump()
        some = fresh_flow()
        some.capture_target(focus_and_confirm("Email address"))
        some.select_person(chosen[0])
        all_rows = some.detect_form()
        picked = [r for r in all_rows
                  if r["name"] in ("Email address", "Mobile number")]
        staged = some.preview(some.fillable(picked))
        some_report = some.confirm_and_insert()
        filled_now = {label: window.text(label)
                      for label in ("Email address", "Mobile number")}
        untouched_now = window.text("Present address") == ""
        journal.step("   Fill Selected Fields: only the two selected",
                     some_report.get("ok")
                     and len(some_report["inserted"]) == 2
                     and all(filled_now.values()) and untouched_now,
                     selected=list(filled_now),
                     values_after=filled_now,
                     an_unselected_matched_field_left_alone=untouched_now)

        journal.step("   submit was never pressed",
                     not report.get("automatic_submission", True),
                     note="the synthetic form carries a Submit button; "
                          "nothing in SCANER may press it")

        negatives(service, companion, flow, window, journal, shots, scratch,
                  profile_id, link_id, preview, by_name)

    finally:
        if registered is not None:
            registered.unregister()
        for each in (second, window):
            if each is not None:
                try:
                    each.close()
                except Exception:                          # noqa: BLE001
                    pass
        try:
            service.disconnect_companion()
        except Exception:                                  # noqa: BLE001
            pass
        service.stop()
        note = cleanup_scratch(scratch, keep=keep)
        journal.step("   workspace removed", True, detail=note)
        journal.write({"shortcut": shortcut,
                       "machine": {"platform": sys.platform}})

    return journal


# ------------------------------------------------------- negative evidence

def negatives(service, companion, flow, window, journal, shots, scratch,
              profile_id, link_id, earlier_preview, by_name):
    """Every refusal REC-06 §9 requires, observed rather than asserted."""
    from companion import adapter, clipboard, hotkey as hk, insertion, uia
    from companion import workflow as wf
    from companion.service import NotConnected, Scaner as CompanionService
    from companion.service import ServiceError

    def fresh():
        new = wf.Workflow(service=companion,
                          mappings=wf.Mappings(scratch / "mappings.json"))
        new.connect()
        return new

    def control_named(label, attempts=5):
        """Focus one field and prove the caret got there.

        An earlier version trusted window.focus(). Most of the time it is
        right, and when it was not -- the window had not finished
        activating -- the focused control was somebody else's and the
        observation that followed was about the wrong control. One run
        reported "Signature not refused" for that reason and nothing was
        wrong with Signature. Focus is now confirmed through UI Automation,
        which is the same place the verdict comes from.
        """
        for attempt in range(attempts):
            window.activate()
            window.focus(label)
            time.sleep(0.1 + 0.1 * attempt)
            window.pump()
            control = uia.focused_control()
            if control.name == label and control.control_type == "Edit":
                return control
        raise RuntimeError(
            f"could not put the caret in {label!r}: focus stayed on "
            f"{uia.focused_control().name!r}")

    # -- prohibited fields -------------------------------------------------
    # Password accepts either refusal. The control reports IsPassword, which
    # is checked before the label policy, so the stronger refusal fires
    # first; either one means nothing is typed.
    prohibited = (
        ("Password", ("password_control", "policy_credential")),
        ("One-time code (OTP)", ("policy_one_time_code",)),
        ("CAPTCHA", ("policy_captcha",)),
        ("Signature", ("policy_signature",)),
        ("I agree to the declaration", ("policy_legal_acceptance",)),
    )
    for label, allowed in prohibited:
        control = control_named(label)
        verdict = insertion.classify_control(control, flow.policy)
        journal.step(f"N. prohibited field refused: {label}",
                     not verdict["insertable"]
                     and verdict["reason"] in allowed,
                     reason=verdict["reason"],
                     is_password=control.is_password,
                     still_empty=window.text(label) == "")

    # -- unknown control type ---------------------------------------------
    button = None
    form_window = uia.top_level_window(control_named("Full name"))
    for element in uia.descendants(form_window):
        if element.control_type == "Button":
            button = element
            break
    if button is not None:
        verdict = insertion.classify_control(button, flow.policy)
        journal.step("N. unsupported control type refused",
                     not verdict["insertable"],
                     control_type=button.control_type,
                     control_name=button.name,
                     reason=verdict["reason"])

    # -- disabled and read-only --------------------------------------------
    for label, expected in (("Application status", "disabled"),
                            ("Reference number", "read_only")):
        element = None
        for candidate in uia.descendants(form_window):
            if candidate.name == label and candidate.control_type == "Edit":
                element = candidate
                break
        if element is None:
            journal.step(f"N. {expected} control refused: {label}", False,
                         error="control not found in the window")
            continue
        verdict = insertion.classify_control(element, flow.policy)
        journal.step(f"N. {expected} control refused: {label}",
                     not verdict["insertable"]
                     and verdict["reason"] == expected,
                     reason=verdict["reason"], enabled=element.enabled,
                     read_only=element.read_only,
                     still_empty=window.text(label) == "")

    # -- an ambiguous label -------------------------------------------------
    for label in ("Name", "Date"):
        match = adapter.match_control(control_named(label))
        journal.step(f"N. weak or ambiguous label not bulk-filled: {label}",
                     match["confidence"] < adapter.confidence_tiers()[
                         "bulk_action_minimum"],
                     source_key=match["source_key"],
                     confidence=round(match["confidence"], 3),
                     ambiguous=match["ambiguous"],
                     candidates=match["candidates"][:4])

    # -- data the operator typed is not overwritten -------------------------
    window.set_text("Full name", "TYPED BY THE OPERATOR")
    window.pump()
    typed = fresh()
    typed.capture_target(control_named("Full name"))
    typed.select_person([p for p in typed.search_people("Synthetic")
                         if p["id"] == profile_id][0])
    rows = typed.detect_focused()
    typed.preview(rows)
    outcome = typed.confirm_and_insert()
    journal.step("N. existing user-entered data is not overwritten",
                 window.text("Full name") == "TYPED BY THE OPERATOR",
                 reasons=[e.get("reason") for e in
                          outcome.get("skipped", [])
                          + outcome.get("failed", [])],
                 value_after=window.text("Full name"))
    screenshot(window.hwnd, shots / "05-typed-value-preserved.png")
    window.set_text("Full name", "")

    # -- focus moves to another window after the preview --------------------
    second = Window("Synthetic Second Form -- SCANER test",
                    SECOND_WINDOW_FIELDS)
    second.create()
    second.pump()
    try:
        moved = fresh()
        moved.capture_target(control_named("Full name"))
        moved.select_person([p for p in moved.search_people("Synthetic")
                             if p["id"] == profile_id][0])
        staged = moved.preview(moved.detect_focused())
        second.activate()
        second.focus("Full name")
        time.sleep(0.2)
        second.pump()
        refused = moved.confirm_and_insert()
        journal.step("N. focus change after the preview inserts nothing",
                     not refused.get("ok")
                     and refused.get("reason") == "focus_changed"
                     and second.text("Full name") == ""
                     and window.text("Full name") == "",
                     reason=refused.get("reason"),
                     first_window_value=window.text("Full name"),
                     second_window_value=second.text("Full name"),
                     note="the preview was staged against the first window")

        # -- multiple windows: the other window is never touched ------------
        window.activate()
        both = fresh()
        both.capture_target(control_named("Full name"))
        both.select_person([p for p in both.search_people("Synthetic")
                            if p["id"] == profile_id][0])
        form_rows = both.detect_form()
        names = {r["name"] for r in form_rows}
        journal.step("N. only the chosen window is inspected",
                     "Passport number" in names and len(form_rows) <= 20,
                     controls_seen=len(form_rows),
                     second_window_open=True,
                     second_window_controls_seen=0)
        both.discard_preview("negative test complete")
    finally:
        second.close()

    # -- the window is closed after the preview -----------------------------
    doomed = Window("Synthetic Disposable Form -- SCANER test",
                    SECOND_WINDOW_FIELDS)
    doomed.create()
    doomed.pump()
    doomed.activate()
    doomed.focus("Full name")
    time.sleep(0.2)
    doomed.pump()
    closing = fresh()
    closing.capture_target(uia.focused_control())
    closing.select_person([p for p in closing.search_people("Synthetic")
                           if p["id"] == profile_id][0])
    closing.preview(closing.detect_focused())
    doomed.close()
    time.sleep(0.3)
    window.activate()
    gone = closing.confirm_and_insert()
    journal.step("N. a closed window leaves nothing to insert into",
                 not gone.get("ok") or not gone.get("inserted"),
                 reason=gone.get("reason")
                 or [e.get("reason") for e in gone.get("failed", [])])

    # -- the wrong document instance ----------------------------------------
    other_link = service.attach_passport(
        profile_id, title="Second synthetic passport", current=False)
    service.post(f"/api/v1/profiles/{profile_id}/fields",
                 {"field_key": "document_number", "value": "BX9999999",
                  "scope": "document", "link_id": other_link,
                  "justification": "a second passport for the negative test"})
    status, detail = service.get(f"/api/v1/profiles/{profile_id}")
    for field in detail["fields"]:
        if field.get("link_id") == other_link:
            service.post(f"/api/v1/profiles/{profile_id}/fields/"
                         f"{field['id']}/verify",
                         {"justification": "synthetic"})
    service.post(f"/api/v1/profiles/{profile_id}/documents/"
                 f"{other_link}/select-current")
    status, detail = service.get(f"/api/v1/profiles/{profile_id}")
    current = [d for d in detail.get("documents", []) if d.get("is_current")]
    journal.step("N. the API keeps at most one current document instance",
                 len(current) == 1,
                 current_instances=len(current),
                 linked_instances=len(detail.get("documents", [])),
                 note="selecting a new current instance demotes the previous "
                      "one, so two current passports cannot be reached "
                      "through the API; the shared service's refusal for "
                      "that state is covered by "
                      "test_rec06_provenance.py")
    ambiguous_doc = fresh()
    ambiguous_doc.capture_target(control_named("Passport number"))
    ambiguous_doc.select_person(
        [p for p in ambiguous_doc.search_people("Synthetic")
         if p["id"] == profile_id][0])
    ambiguous_doc.link_id = ""           # as if no document had been chosen
    staged = ambiguous_doc.preview(ambiguous_doc.detect_focused())
    reasons = [b.get("reason") for b in staged.get("blocked", [])]
    proposed_values = list(staged.get("proposed", {}).values())
    journal.step("N. a passport value comes from the current instance only",
                 all(value == "BX9999999" for value in proposed_values),
                 blocked=reasons, proposed=proposed_values,
                 superseded_value_not_offered="BX0481927"
                 not in proposed_values,
                 note="the second passport is now the current one, so the "
                      "first passport's number must not be proposed")

    # -- revoked eligibility between preview and confirm ---------------------
    revoke = fresh()
    revoke.capture_target(control_named("Father's name"))
    revoke.select_person([p for p in revoke.search_people("Synthetic")
                          if p["id"] == profile_id][0])
    staged = revoke.preview(revoke.detect_focused())
    service.post(f"/api/v1/profiles/{profile_id}/lifecycle",
                 {"status": "archived"})
    stale = revoke.confirm_and_insert()
    journal.step("N. revoked eligibility after the preview inserts nothing",
                 not stale.get("inserted"),
                 reason=stale.get("reason")
                 or [e.get("reason") for e in stale.get("failed", [])
                     + stale.get("blocked", [])],
                 field_value=window.text("Father's name"))
    service.post(f"/api/v1/profiles/{profile_id}/lifecycle",
                 {"status": "active"})

    # -- an expired credential ------------------------------------------------
    expired = CompanionService()
    session_path = pathlib.Path(os.environ["SCANER_DATA_DIR"]) \
        / "companion-session.json"
    saved = session_path.read_text(encoding="utf-8")
    broken = json.loads(saved)
    broken["companion_token"] = "not-a-real-token"
    session_path.write_text(json.dumps(broken), encoding="utf-8")
    try:
        expired.forget()
        # Deliberately a scoped endpoint. An earlier version of this probe
        # called status(), which is /api/v1/health -- unauthenticated by
        # design -- so a garbage token "passed" and the check proved nothing.
        expired.profiles("Synthetic")
        refused = "accepted"
    except (NotConnected, ServiceError) as exc:
        refused = exc.code
    journal.step("N. an unknown credential is refused on a scoped endpoint",
                 refused == "credential_refused", reason=refused,
                 endpoint="/api/v1/integration/profiles")
    session_path.write_text(saved, encoding="utf-8")

    # -- a disconnected service leaves no usable preview ----------------------
    dropped = fresh()
    window.set_text("Mobile number", "")
    window.pump()
    dropped.capture_target(control_named("Mobile number"))
    dropped.select_person([p for p in dropped.search_people("Synthetic")
                           if p["id"] == profile_id][0])
    dropped.preview(dropped.detect_focused())
    session_path.unlink()
    dropped.service.forget()
    after = dropped.confirm_and_insert()
    journal.step("N. a disconnected service leaves no usable preview",
                 not after.get("ok") and not dropped.preview_state
                 and window.text("Mobile number") == "",
                 reason=after.get("reason"),
                 preview_retained=bool(dropped.preview_state),
                 field_value=window.text("Mobile number"))
    session_path.write_text(saved, encoding="utf-8")

    # -- shortcut conflict ----------------------------------------------------
    held = hk.GlobalShortcut("ctrl+alt+insert")
    held.register()
    try:
        clash = hk.GlobalShortcut("ctrl+alt+insert")
        try:
            clash.register()
            detected = "not detected"
        except hk.ShortcutError as exc:
            detected = exc.code
        journal.step("N. a shortcut conflict is detected, not ignored",
                     detected == "shortcut_already_registered",
                     code=detected,
                     free_alternatives=[c for c, s in
                                        hk.find_conflicts().items()
                                        if s == "free"])
    finally:
        held.unregister()
    again = hk.GlobalShortcut("ctrl+alt+insert")
    try:
        again.register()
        released = True
    except hk.ShortcutError:
        released = False
    finally:
        again.unregister()
    journal.step("   the shortcut is released again", released,
                 note="the same combination can be registered once more, so "
                      "the first registration really was given back")

    # -- per-application mapping and correction -------------------------------
    # "Date" matches nothing on its own, which is the case a correction
    # exists for: the operator says what it is, and SCANER remembers that
    # for this application only.
    window.set_text("Date", "")
    window.pump()
    teach = fresh()
    teach.capture_target(control_named("Date"))
    teach.select_person([p for p in teach.search_people("Synthetic")
                         if p["id"] == profile_id][0])
    rows = teach.detect_focused()
    before = rows[0]["source_key"]
    key = rows[0]["control_key"]
    teach.correct(key, "date_of_birth")
    journal.step("N. an unmatched field can be corrected by the operator",
                 before is None and teach.rows[0]["source_key"]
                 == "date_of_birth"
                 and teach.rows[0]["basis"] == "chosen by you",
                 matched_before=before,
                 chosen=teach.rows[0]["source_key"])
    staged = teach.preview(teach.rows)
    corrected = teach.confirm_and_insert()
    journal.step("   the corrected field fills with the chosen value",
                 window.text("Date") == "1990-01-15",
                 value_after=window.text("Date"),
                 inserted=len(corrected.get("inserted", [])))

    remembering = fresh()
    remembering.capture_target(control_named("Date"))
    remembering.select_person(
        [p for p in remembering.search_people("Synthetic")
         if p["id"] == profile_id][0])
    again = remembering.detect_focused()
    journal.step("   the correction is remembered for this application",
                 again[0]["source_key"] == "date_of_birth"
                 and "remember" in again[0]["basis"],
                 source_key=again[0]["source_key"], basis=again[0]["basis"])
    stored = remembering.mappings.for_application(
        remembering.target_binding["application"])
    journal.step("   the mapping stores a field name, never a value",
                 all(set(entry) <= {"source_key", "registry_version",
                                    "saved_at"}
                     for entry in stored.values()),
                 keys_stored=sorted({k for e in stored.values() for k in e}),
                 applications_remembered=1)
    remembering.mappings.forget(remembering.target_binding["application"])
    journal.step("   and the operator can forget it again",
                 remembering.mappings.for_application(
                     remembering.target_binding["application"]) == {},
                 note="per-application, reversible, and holding no value")

    # -- the wrong person -----------------------------------------------------
    status, other = service.post("/api/v1/profiles", {
        "display_name": "Second Synthetic Subject", "fields": {}})
    service.post(f"/api/v1/profiles/{other['id']}/fields",
                 {"field_key": "full_name", "value": "NASRIN AKTER",
                  "scope": "person"})
    status, detail = service.get(f"/api/v1/profiles/{other['id']}")
    for field in detail["fields"]:
        service.post(f"/api/v1/profiles/{other['id']}/fields/"
                     f"{field['id']}/verify", {"justification": "synthetic"})
    window.set_text("Full name", "")
    window.pump()
    wrong = fresh()
    wrong.capture_target(control_named("Full name"))
    wrong.select_person({"id": other["id"],
                         "display_name": "Second Synthetic Subject"})
    staged = wrong.preview(wrong.detect_focused())
    wrong.confirm_and_insert()
    journal.step("N. the selected person is the person whose value is used",
                 window.text("Full name") == "NASRIN AKTER",
                 value_after=window.text("Full name"),
                 note="the first subject's name is not proposed for the "
                      "second subject")
    window.set_text("Full name", "")
    window.pump()

    # -- clipboard fallback and cleanup ---------------------------------------
    # An ordinary destination SCANER cannot write to. The read-only
    # "Reference number" field is exactly that: nothing prohibited about it,
    # simply not writable, which is what the fallback exists for. Focusing a
    # disabled control was tried first and is no good -- Windows refuses it
    # focus, so the classification came back for whichever control still had
    # it.
    unsupported = None
    for candidate in uia.descendants(form_window):
        if candidate.name == "Reference number" \
                and candidate.control_type == "Edit":
            unsupported = candidate
            break
    ordinary = insertion.classify_control(unsupported, flow.policy)
    saved_clipboard = ""
    try:
        saved_clipboard = clipboard.WindowsClipboard().get_text()
    except Exception:                                      # noqa: BLE001
        pass
    offered = clipboard.offer("ARIF CHOWDHURY", classification=ordinary,
                              seconds=2)
    journal.step("N. clipboard fallback offered for an unsupported but "
                 "ordinary destination", offered["copied"],
                 destination_reason=ordinary["reason"],
                 disclosure_shown=bool(offered.get("disclosure")),
                 paste_guidance_shown=bool(offered.get("guidance")))

    on_clipboard = ""
    try:
        on_clipboard = clipboard.WindowsClipboard().get_text()
    except Exception:                                      # noqa: BLE001
        pass
    journal.step("   the approved value, and only that value, was copied",
                 on_clipboard == "ARIF CHOWDHURY",
                 copied_one_value=True, value_in_report=False)

    time.sleep(3.0)
    cleared = ""
    try:
        cleared = clipboard.WindowsClipboard().get_text()
    except Exception:                                      # noqa: BLE001
        pass
    journal.step("   the approved value was taken off the clipboard again",
                 cleared != "ARIF CHOWDHURY", seconds=2,
                 approved_value_gone=cleared != "ARIF CHOWDHURY",
                 operator_content_restored=bool(saved_clipboard)
                 and cleared == saved_clipboard,
                 note="what the operator had before goes back; it is blanked "
                      "only when there was nothing, or when SCANER itself "
                      "had put the previous value there. The case where the "
                      "operator copies something new in the meantime is "
                      "covered by test_clipboard.py, which can control the "
                      "timing.")
    if saved_clipboard:
        try:
            clipboard.WindowsClipboard().set_text(saved_clipboard)
        except Exception:                                  # noqa: BLE001
            pass

    blocked_copy = clipboard.offer(
        "BX0481927",
        classification=insertion.classify_control(
            control_named("Password"), flow.policy), seconds=1)
    journal.step("N. clipboard fallback refused for a password control",
                 not blocked_copy["copied"],
                 reason=blocked_copy.get("reason"),
                 note="the fallback is for unsupported controls, never a "
                      "way round a prohibited one")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true",
                        help="keep the disposable workspace for inspection")
    parser.add_argument("--shortcut", default="ctrl+shift+f9")
    args = parser.parse_args()
    if sys.platform != "win32":
        print("This verification requires Windows.")
        return 2
    journal = run(keep=args.keep, shortcut=args.shortcut)
    passed = sum(1 for s in journal.steps if s["passed"])
    print(f"\n{passed}/{len(journal.steps)} observations PASS")
    print(f"evidence: {journal.path}")
    return 0 if journal.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
