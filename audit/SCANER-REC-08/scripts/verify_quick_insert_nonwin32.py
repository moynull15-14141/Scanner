"""REC-08 section 15: Quick Insert against a non-Win32 widget framework.

The Win32 journey proves insertion into controls Windows itself draws. Section
15 also asks for "at least one available non-Win32 framework or existing
approved office application", which is a different claim: those controls are
not Windows controls at all. A Chromium input is drawn by the renderer and
described to UI Automation by Chromium's own accessibility provider, so
nothing the companion relies on -- the control type, the value pattern, the
read-back -- comes from the same place it does in a Win32 EDIT.

Microsoft Edge is already present and already approved for this project's
browser work, so this run uses it, with a disposable profile and a synthetic
local page. Nothing is installed and no real site is opened.

The read-back is deliberately taken twice and from two different places: out
of the UI Automation value the companion wrote through, and out of the
renderer's own ``input.value`` over the debugging protocol. The second is the
page's own state -- what a form would submit -- and it is the one that
settles whether the insertion was real or only described.

    python verify_quick_insert_nonwin32.py [--evidence-dir NAME] [--keep]

Scope: loopback and file:// only. No registry change, no installation, no
real person, document or portal.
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

import cdp                                                      # noqa: E402
from _harness import cleanup_scratch, make_scratch              # noqa: E402
from verify_browser_journey import Journal                       # noqa: E402
from verify_desktop_journey import Workspace, screenshot         # noqa: E402

EDGE = pathlib.Path(r"C:\Program Files (x86)\Microsoft\Edge"
                    r"\Application\msedge.exe")

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Synthetic application form (non-Win32)</title></head>
<body style="font:14px Segoe UI;padding:24px">
<h1>Synthetic application form</h1>
<p>Rendered by Chromium. No Win32 control on this page.</p>
<form>
<p><label for="full_name">Full name</label><br>
   <input id="full_name" name="full_name" size="40"></p>
<p><label for="passport_number">Passport number</label><br>
   <input id="passport_number" name="passport_number" size="40"></p>
<p><label for="password">Password</label><br>
   <input id="password" name="password" type="password" size="40"></p>
</form></body></html>
"""


