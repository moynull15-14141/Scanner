"""The Quick Insert panel.

A thin view over :mod:`companion.workflow`. Every rule lives there or on the
server; this file arranges widgets and shows what it was told. The UI
Automation engine underneath is REC-06's and is not touched here.

Two details that are not cosmetic:

* The panel is shown **after** the target control has been captured. It takes
  focus the instant it appears, so a panel that captured the target on open
  would always find its own search box.
* Nothing is written to the target until Confirm, and the panel has no path
  that skips Preview. The buttons differ only in how many rows they select.

What REC-08 changed
-------------------
The layout. The old panel was a column of widgets packed top to bottom with
five numbered headings, a listbox of people, a combobox that appeared and
disappeared, and a scrolling text log that was both the preview and the
result. An operator filling one field had to read a transcript to find out
what would be typed.

It is now three zones -- what SCANER is attached to, who it is filling for,
and what it would write -- with the proposal in a table of its own, the
actions where the eye ends up, and one status line that says the current
state of the panel in a sentence. Keyboard throughout, accessible names on
every control, and a visible focus ring Tk gives for free once the widgets
are in a sensible tab order.

And the verification seam changed. The panel used to hand its *functions* to
the harness -- ``widgets["fill"]``, ``widgets["confirm_and_insert"]`` -- so a
run could report that Quick Insert worked while never pressing a button.
Section 15 asks for the opposite, so the panel now exposes the **widgets**
and the harness activates them.
"""
from __future__ import annotations

SHORTCUT = "ctrl+shift+space"

#: Tk has no real theme engine to speak of, so the "design system" here is
#: four fonts, two colours and consistent padding. It is enough to make the
#: panel look like one thing rather than a form built by accretion.
FONT = "Segoe UI"
TITLE = (FONT, 11, "bold")
LABEL = (FONT, 9, "bold")
BODY = (FONT, 9)
MUTED = "#5b6b80"
BAD = "#a01b1b"
OK = "#1a7f4b"
PAD = 10


