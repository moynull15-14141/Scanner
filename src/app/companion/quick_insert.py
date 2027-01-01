"""The Quick Insert panel.

A thin view over :mod:`companion.workflow`. Every rule lives there or on the
server; this file arranges widgets and shows what it was told.

Two details that are not cosmetic:

* The panel is shown **after** the target control has been captured. It takes
  focus the instant it appears, so a panel that captured the target on open
  would always find its own search box.
* Nothing is written to the target until Confirm, and the panel has no path
  that skips Preview. The buttons differ only in how many rows they select.
"""
from __future__ import annotations

SHORTCUT = "ctrl+shift+space"


def show_panel(workflow, *, on_close=None,
               on_ready=None):                             # pragma: no cover
    """Open the panel for one activation of the shortcut.

    ``on_ready`` is called once with the window after it has been built and
    filled. The runtime verification harness uses it to photograph the real
    panel and close it again; nothing in the product passes it.
    """
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("SCANER Quick Insert")
    root.attributes("-topmost", True)
    root.geometry("820x620")

    state = {"rows": [], "selected": set(), "preview": None}

    def line(text, parent=None, **kw):
        label = ttk.Label(parent or root, text=text, **kw)
        label.pack(anchor="w", padx=10)
        return label

    # -- 1. connection ----------------------------------------------------
    ttk.Label(root, text="1. Connection",
              font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=(8, 0))
    connection = workflow.connect()
    if connection["connected"]:
        line(f"Connected. Field policy {connection['policy_version']}, "
             f"field registry {connection['registry_version']}.")
    else:
        line(f"Not connected: {connection['reason']}")
        line(connection.get("explanation", ""), wraplength=780)

    # -- 2. the target ----------------------------------------------------
    ttk.Label(root, text="2. Destination",
              font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=(8, 0))
    target = workflow.capture_target(workflow.target)
    line(f"{target['application']} — {target['identity']['control_type']} "
         f"“{target['identity']['name'][:60]}”")
    if not target["verdict"]["insertable"]:
        line(f"SCANER will not fill this: {target['verdict']['explanation']}",
             wraplength=780)

    # -- 3. the person ----------------------------------------------------
    ttk.Label(root, text="3. Person",
              font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=(8, 0))
    search_row = ttk.Frame(root)
    search_row.pack(fill="x", padx=10)
    search = ttk.Entry(search_row)
    search.pack(side="left", fill="x", expand=True)
    people = tk.Listbox(root, height=4)
    people.pack(fill="x", padx=10)
    found: list[dict] = []

    def do_search(*_):
        people.delete(0, "end")
        found.clear()
        if not connection["connected"]:
            return
        for profile in workflow.search_people(search.get().strip()):
            found.append(profile)
            people.insert("end", profile.get("display_name", profile["id"]))

    ttk.Button(search_row, text="Search", command=do_search).pack(side="left")
    search.bind("<Return>", do_search)

    instance = ttk.Combobox(root, state="readonly")
    instances: list[dict] = []

    # -- 4. fields --------------------------------------------------------
    fields_heading = ttk.Label(root, text="4. Fields",
                               font=("Segoe UI", 10, "bold"))
    fields_heading.pack(anchor="w", padx=10, pady=(8, 0))
    table = ttk.Treeview(root, columns=("field", "confidence", "source",
                                        "status"), show="headings", height=8)
    for column, heading, width in (("field", "SCANER field", 180),
                                   ("confidence", "Confidence", 90),
                                   ("source", "Comes from", 260),
                                   ("status", "Status", 220)):
        table.heading(column, text=heading)
        table.column(column, width=width)
    table.pack(fill="both", expand=True, padx=10)

    report = tk.Text(root, height=7, wrap="word")
    report.pack(fill="x", padx=10, pady=(6, 8))

    def say(text):
        report.insert("end", text + "\n")
        report.see("end")

    def render(rows):
        table.delete(*table.get_children())
        state["rows"] = rows
        for row in rows:
            if row["blocked_reason"]:
                status = f"blocked — {row['blocked_reason']}"
            elif row["ambiguous"]:
                status = "ambiguous — choose a field"
            elif not row["source_key"]:
                status = "no match"
            elif not row["eligible"]:
                status = "not eligible — " + ", ".join(
                    row["eligibility_reasons"]) if row["eligibility_reasons"] \
                    else "not held for this person"
            elif row["existing_value_present"]:
                status = "already has a value"
            else:
                status = "ready"
            where = ""
            if row["document_instance"]:
                doc = row["document_instance"]
                where = (f"{doc.get('document_title', '')} "
                         f"({doc.get('document_type', '')})")
            elif row["source_key"]:
                where = "person record"
            table.insert("", "end", iid=row["control_key"], values=(
                row["source_key"] or row["name"][:30],
                f"{row['confidence']:.2f}" if row["source_key"] else "",
                where, status))

    def choose_person(*_):
        if not people.curselection():
            return
        profile = found[people.curselection()[0]]
        detail = workflow.select_person(profile)
        instances.clear()
        labels = []
        for item in detail.get("document_instances", []):
            instances.append(item)
            labels.append(
                f"{item.get('document_title', '')} "
                f"({item.get('document_type', '')})"
                f"{' — current' if item.get('is_current') else ''}")
        if labels:
            instance.configure(values=labels)
            instance.pack(fill="x", padx=10, before=fields_heading)
            if workflow.link_id:
                for index, item in enumerate(instances):
                    if item.get("link_id") == workflow.link_id:
                        instance.current(index)
        say(f"Selected {profile.get('display_name', '')}: "
            f"{len(detail.get('fields', []))} verified fields, "
            f"{len(instances)} document instance(s).")
        render(workflow.detect_focused())

    people.bind("<<ListboxSelect>>", choose_person)

    def choose_instance(*_):
        if instance.current() >= 0:
            workflow.select_document_instance(
                instances[instance.current()].get("link_id", ""))
            render(workflow.rows_for([r["control"] for r in state["rows"]]))

    instance.bind("<<ComboboxSelected>>", choose_instance)

    # -- 5. actions -------------------------------------------------------
    actions = ttk.Frame(root)
    actions.pack(fill="x", padx=10, pady=(0, 8))

    def previewed(rows):
        if not rows:
            say("Nothing to preview.")
            return None
        result = workflow.preview(rows)
        if not result.get("ok"):
            say(f"Preview refused: {result['reason']}. "
                f"{result.get('explanation', '')}")
            return None
        say("Preview — nothing has been typed yet:")
        for target_key, value in result["proposed"].items():
            say(f"   {target_key}  ->  {value}")
        for blocked in result["blocked"]:
            say(f"   blocked: {blocked.get('target', '')} "
                f"({blocked.get('reason', '')})")
        state["preview"] = result
        return result

    def do_fill(selector):
        rows = selector()
        if previewed(rows) is None:
            return
        confirm.state(["!disabled"])

    def do_confirm():
        outcome = workflow.confirm_and_insert()
        confirm.state(["disabled"])
        if not outcome.get("ok"):
            say(f"Nothing inserted: {outcome['reason']}. "
                f"{outcome.get('explanation', '')}")
            return
        say(f"Inserted {len(outcome['inserted'])} | "
            f"Skipped {len(outcome['skipped'])} | "
            f"Blocked {len(outcome['blocked'])} | "
            f"Failed {len(outcome['failed'])}")
        for group in ("inserted", "skipped", "blocked", "failed"):
            for entry in outcome[group]:
                say(f"   {group}: {entry.get('name') or entry.get('target')} "
                    f"{entry.get('reason', '')}")
        render(workflow.detect_focused())

    ttk.Button(actions, text="Fill this field",
               command=lambda: do_fill(
                   lambda: [r for r in state["rows"]
                            if r["control_key"] in state["selected"]
                            or len(state["rows"]) == 1])).pack(side="left")
    ttk.Button(actions, text="Fill selected fields",
               command=lambda: do_fill(
                   lambda: workflow.fillable(
                       [r for r in state["rows"]
                        if r["control_key"] in state["selected"]]))
               ).pack(side="left", padx=4)
    ttk.Button(actions, text="Fill all matched in this window",
               command=lambda: (render(workflow.detect_form()),
                                do_fill(workflow.fillable))).pack(side="left")
    confirm = ttk.Button(actions, text="Confirm and insert", command=do_confirm)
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
    # an operator drives it. Nothing in the product reads this.
    state["widgets"] = {"search": search, "people": people,
                        "instance": instance, "table": table,
                        "report": report, "confirm": confirm,
                        "choose_person": choose_person, "render": render,
                        "preview": previewed, "fill": do_fill,
                        "confirm_and_insert": do_confirm}

    root.protocol("WM_DELETE_WINDOW", close)
    root.bind("<Escape>", lambda _e: close())
    do_search()
    if on_ready is not None:
        root.after(200, lambda: on_ready(root, state, say))
    root.mainloop()