def run(evidence_name="quick-insert-nonwin32", keep=False):
    from companion import uia
    from companion import workflow as wf
    from companion.quick_insert import show_panel
    from companion.service import Scaner as CompanionService

    scratch = make_scratch("rec08-quick-insert-chromium")
    evidence = HERE.parent / "evidence" / evidence_name
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "quick-insert-nonwin32.json")

    data_dir = scratch / "workspace"
    data_dir.mkdir(parents=True)
    os.environ["SCANER_DATA_DIR"] = str(data_dir)

    page = scratch / "form.html"
    page.write_text(PAGE, encoding="utf-8")

    service = Workspace(data_dir, port=8981)
    browser = None
    try:
        if not EDGE.exists():
            journal.step("Microsoft Edge is available", False,
                         looked_for=str(EDGE),
                         note="recorded as environment-blocked; nothing was "
                              "installed")
            journal.write({"blocked": True})
            return 1

        service.start()
        service.sign_in()
        _, link_id, verified = service.build_subject_with_passport()
        service.connect_companion()
        companion = CompanionService()
        journal.step("SCANER and the companion are up", verified >= 11,
                     verified_fields=verified, document_link=link_id)

        browser = cdp.Browser(
            str(EDGE), str(scratch / "edge-profile"),
            # Chromium builds its accessibility tree lazily. Without this the
            # page's inputs are invisible to UI Automation and the companion
            # would correctly report that it found nothing -- which would
            # prove nothing about insertion.
            extra_args=("--force-renderer-accessibility",
                        "--no-first-run", "--no-default-browser-check"))
        browser.launch()
        _target, session = browser.open_page(page.as_uri())
        browser.pump(1.5)
        # Focus the field from inside the page, so the control that ends up
        # focused is the renderer's, reached the way a click reaches it.
        browser.evaluate(session,
                         "document.getElementById('full_name').focus(); "
                         "document.hasFocus()")
        browser.pump(1.0)

        target = uia.focused_control()
        journal.step("a Chromium input has focus and describes itself to UIA",
                     target.control_type == "Edit"
                     and not target.is_password,
                     control_type=target.control_type,
                     control_name=target.name,
                     process=target.process_name,
                     patterns=target.patterns(),
                     framework="Chromium renderer, not a Win32 EDIT")

        flow = wf.Workflow(service=companion,
                           mappings=wf.Mappings(scratch / "mappings.json"))
        flow.connect()
        captured = flow.capture_target(target)
        journal.step("the companion accepted it as a destination",
                     captured["verdict"]["insertable"],
                     application=captured["application"],
                     verdict=captured["verdict"]["reason"] or "insertable")

        seen = {}

        def drive(root, state, say):
            w = state["widgets"]
            try:
                w["search"].delete(0, "end")
                w["search"].insert(0, "Synthetic")
                w["search_button"].invoke()
                root.update()
                w["people"].selection_set(0)
                w["people"].event_generate("<<ListboxSelect>>")
                for _ in range(60):
                    root.update_idletasks()
                    root.update()
                    if w["table"].get_children():
                        break
                    time.sleep(0.05)
                seen["rows"] = [w["table"].item(i, "values")
                                for i in w["table"].get_children()]
                wanted = [i for i in w["table"].get_children()
                          if w["table"].item(i, "values")[0] == "full_name"]
                seen["full_name_row_found"] = bool(wanted)
                w["table"].selection_set(wanted[:1])
                w["table"].event_generate("<<TreeviewSelect>>")
                root.update()
                w["fill_this_field"].invoke()
                for _ in range(40):
                    root.update_idletasks()
                    root.update()
                    if w["proposal"].get_children():
                        break
                    time.sleep(0.05)
                seen["proposal"] = [w["proposal"].item(i, "values")
                                    for i in w["proposal"].get_children()]
                seen["confirm_armed"] = "disabled" not in w["confirm"].state()
                screenshot(int(root.winfo_id()),
                           evidence / "01-panel-over-chromium.png")
                w["confirm"].invoke()
                for _ in range(60):
                    root.update_idletasks()
                    root.update()
                    time.sleep(0.05)
                seen["status"] = w["status"].cget("text")
                seen["uia_read_back"] = target.read_value()
                screenshot(int(root.winfo_id()),
                           evidence / "02-after-confirm.png")
            except Exception as exc:                        # noqa: BLE001
                seen["error"] = f"{type(exc).__name__}: {exc}"
            root.after(100, root.destroy)

        show_panel(flow, on_ready=drive)

        journal.step("the panel was driven through its widgets",
                     "error" not in seen, error=seen.get("error", ""),
                     mechanism="Entry.insert, Button.invoke, event_generate")

        rows = seen.get("rows", [])
        blocked = {r[0]: r[3] for r in rows if str(r[3]).startswith("blocked")}
        journal.step("the panel listed the page's fields",
                     seen.get("full_name_row_found") is True,
                     rows=len(rows), sample=[list(r) for r in rows[:4]])
        journal.step("the password input is refused on this framework too",
                     any("password" in str(v) for v in blocked.values()),
                     blocked=blocked)
        journal.step("the browser's own address bar is never proposed",
                     all(str(r[3]) != "ready" for r in rows
                         if "address and search" in str(r[0]).lower()),
                     address_bar_rows=[list(r) for r in rows
                                       if "address and search"
                                       in str(r[0]).lower()],
                     note="the Edge frame window contains a real Edit for "
                          "the address bar; it is in the enumerated window, "
                          "so what matters is that nothing is offered for it")

        journal.step("Fill this field proposed a value and armed Confirm",
                     len(seen.get("proposal", [])) == 1
                     and seen.get("confirm_armed") is True,
                     proposal=[list(r) for r in seen.get("proposal", [])])

        page_value = browser.evaluate(
            session, "document.getElementById('full_name').value") or ""
        password_value = browser.evaluate(
            session, "document.getElementById('password').value") or ""

        journal.step("the value is in the renderer's own input state",
                     page_value == "ARIF CHOWDHURY",
                     page_value=page_value,
                     uia_read_back=seen.get("uia_read_back", ""),
                     read_through=["UIA ValuePattern",
                                   "Runtime.evaluate input.value"],
                     status=seen.get("status", ""))
        journal.step("the password input stayed empty", password_value == "",
                     page_value=password_value)

        journal.write({
            "purpose": "REC-08 section 15: Quick Insert against a non-Win32 "
                       "widget framework",
            "framework": "Chromium renderer in Microsoft Edge, accessibility "
                         "forced on, disposable profile, synthetic file:// "
                         "page",
            "claim_limits": "One non-Win32 framework was verified. This says "
                            "nothing about WPF, WinUI, Java, Qt or Electron "
                            "applications, and nothing about any other "
                            "machine. Universal Windows compatibility is not "
                            "claimed.",
            "observations": {k: v for k, v in seen.items() if k != "rows"},
            "scope": {"real_documents": False, "real_sites_opened": False,
                      "registry_changed": False,
                      "software_installed": False},
        })
        print(json.dumps({"steps": len(journal.steps),
                          "passed": sum(1 for s in journal.steps
                                        if s["passed"]),
                          "evidence": str(evidence)}, indent=2))
        return 0 if journal.ok else 1
    finally:
        if browser is not None:
            browser.close()
            browser.discard_profile()
        service.stop()
        if not keep:
            cleanup_scratch(scratch)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", default="quick-insert-nonwin32")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        print("Windows only.")
        return 2
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    return run(evidence_name=args.evidence_dir, keep=args.keep)


if __name__ == "__main__":
    raise SystemExit(main())
