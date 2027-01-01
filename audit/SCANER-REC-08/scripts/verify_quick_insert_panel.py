"""REC-08 section 15: the Quick Insert panel, driven through its own buttons.

REC-06 verified that the companion can put a value into a native Windows
control. It did so by building a workflow object beside the panel and calling
``preview`` and ``confirm_and_insert`` on it. That proves the engine works. It
does not prove that the panel's buttons work, and section 15 asks for exactly
that distinction:

    "test the actual panel buttons through normal interaction rather than
    calling their underlying Python methods directly"

So this run opens the real panel and then touches nothing but widgets:

* text is typed into the search Entry and ``Search`` is activated with
  ``invoke()``, which is what Tk runs when a button is pressed;
* a person is chosen by setting the Listbox selection and generating the
  real ``<<ListboxSelect>>`` virtual event;
* fields are chosen by selecting rows in the Treeview and generating
  ``<<TreeviewSelect>>``;
* "Fill this field", "Fill all matched in this window" and "Confirm and
  insert" are each activated with ``invoke()``.

Between those activations the run reads the *Win32 control's own text*, which
is the only place an inserted value can actually be. A step passes when the
box contains what the panel said it would, and the step before it passes when
the box is still empty -- nothing is written until Confirm.

What this run touches
---------------------
A disposable SCANER workspace under the scratch root, encrypted with keys
made for the run and discarded with it; a synthetic Win32 window this script
creates and destroys; loopback only. No registry change, no installation, no
real person, document or portal, and the owner's own workspace is never
opened.

    python verify_quick_insert_panel.py [--evidence-dir NAME] [--keep]
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src" / "app"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-06" / "scripts"))

from _harness import cleanup_scratch, make_scratch              # noqa: E402
from synthetic_app import FIELDS, Window                         # noqa: E402
from verify_browser_journey import Journal                       # noqa: E402
from verify_desktop_journey import Workspace, screenshot         # noqa: E402

#: The field the single-field workflow fills, and the boxes the "all matched"
#: workflow should reach. Both are ordinary text fields in the synthetic form.
ONE_FIELD = "Full name"
FORBIDDEN = ("Password", "One-time code (OTP)", "CAPTCHA", "Signature",
             "I agree to the declaration")


def pump(window, root, seconds=0.25):
    """Let both message loops breathe: the form's and the panel's."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        window.pump(20)
        root.update_idletasks()
        root.update()
        time.sleep(0.02)


def rows_of(tree):
    return [tree.item(iid, "values") for iid in tree.get_children()]