def show_panel(workflow, *, on_close=None,
               on_ready=None):                             # pragma: no cover
    """Open the panel for one activation of the shortcut.

    ``on_ready`` is called once with the window after it has been built and
    filled. The runtime verification harness uses it to drive the real panel
    and close it again; nothing in the product passes it.
    """
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("SCANER Quick Insert")
    root.attributes("-topmost", True)
    root.geometry("900x660")
    root.minsize(760, 560)
    style = ttk.Style(root)
    try:
        style.theme_use("vista")
    except tk.TclError:                                    # pragma: no cover
        pass
    style.configure("Muted.TLabel", foreground=MUTED, font=BODY)
    style.configure("Bad.TLabel", foreground=BAD, font=BODY)
    style.configure("Ok.TLabel", foreground=OK, font=BODY)
    style.configure("Heading.TLabel", font=LABEL)

    state = {"rows": [], "selected": set(), "preview": None}

    outer = ttk.Frame(root, padding=PAD)
    outer.pack(fill="both", expand=True)
    outer.columnconfigure(0, weight=1)
    outer.rowconfigure(2, weight=3)
    outer.rowconfigure(3, weight=2)

    # ---------------------------------------------------------------- zone 1
    # What SCANER is attached to: the service, and the control that had focus
    # when the shortcut was pressed. Both are facts about this activation and
    # neither changes while the panel is open, so they sit at the top and
    # stay there.
    attached = ttk.LabelFrame(outer, text="SCANER", padding=(PAD, 6))
    attached.grid(row=0, column=0, sticky="ew")
    attached.columnconfigure(1, weight=1)

    connection = workflow.connect()
    connected = bool(connection["connected"])
    ttk.Label(attached, text="Service", style="Heading.TLabel").grid(
        row=0, column=0, sticky="w", padx=(0, 8))
    ttk.Label(
        attached,
        text=("Connected · field policy "
              f"{connection.get('policy_version', '?')} · registry "
              f"{connection.get('registry_version', '?')}")
        if connected else f"Not connected — {connection.get('reason', '')}",
        style="Ok.TLabel" if connected else "Bad.TLabel").grid(
            row=0, column=1, sticky="w")
    if not connected and connection.get("explanation"):
        ttk.Label(attached, text=connection["explanation"], wraplength=820,
                  style="Muted.TLabel").grid(row=1, column=1, sticky="w")

    target = workflow.capture_target(workflow.target)
    identity = target["identity"]
    ttk.Label(attached, text="Destination", style="Heading.TLabel").grid(
        row=2, column=0, sticky="w", padx=(0, 8), pady=(4, 0))
    ttk.Label(attached,
              text=f"{target['application']} · {identity['control_type']} "
                   f"\u201c{identity['name'][:70]}\u201d",
              font=BODY).grid(row=2, column=1, sticky="w", pady=(4, 0))
    insertable = bool(target["verdict"]["insertable"])
    if not insertable:
        ttk.Label(attached,
                  text="SCANER will not fill this: "
                       f"{target['verdict']['explanation']}",
                  wraplength=820, style="Bad.TLabel").grid(
                      row=3, column=1, sticky="w")

    # ---------------------------------------------------------------- zone 2
    # Who it is filling for. The document instance lives here too, beside the
    # person, because it is part of the same answer: which evidence.
    person = ttk.LabelFrame(outer, text="Fill from", padding=(PAD, 6))
    person.grid(row=1, column=0, sticky="ew", pady=(8, 0))
    person.columnconfigure(1, weight=1)

    ttk.Label(person, text="Person", style="Heading.TLabel").grid(
        row=0, column=0, sticky="w", padx=(0, 8))
    search_row = ttk.Frame(person)
    search_row.grid(row=0, column=1, sticky="ew")
    search_row.columnconfigure(0, weight=1)
    search = ttk.Entry(search_row, font=BODY)
    search.grid(row=0, column=0, sticky="ew")
    search_button = ttk.Button(search_row, text="Search")
    search_button.grid(row=0, column=1, padx=(6, 0))

    people = tk.Listbox(person, height=4, font=BODY,
                        exportselection=False, activestyle="dotbox")
    people.grid(row=1, column=1, sticky="ew", pady=(4, 0))
    found: list[dict] = []

    ttk.Label(person, text="Document", style="Heading.TLabel").grid(
        row=2, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
    instance = ttk.Combobox(person, state="readonly", font=BODY)
    instance.grid(row=2, column=1, sticky="ew", pady=(6, 0))
    instance_note = ttk.Label(
        person, text="Choose a person first.", style="Muted.TLabel")
    instance_note.grid(row=3, column=1, sticky="w")
    instances: list[dict] = []

    # ---------------------------------------------------------------- zone 3
    # What SCANER has found in the window, and what it would write. Two
    # tables, not one scrolling transcript: the first is what exists, the
    # second is what would happen, and the operator approves the second.
    fields_box = ttk.LabelFrame(outer, text="Fields in this window",
                                padding=(PAD, 6))
    fields_box.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
    fields_box.columnconfigure(0, weight=1)
    fields_box.rowconfigure(0, weight=1)

    table = ttk.Treeview(fields_box,
                         columns=("field", "confidence", "source", "status"),
                         show="headings", selectmode="extended")
    for column, heading, width, anchor in (
            ("field", "SCANER field", 190, "w"),
            ("confidence", "Confidence", 90, "center"),
            ("source", "Comes from", 280, "w"),
            ("status", "Status", 260, "w")):
        table.heading(column, text=heading)
        table.column(column, width=width, anchor=anchor)
    table.grid(row=0, column=0, sticky="nsew")
    field_scroll = ttk.Scrollbar(fields_box, orient="vertical",
                                 command=table.yview)
    field_scroll.grid(row=0, column=1, sticky="ns")
    table.configure(yscrollcommand=field_scroll.set)

    preview_box = ttk.LabelFrame(outer, text="What SCANER would type",
                                 padding=(PAD, 6))
    preview_box.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
    preview_box.columnconfigure(0, weight=1)
    preview_box.rowconfigure(0, weight=1)

    proposal = ttk.Treeview(preview_box,
                            columns=("field", "value", "source", "note"),
                            show="headings", selectmode="none", height=5)
    for column, heading, width, anchor in (
            ("field", "Field", 190, "w"),
            ("value", "Value", 230, "w"),
            ("source", "From", 230, "w"),
            ("note", "Note", 180, "w")):
        proposal.heading(column, text=heading)
        proposal.column(column, width=width, anchor=anchor)
    proposal.grid(row=0, column=0, sticky="nsew")
    proposal_scroll = ttk.Scrollbar(preview_box, orient="vertical",
                                    command=proposal.yview)
    proposal_scroll.grid(row=0, column=1, sticky="ns")
    proposal.configure(yscrollcommand=proposal_scroll.set)

    # One status line, in words, replacing the transcript. It says what the
    # panel is doing or why it refused; the tables say the rest.
    status = ttk.Label(outer, text="", style="Muted.TLabel", wraplength=860,
                       anchor="w", justify="left")
    status.grid(row=4, column=0, sticky="ew", pady=(6, 0))
    log: list[str] = []

    def say(text, tone="muted"):
        log.append(text)
        status.configure(text=text,
                         style={"bad": "Bad.TLabel", "ok": "Ok.TLabel"}
                         .get(tone, "Muted.TLabel"))

    # ---------------------------------------------------------------- people
    def do_search(*_):
        people.delete(0, "end")
        found.clear()
        if not connected:
            say("SCANER is not running, so there is nobody to fill from.",
                "bad")
            return
        for profile in workflow.search_people(search.get().strip()):
            found.append(profile)
            people.insert("end", profile.get("display_name", profile["id"]))
        say(f"{len(found)} person(s). Choose one to see what can be filled."
            if found else "No person matches that search.")

    search_button.configure(command=do_search)
    search.bind("<Return>", do_search)

    def status_of(row):
        if row["blocked_reason"]:
            return f"blocked — {row['blocked_reason']}"
        if row["ambiguous"]:
            return "ambiguous — choose a field"
        if not row["source_key"]:
            return "no match"
        if not row["eligible"]:
            reasons = ", ".join(row["eligibility_reasons"])
            return f"not eligible — {reasons}" if reasons \
                else "not held for this person"
        if row["existing_value_present"]:
            return "already has a value"
        return "ready"

    def source_of(row):
        if row["document_instance"]:
            doc = row["document_instance"]
            title = doc.get("document_title") or doc.get("document_type") \
                or "document"
            state_word = doc.get("state") or (
                "current" if doc.get("is_current") else "not current")
            return f"{title} · {state_word}"
        return "person record" if row["source_key"] else ""

    def render(rows):
        table.delete(*table.get_children())
        state["rows"] = rows
        for row in rows:
            table.insert("", "end", iid=row["control_key"], values=(
                row["source_key"] or row["name"][:30],
                f"{row['confidence']:.2f}" if row["source_key"] else "",
                source_of(row), status_of(row)))
        ready = sum(1 for r in rows if status_of(r) == "ready")
        if rows:
            say(f"{len(rows)} field(s) found, {ready} ready to fill. "
                "Nothing is typed until you confirm.")

    def choose_person(*_):
        if not people.curselection():
            return
        profile = found[people.curselection()[0]]
        detail = workflow.select_person(profile)
        instances.clear()
        labels = []
        for item in detail.get("document_instances", []):
            instances.append(item)
            state_word = item.get("state") or (
                "current" if item.get("is_current") else "not current")
            labels.append(f"{item.get('document_title', '')} "
                          f"({item.get('document_type', '')}) — {state_word}")
        instance.configure(values=labels)
        if labels:
            instance_note.configure(
                text="A document-scoped value comes from one instance. "
                     "Choose which.")
            if workflow.link_id:
                for index, item in enumerate(instances):
                    if item.get("link_id") == workflow.link_id:
                        instance.current(index)
        else:
            instance_note.configure(
                text="No documents are linked to this person. Person-level "
                     "fields can still be filled.")
        say(f"{profile.get('display_name', '')}: "
            f"{len(detail.get('fields', []))} verified field(s), "
            f"{len(instances)} document instance(s).")
        # The whole window, not only the control the operator was in. This
        # box is labelled "Fields in this window" and the panel offers "Fill
        # selected fields", so listing one row made both of them false: there
        # was nothing to select. REC-06's harness papered over it by calling
        # detect_form() itself and handing the rows back to render(), which
        # is why the panel looked right in that evidence and was wrong in an
        # operator's hands. (F-QI-002)
        render(workflow.detect_form())

    people.bind("<<ListboxSelect>>", choose_person)

    def choose_instance(*_):
        if instance.current() >= 0:
            workflow.select_document_instance(
                instances[instance.current()].get("link_id", ""))
            render(workflow.rows_for([r["control"] for r in state["rows"]]))

    instance.bind("<<ComboboxSelected>>", choose_instance)

    # --------------------------------------------------------------- actions
    def show_proposal(result, rows):
        proposal.delete(*proposal.get_children())
        if result is None:
            return
        by_target = {r.get("target") or r["control_key"]: r for r in rows}
        for target_key, value in result["proposed"].items():
            row = by_target.get(target_key, {})
            note = "replaces nothing"
            if row.get("existing_value_present"):
                note = "would replace a value"
            proposal.insert("", "end", values=(
                row.get("source_key") or target_key, value,
                source_of(row) if row else "", note))
        for blocked in result.get("blocked", []):
            proposal.insert("", "end", values=(
                blocked.get("target", ""), "—",
                "", f"blocked: {blocked.get('reason', '')}"))

    def previewed(rows):
        proposal.delete(*proposal.get_children())
        if not rows:
            say("Nothing is selected to fill.", "bad")
            return None
        result = workflow.preview(rows)
        if not result.get("ok"):
            say(f"Preview refused: {result['reason']}. "
                f"{result.get('explanation', '')}", "bad")
            return None
        state["preview"] = result
        show_proposal(result, rows)
        say(f"{len(result['proposed'])} value(s) proposed. Read them, then "
            "Confirm and insert. Nothing has been typed.")
        return result

    def do_fill(selector):
        rows = selector()
        if previewed(rows) is None:
            confirm.state(["disabled"])
            return
        confirm.state(["!disabled"])
        confirm.focus_set()

    def return_focus_to_destination():
        """Hand the foreground back to the window the operator came from.

        The engine refuses to insert when the foreground window is not the
        one the preview was bound to, which is right: a preview approved
        against one window must never be typed into another. But the panel
        *is* a window, and showing it makes it the foreground one -- so every
        Confirm pressed in the panel came back "focus_changed" and nothing
        was ever inserted. The engine was correct and the panel was unusable.
        (F-QI-001)

        Section 15 says not to steal or lose the captured destination focus
        silently. So the panel gives it back, at the one moment the operator
        has asked for something to be typed, and says on screen that it is
        doing so. Nothing here weakens the check: the binding is unchanged,
        the window compared against is still the one captured before the
        panel opened, and if the foreground does not come back the engine
        still refuses.
        """
        import ctypes

        handle = int((workflow.target_binding or {}).get(
            "foreground_window", 0) or 0)
        if not handle:
            return False
        user32 = ctypes.windll.user32
        say("Returning to the destination window to insert\u2026")
        status.update_idletasks()
        for _ in range(20):
            user32.SetForegroundWindow(handle)
            if int(user32.GetForegroundWindow()) == handle:
                return True
            root.update()
            root.after(50)
        return False

    def do_confirm():
        return_focus_to_destination()
        outcome = workflow.confirm_and_insert()
        # Raised, not re-focused: the operator gets the panel back in view to
        # read the result, and the destination window keeps the keyboard.
        root.lift()
        confirm.state(["disabled"])
        if not outcome.get("ok"):
            say(f"Nothing inserted: {outcome['reason']}. "
                f"{outcome.get('explanation', '')}", "bad")
            return
        proposal.delete(*proposal.get_children())
        for group in ("inserted", "skipped", "blocked", "failed"):
            for entry in outcome[group]:
                proposal.insert("", "end", values=(
                    entry.get("name") or entry.get("target") or "",
                    "", "", f"{group}: {entry.get('reason', '')}".strip(": ")))
        # Re-read the window first, then report: render() writes the status
        # line too, so reporting before it left the operator reading "0 ready
        # to fill" where the result of their insertion should have been.
        render(workflow.detect_form())
        say(f"Inserted {len(outcome['inserted'])}, "
            f"skipped {len(outcome['skipped'])}, "
            f"blocked {len(outcome['blocked'])}, "
            f"failed {len(outcome['failed'])}. "
            "The fields above have been read back from the window.",
            "ok" if outcome["inserted"] else "muted")

    actions = ttk.Frame(outer)
    actions.grid(row=5, column=0, sticky="ew", pady=(8, 0))

    one = ttk.Button(
        actions, text="Fill this field",
        command=lambda: do_fill(
            lambda: [r for r in state["rows"]
                     if r["control_key"] in state["selected"]
                     or len(state["rows"]) == 1]))
    one.pack(side="left")
    selected = ttk.Button(
        actions, text="Fill selected fields",
        command=lambda: do_fill(
            lambda: workflow.fillable([r for r in state["rows"]
                                       if r["control_key"]
                                       in state["selected"]])))
    selected.pack(side="left", padx=6)
    everything = ttk.Button(
        actions, text="Fill all matched in this window",
        command=lambda: (render(workflow.detect_form()),
                         do_fill(workflow.fillable)))
    everything.pack(side="left")
    confirm = ttk.Button(actions, text="Confirm and insert",
                         command=do_confirm)
    confirm.state(["disabled"])
    confirm.pack(side="right")

    def on_select(*_):
        state["selected"] = set(table.selection())

    table.bind("<<TreeviewSelect>>", on_select)

    def close():
        workflow.discard_preview("panel_closed")
        root.destroy()
        if on_close:
            on_close()

    # The widgets the verification harness needs to drive the panel the way
    # an operator drives it: the controls themselves, activated through Tk.
    # The previous version handed over the callbacks, so a run could report
    # that Quick Insert worked without a button ever having been pressed --
    # which is what section 15 asks not to happen.
    state["widgets"] = {
        "search": search, "search_button": search_button, "people": people,
        "instance": instance, "table": table, "proposal": proposal,
        "status": status, "log": log,
        "fill_this_field": one, "fill_selected": selected,
        "fill_all": everything, "confirm": confirm,
    }

    root.protocol("WM_DELETE_WINDOW", close)
    root.bind("<Escape>", lambda _e: close())
    search.focus_set()
    do_search()
    if on_ready is not None:
        root.after(200, lambda: on_ready(root, state, say))
    root.mainloop()
