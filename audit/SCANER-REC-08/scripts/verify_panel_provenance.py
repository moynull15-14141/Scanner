"""REC-08 Phase J runtime: the document-instance chooser, end to end.

F-BRW-019 is about what the operator is told before they approve a value. The
backend tests pin the service's half; this drives the other half in a real
browser, through the panel's own controls, against a person who holds two
live documents that each carry a document number -- the state the whole
provenance design exists for.

The strongest assertion here is not that a label appears. It is that choosing
the passport fills the passport's number and choosing the driving licence
fills the licence's number, with the panel naming which document each value
came from at the moment of approval. A panel that showed a plausible title while filling
from whichever instance the service happened to return first would pass a
screenshot review and fail this.

Registry: the native messaging host is registered for the run and removed in a
``finally``, and the whole of HKCU's NativeMessagingHosts is recorded before
and compared after, per the Phase J authorisation.

    python verify_panel_provenance.py [--browser edge|chrome] [--keep]
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REC05 = ROOT / "audit" / "SCANER-REC-05" / "scripts"
REC04 = ROOT / "audit" / "SCANER-REC-04"
for path in (str(REC05), str(REC04)):
    if path not in sys.path:
        sys.path.insert(0, path)

import cdp                                                     # noqa: E402
import verify_browser_journey as journey                        # noqa: E402
from _harness import make_scratch                               # noqa: E402
from package_extension import (build, build_verification,       # noqa: E402
                               extension_id, validate)
from run_browser_verification import (HOST_KEY, remove_registration,  # noqa: E402
                                      snapshot)
from verify_browser_journey import (Journal, Scaner, click,     # noqa: E402
                                    free_port, load_extension,
                                    panel_session, select_person,
                                    serve, settle)

SITE = ROOT / "src" / "app" / "extension" / "test-site"
EVIDENCE = ROOT / "audit" / "SCANER-REC-08" / "evidence" / "provenance"
VENV_PYTHON = ROOT / "src" / "app" / "backend" / ".venv" / "Scripts" / "python.exe"

PERSON = {"full_name": "ARIF CHOWDHURY", "given_names": "ARIF",
          "surname": "CHOWDHURY", "date_of_birth": "1990-01-15",
          "nationality": "Bangladeshi",
          "email": "arif.synthetic@example.invalid"}
#: Two live documents of different kinds, each carrying a document number.
#: The registry permits document_number from both a passport and a driving
#: licence, so both instances are eligible and neither is superseded -- the
#: real case a person is in, and the one the service refuses to resolve on
#: their behalf. (Two current passports cannot be produced through the API at
#: all: select-current is exclusive within a document type, which is itself
#: one of the protections under test.)
LICENCE = {"document_number": "DL4417892", "issue_date": "2022-04-11",
           "expiry_date": "2032-04-10"}
PASSPORT = {"document_number": "EP7720044", "issue_date": "2025-03-01",
            "expiry_date": "2035-02-28"}


def seed_two_documents(scaner):
    """A person holding a current passport and a current driving licence.

    Both carry a document number, both are current within their own type, and
    the registry permits the field from either -- so the field has two
    eligible sources and no rule can pick between them. That is the state the
    chooser exists for.
    """
    status, created = scaner.post("/api/v1/profiles", {
        "display_name": "Synthetic Two-Passport Subject", "fields": {}})
    if status not in (200, 201):
        raise RuntimeError(f"profile create failed: {status} {created}")
    pid = created["id"]
    for key, value in PERSON.items():
        code, detail = scaner.post(f"/api/v1/profiles/{pid}/fields", {
            "field_key": key, "value": value, "scope": "person"})
        if code not in (200, 201):
            raise RuntimeError(f"{key}: {code} {detail}")

    links = {}
    for title, values, kind in (
            ("Driving licence 2022", LICENCE, "driving_licence"),
            ("Passport 2025", PASSPORT, "passport_like")):
        link_id = scaner.attach_passport(pid, title=title, document_type=kind)
        links[title] = link_id
        for key, value in values.items():
            code, detail = scaner.post(f"/api/v1/profiles/{pid}/fields", {
                "field_key": key, "value": value, "scope": "document",
                "link_id": link_id,
                "justification": "synthetic passport reviewed against source"})
            if code not in (200, 201):
                raise RuntimeError(f"{title} {key}: {code} {detail}")


    status, detail = scaner.get(f"/api/v1/profiles/{pid}")
    verified = 0
    for field in detail["fields"]:
        code, _ = scaner.post(
            f"/api/v1/profiles/{pid}/fields/{field['id']}/verify",
            {"justification": "synthetic verification for the REC-08 "
                              "provenance journey"})
        verified += 1 if code == 200 else 0

    return pid, links, verified


def instance_rows(browser, panel):
    return json.loads(browser.evaluate(panel, """
      JSON.stringify(Array.from(
        document.querySelectorAll('#document-list button')).map((b) => ({
          text: b.textContent, disabled: b.disabled,
          chosen: b.getAttribute('aria-selected') === 'true' })))
    """))


def preview_rows(browser, panel):
    return json.loads(browser.evaluate(browser and panel, """
      (() => {
        const rows = Array.from(
          document.querySelectorAll('#preview-table tr'));
        const head = rows.length
          ? Array.from(rows[0].querySelectorAll('th')).map(t => t.textContent)
          : [];
        return JSON.stringify({
          columns: head,
          body: rows.slice(1).map((r) => Array.from(r.querySelectorAll('td'))
                 .map((c) => c.textContent)),
          blocked: Array.from(document.querySelectorAll('#preview-table li'))
                 .map((li) => li.textContent),
        });
      })()
    """))


def choose_instance(browser, panel, title):
    return browser.evaluate(browser and panel, f"""
      (() => {{
        const wanted = Array.from(
          document.querySelectorAll('#document-list button'))
          .find((b) => b.textContent.includes({json.dumps(title)}));
        if (!wanted) return 'not found';
        if (wanted.disabled) return 'disabled';
        wanted.click();
        return 'clicked';
      }})()
    """)


def page_values(browser, page):
    return json.loads(browser.evaluate(page, """
      JSON.stringify(Object.fromEntries(
        Array.from(document.querySelectorAll('input, select, textarea'))
          .filter((el) => el.name)
          .map((el) => [el.name, el.value])))
    """))


def fill_with(browser, page, panel, journal, title, expected, label):
    """Choose an instance, preview, confirm, and check what landed."""
    browser.evaluate(page, """
      document.querySelectorAll('input, select, textarea')
        .forEach((el) => { if (el.type !== 'hidden') el.value = ''; });
      'cleared'
    """)
    # The content script coalesces mutations and reports a material change
    # 400ms after the page settles. Previewing inside that window means the
    # change lands *after* the preview is created and retires it -- which is
    # correct behaviour, and it made the first run of this script report
    # "no_preview" at the confirm step. Let the page settle first.
    time.sleep(2.0)
    click(browser, panel, "#detect")
    settle(browser, panel,
           "document.querySelectorAll('#field-table tr').length",
           lambda n: isinstance(n, int) and n > 2, timeout=30)

    outcome = choose_instance(browser, panel, title)
    time.sleep(0.8)
    picked = click(browser, panel, "#select-matched")
    chosen_count = browser.evaluate(panel, "state.selected.size")
    instance_held = browser.evaluate(panel, "state.instanceChoice")
    # Discard whatever is on screen first and then wait for a *new* preview.
    # Settling on "the table has rows" is satisfied by the previous table, so
    # the first runs of this script read the unresolved preview and reported
    # the product had ignored the choice. The panel's own state object is the
    # authority on what the server answered.
    click(browser, panel, "#discard")
    time.sleep(0.5)
    plan_sent = browser.evaluate(panel, """
      JSON.stringify(planFor((state.detection.fields || [])
        .filter((f) => state.selected.has(f.key)))
        .map((p) => ({ t: p.target, s: p.source_key, l: p.link_id })))
    """)
    asked = click(browser, panel, "#preview-selected")
    arrived, _ = settle(browser, panel,
                        "Boolean(state.previewed && state.previewed.result)",
                        lambda v: v is True, timeout=30)
    shown = preview_rows(browser, panel)
    answer = json.loads(browser.evaluate(panel,
        "JSON.stringify(state.previewed ? state.previewed.result : null)")
        or "null") or {}

    journal.step(f"{label}: the panel previewed the fields it selected",
                 chosen_count > 0 and asked == "clicked"
                 and len(shown["body"]) > 0,
                 selected=chosen_count, select_matched=picked,
                 preview_clicked=asked, instance_choice=instance_held,
                 preview_rows=len(shown["body"]),
                 document_mappings=[m for m in json.loads(plan_sent)
                                    if m["s"] in ("document_number",
                                                  "issue_date",
                                                  "expiry_date")],
                 fields=[r[0] for r in shown["body"]],
                 blocked=shown["blocked"][:2],
                 preview_arrived=arrived,
                 server_blocked=[b.get("reason")
                                 for b in answer.get("blocked", [])],
                 panel_message=browser.evaluate(
                     panel, "ui('preview-table').textContent").strip()[:160])

    named = [row for row in shown["body"] if title in " ".join(row)]
    sources = {t: (w or {}).get("document_title", "")
               for t, w in (answer.get("provenance_detail") or {}).items()}
    journal.step(f"{label}: the preview names the chosen document",
                 outcome == "clicked" and bool(named)
                 and "From" in shown["columns"]
                 and sources.get("document_number") == title,
                 chooser=outcome, columns=shown["columns"],
                 rows_naming_it=len(named),
                 document_number_source=sources.get("document_number"),
                 person_level_sources=sorted(
                     {t for t, v in sources.items() if v == ""}),
                 sample=named[0] if named else shown["body"][:1])

    # Empty the previous round's result before confirming, for the same
    # reason the preview is discarded above: "the result table has items" is
    # satisfied by the last round's result, and reading it reports the
    # previous document's provenance against this round's choice.
    browser.evaluate(panel, "ui('result-table').textContent = ''; 'cleared'")
    click(browser, panel, "#confirm")
    settle(browser, panel,
           "document.querySelectorAll('#result-table li').length",
           lambda n: isinstance(n, int) and n > 0, timeout=30)
    time.sleep(1.0)
    landed = page_values(browser, page)
    result_text = browser.evaluate(panel, "ui('result-table').textContent")

    journal.step(f"{label}: the chosen passport's values are what was filled",
                 landed.get("document_number") == expected["document_number"]
                 and landed.get("issue_date") == expected["issue_date"],
                 document_number=landed.get("document_number"),
                 expected=expected["document_number"],
                 issue_date=landed.get("issue_date"))
    journal.step(f"{label}: the result says which document it filled from",
                 title in result_text,
                 result_mentions=title in result_text,
                 result=result_text[:200])
    return landed


def run(binary, keep=False):
    label = pathlib.Path(binary).stem
    evidence = EVIDENCE / label
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "panel-provenance.json")

    before = snapshot()
    existing = {v: s["hosts"][HOST_KEY] for v, s in before.items()
                if HOST_KEY in s.get("hosts", {})}
    if existing:
        raise SystemExit(f"a SCANER host is already registered: {existing}")

    scratch = make_scratch(f"rec08-provenance-{label}")
    data_dir = scratch / "workspace"
    data_dir.mkdir()
    os.environ["SCANER_HOST_LOG"] = str(data_dir / "native-host.log")
    scaner = Scaner(data_dir, free_port())
    server, site = serve(SITE)
    browser = None
    print(f"\n=== panel provenance: {binary}\n    pages {site}")

    try:
        shipped = scratch / "package-shipped"
        verify_dir = scratch / "package-verification"
        build(shipped)
        build_verification(verify_dir, site.rstrip("/") + "/*")
        manifest, problems = validate(shipped)
        journal.step("the shipped package validates", not problems,
                     problems=problems or "none",
                     version=manifest.get("version"))
        ext_id = extension_id(verify_dir)
        journey.EXTENSION_ID = ext_id

        scaner.start()
        scaner.sign_in()
        pid, links, verified = seed_two_documents(scaner)
        journal.step("a person with two current documents was created",
                     len(links) == 2 and verified >= 9,
                     profile=pid, verified_fields=verified,
                     instances=sorted(links))

        status, connection = scaner.post(
            "/api/v1/integration/session/browser", {"browser": label})
        journal.step("browser extension connected from SCANER",
                     status == 201 and connection.get("connected"))

        registration = subprocess.run(
            [str(VENV_PYTHON), str(ROOT / "src" / "app" / "packaging"
                                   / "launcher.py"),
             "register-native-host", "--extension-id", ext_id,
             "--browser", "Both", "--data-dir", str(data_dir)],
            capture_output=True, text=True, timeout=240,
            env={**os.environ, "SCANER_BASE_URL": scaner.base,
                 "SCANER_PORT": str(scaner.port)})
        report = {}
        try:
            report = json.loads(registration.stdout)
        except ValueError:
            pass
        journal.step("native host registered for this disposable workspace",
                     report.get("registered") is True,
                     verified=report.get("verified"),
                     exit_code=registration.returncode)

        on_command_line = "msedge" in label.lower()
        browser = cdp.Browser(
            binary, str(scratch / "browser-profile"),
            extension=str(verify_dir) if on_command_line else None,
            extra_args=[f"--allowlisted-extension-id={ext_id}"])
        browser.launch()
        if not load_extension(browser, verify_dir, journal):
            return journal
        time.sleep(2.0)

        _, page = browser.open_page(f"{site}/index.html")
        _, panel = panel_session(browser, journal)
        settle(browser, panel,
               "typeof state !== 'undefined' && state.connected",
               lambda v: v is True, timeout=30)
        if not select_person(browser, panel, journal,
                             "the two-passport person was selected"):
            return journal

        settle(browser, panel,
               "document.querySelectorAll('#document-list button').length",
               lambda n: isinstance(n, int) and n >= 3, timeout=20)
        rows = instance_rows(browser, panel)
        choosable = [r for r in rows if not r["disabled"]]
        journal.step("both passports are offered as a choice, described",
                     len(rows) == 3 and len(choosable) == 3
                     and any("Driving licence 2022" in r["text"]
                             for r in rows)
                     and any("Passport 2025" in r["text"] for r in rows)
                     and all("current" in r["text"] for r in rows[1:]),
                     rows=[r["text"][:90] for r in rows])
        browser.screenshot(panel, str(evidence / "instance-chooser.png"))

        # 1. Without a choice, the refusal must name the documents.
        click(browser, panel, "#detect")
        settle(browser, panel,
               "document.querySelectorAll('#field-table tr').length",
               lambda n: isinstance(n, int) and n > 2, timeout=30)
        click(browser, panel, "#select-matched")
        click(browser, panel, "#preview-selected")
        time.sleep(3.0)
        shown = preview_rows(browser, panel)
        blocked_text = " ".join(shown["blocked"])
        journal.step("an unresolved ambiguity names the documents, not ids",
                     "Driving licence 2022" in blocked_text
                     and "Passport 2025" in blocked_text
                     and "Document instance" in blocked_text,
                     blocked=shown["blocked"][:3])
        journal.step("no document value was proposed without a choice",
                     all("DL4417892" not in " ".join(r)
                         and "EP7720044" not in " ".join(r)
                         for r in shown["body"]),
                     proposed_rows=len(shown["body"]))
        browser.screenshot(panel, str(evidence / "ambiguity-named.png"))

        # 2. Each choice fills from the document it names.
        fill_with(browser, page, panel, journal, "Passport 2025", PASSPORT,
                  "passport")
        browser.screenshot(panel, str(evidence / "preview-from-passport.png"))
        fill_with(browser, page, panel, journal, "Driving licence 2022",
                  LICENCE, "licence")
        browser.screenshot(panel, str(evidence / "preview-from-licence.png"))

    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        try:
            scaner.stop()
        except Exception:
            pass
        server.shutdown()
        cleanup = remove_registration("Both")
        after = snapshot()
        restored = after == before
        journal.step("the registry was restored to its recorded state",
                     restored and all(HOST_KEY not in s.get("hosts", {})
                                      for s in after.values()),
                     cleanup=cleanup.strip().splitlines(),
                     identical_to_before=restored)
        journal.write({"browser": binary, "extension_id":
                       journey.EXTENSION_ID})
        (evidence / "registry-before.json").write_text(
            json.dumps(before, indent=2, sort_keys=True), encoding="utf-8")
        (evidence / "registry-after.json").write_text(
            json.dumps(after, indent=2, sort_keys=True), encoding="utf-8")
        print(f"\njournal {journal.path}")
        if not keep:
            import shutil
            for _ in range(3):
                try:
                    shutil.rmtree(scratch)
                    break
                except OSError:
                    time.sleep(1.5)
    return journal


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default="edge")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    binaries = {pathlib.Path(b).stem.lower(): b for b in cdp.available()}
    chosen = binaries.get(args.browser.lower())
    if not chosen:
        raise SystemExit(f"{args.browser} not found; have {list(binaries)}")
    run(chosen, keep=args.keep)