def run(evidence_name="quick-insert", keep=False):
    from companion import uia
    from companion import workflow as wf
    from companion.quick_insert import show_panel
    from companion.service import Scaner as CompanionService

    scratch = make_scratch("rec08-quick-insert")
    evidence = HERE.parent / "evidence" / evidence_name
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "quick-insert-panel.json")

    data_dir = scratch / "workspace"
    data_dir.mkdir(parents=True)
    os.environ["SCANER_DATA_DIR"] = str(data_dir)

    service = Workspace(data_dir, port=8979)
    window = None
    try:
        service.start()
        service.sign_in()
        profile_id, link_id, verified = service.build_subject_with_passport()
        journal.step("a synthetic verified subject exists", verified >= 11,
                     verified_fields=verified, document_link=link_id,
                     workspace=str(data_dir))

        service.connect_companion()
        companion = CompanionService()
        journal.step("the companion reached SCANER",
                     bool(companion.policy()),
                     policy_version=companion.policy().get("policy_version"))

        window = Window("Synthetic Visa Application -- SCANER REC-08", FIELDS)
        window.create()
        window.pump()
        time.sleep(0.4)
        window.activate()
        window.focus(ONE_FIELD)
        time.sleep(0.2)
        window.pump()
        target = uia.focused_control()
        journal.step("an ordinary Win32 field has focus",
                     target.control_type == "Edit"
                     and target.name == ONE_FIELD,
                     control_type=target.control_type,
                     control_name=target.name,
                     hwnd=window.hwnd)

        flow = wf.Workflow(service=companion,
                           mappings=wf.Mappings(scratch / "mappings.json"))
        flow.connect()
        captured = flow.capture_target(target)
        journal.step("the destination was captured before the panel opened",
                     captured["verdict"]["insertable"],
                     application=captured["application"],
                     note="the panel is shown only after this point, so it "
                          "cannot capture its own search box")

        seen = {}

        def drive(root, state, say):
            """Everything below happens through widgets, nothing else."""
            w = state["widgets"]
            try:
                # -- the panel opened already knowing where it is going ----
                seen["destination_shown"] = ONE_FIELD in str(
                    [child.cget("text") for child in
                     root.winfo_children()[0].winfo_children()[0]
                     .winfo_children() if child.winfo_class() == "TLabel"])

                # -- 1. find the person, by typing and pressing Search -----
                w["search"].delete(0, "end")
                w["search"].insert(0, "Synthetic")
                w["search_button"].invoke()
                pump(window, root)
                seen["people_listed"] = w["people"].size()

                # -- 2. choose the person, through the Listbox -------------
                w["people"].selection_clear(0, "end")
                w["people"].selection_set(0)
                w["people"].event_generate("<<ListboxSelect>>")
                pump(window, root, 0.6)
                seen["field_rows"] = rows_of(w["table"])
                seen["instance_values"] = list(w["instance"].cget("values"))

                # -- 3. one field: select its row and press the button -----
                wanted = [iid for iid in w["table"].get_children()
                          if w["table"].item(iid, "values")[0] == "full_name"]
                w["table"].selection_set(wanted[:1])
                w["table"].event_generate("<<TreeviewSelect>>")
                pump(window, root)
                w["fill_this_field"].invoke()
                pump(window, root, 0.8)
                seen["proposal_rows"] = rows_of(w["proposal"])
                seen["confirm_enabled_after_preview"] = \
                    "disabled" not in w["confirm"].state()
                seen["box_before_confirm"] = window.text(ONE_FIELD)
                screenshot(int(root.winfo_id()),
                           evidence / "01-preview-before-confirm.png")

                # -- 4. and only now, Confirm ------------------------------
                w["confirm"].invoke()
                pump(window, root, 1.2)
                seen["box_after_confirm"] = window.text(ONE_FIELD)
                seen["status_after_confirm"] = w["status"].cget("text")
                seen["confirm_disabled_again"] = \
                    "disabled" in w["confirm"].state()
                screenshot(int(root.winfo_id()),
                           evidence / "02-after-confirm.png")

                # -- 5. all matched fields in this window ------------------
                w["fill_all"].invoke()
                pump(window, root, 1.2)
                seen["all_proposal_rows"] = rows_of(w["proposal"])
                seen["boxes_before_all_confirm"] = {
                    label: window.text(label)
                    for label, _ in FIELDS if label != ONE_FIELD}
                w["confirm"].invoke()
                pump(window, root, 2.0)
                seen["boxes_after_all_confirm"] = {
                    label: window.text(label) for label, _ in FIELDS}
                seen["all_status"] = w["status"].cget("text")
                seen["all_result_rows"] = rows_of(w["proposal"])
                screenshot(int(root.winfo_id()),
                           evidence / "03-after-fill-all.png")

                # -- 6. a disconnected service invalidates what is pending --
                w["table"].selection_set(
                    [iid for iid in w["table"].get_children()][:1])
                w["table"].event_generate("<<TreeviewSelect>>")
                w["fill_this_field"].invoke()
                pump(window, root, 0.8)
                seen["pending_before_disconnect"] = rows_of(w["proposal"])
                service.disconnect_companion()
                pump(window, root, 0.4)
                w["confirm"].invoke()
                pump(window, root, 1.0)
                seen["status_after_disconnect"] = w["status"].cget("text")
                seen["boxes_after_disconnect"] = {
                    label: window.text(label) for label, _ in FIELDS}
            except Exception as exc:                        # noqa: BLE001
                seen["error"] = f"{type(exc).__name__}: {exc}"
            root.after(100, root.destroy)

        show_panel(flow, on_ready=drive)

        if "error" in seen:
            journal.step("the panel was driven through its widgets", False,
                         error=seen["error"], reached=sorted(seen))
        else:
            journal.step("the panel was driven through its widgets", True,
                         mechanism="Entry.insert, Button.invoke, "
                                   "event_generate; no workflow method was "
                                   "called by this script after the panel "
                                   "opened")

        # ---- what the widgets showed, asserted ---------------------------
        rows = seen.get("field_rows", [])
        journal.step("the panel listed the window's fields with provenance",
                     len(rows) >= 12
                     and any(r[2] for r in rows),
                     rows=len(rows),
                     with_a_source=sum(1 for r in rows if r[2]),
                     sample=[list(r) for r in rows[:4]])

        blocked = {r[0]: r[3] for r in rows
                   if str(r[3]).startswith("blocked")}
        journal.step("credential and consent fields are refused by policy",
                     len(blocked) >= 4,
                     blocked=blocked)

        journal.step("Search found the person", seen.get("people_listed") == 1,
                     people_listed=seen.get("people_listed"))

        journal.step("Fill this field produced a proposal and armed Confirm",
                     len(seen.get("proposal_rows", [])) == 1
                     and seen.get("confirm_enabled_after_preview") is True,
                     proposal=[list(r) for r in seen.get("proposal_rows", [])],
                     confirm_enabled=seen.get(
                         "confirm_enabled_after_preview"))

        journal.step("nothing was written to the control before Confirm",
                     seen.get("box_before_confirm") == "",
                     box_contents=seen.get("box_before_confirm"))

        after = seen.get("box_after_confirm", "")
        journal.step("Confirm put the value in the real Win32 control",
                     after == "ARIF CHOWDHURY",
                     box_contents=after,
                     read_through="WM_GETTEXT on the control's own handle",
                     status=seen.get("status_after_confirm", ""))

        journal.step("Confirm disarmed itself afterwards",
                     seen.get("confirm_disabled_again") is True)

        before_all = seen.get("boxes_before_all_confirm", {})
        filled_all = {k: v for k, v in
                      seen.get("boxes_after_all_confirm", {}).items() if v}
        journal.step("Fill all matched filled several controls at once",
                     len(filled_all) >= 8
                     and not any(before_all.get(k) for k in before_all),
                     filled=filled_all,
                     empty_before_confirm=not any(before_all.values()),
                     status=seen.get("all_status", ""))

        journal.step("no credential or consent box was ever filled",
                     all(not seen.get("boxes_after_all_confirm", {}).get(
                         label) for label in FORBIDDEN),
                     values={label: seen.get(
                         "boxes_after_all_confirm", {}).get(label, "")
                         for label in FORBIDDEN})

        journal.step("a disconnected service invalidated the pending preview",
                     bool(seen.get("pending_before_disconnect"))
                     and "not" in seen.get("status_after_disconnect",
                                           "").lower(),
                     pending_rows=len(seen.get("pending_before_disconnect",
                                               [])),
                     status=seen.get("status_after_disconnect", ""))

        journal.write({
            "purpose": "REC-08 section 15: the Quick Insert panel driven "
                       "through its own widgets, against native Win32 "
                       "controls",
            "panel": "src/app/companion/quick_insert.py",
            "engine": "unchanged REC-06 UI Automation engine "
                      "(companion/uia.py, companion/insertion.py)",
            "observations": {k: v for k, v in seen.items()
                             if k != "field_rows"},
            "scope": {"real_documents": False, "registry_changed": False,
                      "software_installed": False,
                      "applications_inspected": "one synthetic Win32 window "
                                                "created by this script"},
        })
        print(json.dumps({"steps": len(journal.steps),
                          "passed": sum(1 for s in journal.steps
                                        if s["passed"]),
                          "evidence": str(evidence)}, indent=2))
        return 0 if journal.ok else 1
    finally:
        if window is not None:
            window.close()
        service.stop()
        if not keep:
            cleanup_scratch(scratch)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", default="quick-insert")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        print("Windows only.")
        return 2
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    return run(evidence_name=args.evidence_dir, keep=args.keep)


if __name__ == "__main__":
    raise SystemExit(main())
