"""REC-08 Phase J runtime: the inline Smart Autofill affordance, in a browser.

Section 14 asks for inline Smart Autofill that supports the individual and the
all-matched-field workflows and that avoids "duplicate panels, accumulated
confirm buttons and stale suggestions" -- F-BRW-008 in the register. REC-05
rebuilt the extension around the popup and removed the inline surface
altogether, so there was nothing left to accumulate and nothing left to offer
either: the operator had to leave the form, open the toolbar panel and find
the field again.

What this measures is the restored affordance, driven the way an operator
drives it: real clicks at real coordinates, dispatched through the browser's
input pipeline, not by calling the page's own functions. The assertions are
the ones the finding is about -- one node ever, no confirm button in the page,
nothing offered for a blocked control, and a suggestion that disappears the
moment the form underneath it changes.

It deliberately does **not** need the native messaging host, so it runs
without touching the registry. The connected half of the journey -- proposal,
provenance, confirmation -- is the REC-05 journey's job and needs the host
registered; this covers everything that lives in the page.

The field policy is the real one, fetched from a running SCANER over HTTP, so
the blocked-field assertions are made against the rule the server enforces
rather than a fixture written from memory.

    python verify_inline_autofill.py [--browser edge|chrome] [--keep]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REC05 = ROOT / "audit" / "SCANER-REC-05" / "scripts"
REC04 = ROOT / "audit" / "SCANER-REC-04"
for path in (str(REC05), str(REC04)):
    if path not in sys.path:
        sys.path.insert(0, path)

import cdp                                                    # noqa: E402
from _harness import make_scratch                             # noqa: E402
from package_extension import (build, build_verification,      # noqa: E402
                               extension_id, validate)
import verify_browser_journey as journey                       # noqa: E402
from verify_browser_journey import (Journal, Scaner,           # noqa: E402
                                    free_port, load_extension, serve)

SITE = ROOT / "src" / "app" / "extension" / "test-site"
EVIDENCE = ROOT / "audit" / "SCANER-REC-08" / "evidence"

#: Controls the shared policy must refuse outright. Naming them here is not a
#: second policy: the assertion is that the affordance does not appear, and
#: the reason it does not appear is the policy fetched from the server.
FORBIDDEN = ["pw", "otp", "captcha", "sig", "consent", "declaration"]


def settle(browser, session, expression, want, timeout=15.0, poll=0.3):
    deadline = time.time() + timeout
    value = None
    while time.time() < deadline:
        value = browser.evaluate(session, expression)
        if want(value):
            return True, value
        time.sleep(poll)
    return False, value


def click_at(browser, session, x, y):
    """A real click, through the browser's input pipeline."""
    for kind in ("mousePressed", "mouseReleased"):
        browser.send("Input.dispatchMouseEvent", {
            "type": kind, "x": x, "y": y, "button": "left",
            "clickCount": 1}, session)
    time.sleep(0.35)


def click_element(browser, session, selector):
    # Scroll it into view first. A click at the coordinates of a control that
    # is below the fold lands on whatever happens to be there, and the first
    # run of this script failed exactly that way: the affordance stayed
    # hidden, its buttons reported a zero-sized rectangle, and the click went
    # to the top-left corner of the page.
    box = browser.evaluate(session, f"""
      (() => {{
        const el = document.querySelector({json.dumps(selector)});
        if (!el) return null;
        el.scrollIntoView({{ block: "center" }});
        const r = el.getBoundingClientRect();
        return JSON.stringify({{ x: r.left + r.width / 2,
                                 y: r.top + r.height / 2 }});
      }})()
    """)
    if not box:
        return False
    point = json.loads(box)
    click_at(browser, session, point["x"], point["y"])
    return True


def click_inline_button(browser, session, which):
    """Click a button inside the affordance, at its own coordinates.

    Read from the shadow root and clicked as a mouse event, so the handler
    sees a trusted event exactly as it would from an operator.
    """
    box = browser.evaluate(session, f"""
      (() => {{
        const host = document.querySelector('[data-scaner-inline]');
        if (!host || !host.shadowRoot) return null;
        const buttons = host.shadowRoot.querySelectorAll('button');
        const el = buttons[{which}];
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return JSON.stringify({{ x: r.left + r.width / 2,
                                 y: r.top + r.height / 2,
                                 text: el.textContent,
                                 disabled: el.disabled }});
      }})()
    """)
    if not box:
        return None
    point = json.loads(box)
    # A hidden affordance has a zero rectangle, and clicking it would be a
    # click on the page behind it reported as a click on SCANER.
    if point["x"] <= 0 or point["y"] <= 0:
        return {**point, "refused": "affordance_not_on_screen"}
    click_at(browser, session, point["x"], point["y"])
    return point


INLINE_STATE = """
  (() => {
    const hosts = document.querySelectorAll('[data-scaner-inline]');
    const host = hosts[0];
    const root = host && host.shadowRoot;
    const buttons = root
      ? Array.from(root.querySelectorAll('button')).map((b) => ({
          text: b.textContent, disabled: b.disabled, title: b.title }))
      : [];
    return JSON.stringify({
      nodes: hosts.length,
      visible: Boolean(host) && host.style.display !== 'none',
      buttons,
      // The finding is about a confirm button in the page. There must not be
      // one: confirmation happens in the privileged panel.
      confirms: buttons.filter((b) => /confirm/i.test(b.text)).length,
      text: root ? root.textContent : '',
    });
  })()
"""


def inline(browser, session):
    return json.loads(browser.evaluate(session, INLINE_STATE))


def run(binary, keep=False):
    label = pathlib.Path(binary).stem
    evidence = EVIDENCE / "inline" / label
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "inline-autofill.json")

    scratch = make_scratch(f"rec08-inline-{label}")
    data_dir = scratch / "workspace"
    data_dir.mkdir()
    scaner = Scaner(data_dir, free_port())
    server, site = serve(SITE)
    browser = None
    print(f"\n=== inline affordance: {binary}\n    pages {site}")

    try:
        origin = site.rstrip("/") + "/*"
        # Two builds, as REC-05 established: the shipped package, which is
        # what is validated, and a verification build that differs only by
        # carrying the one synthetic origin as a granted host so the content
        # script can be injected without a permission dialogue no script can
        # answer.
        shipped = scratch / "package-shipped"
        package = scratch / "package-verification"
        build(shipped)
        build_verification(package, origin)
        manifest, problems = validate(shipped)
        journal.step("package validates with the side panel declared",
                     not problems and "sidePanel" in
                     manifest.get("permissions", []),
                     problems=problems or "none",
                     version=manifest.get("version"),
                     side_panel=manifest.get("side_panel"))

        scaner.start()
        scaner.sign_in()
        status, minted = scaner.post("/api/v1/integration/token", {
            "client": "browser_extension",
            "scopes": ["autofill:discover"], "label": "rec08 inline"})
        assert status == 201, minted
        # The integration contract is token-only and never cookie-borne, so
        # this one request is made directly rather than through the session
        # client the rest of the setup uses.
        import urllib.request
        ask = urllib.request.Request(
            scaner.base + "/api/v1/integration/policy",
            headers={"Authorization": f"Bearer {minted['token']}"})
        with urllib.request.urlopen(ask, timeout=30) as response:
            status, policy = response.status, json.loads(response.read())
        journal.step("the real field policy was fetched from SCANER",
                     status == 200 and bool(policy.get("blocked_patterns")),
                     patterns=len(policy.get("blocked_patterns") or []),
                     field_types=policy.get("blocked_field_types"))

        ext_id = extension_id(package)
        # Edge still honours --load-extension; Chrome removed it in M137, and
        # REC-05 records what happens if it is passed anyway: the extension
        # loads in a state whose pages do not render. This script did pass it,
        # and spent a Chrome run concluding that the browser "declined to
        # serve the package" -- a harness defect reported as an environment
        # limitation. Give each browser only the mechanism it supports.
        on_command_line = "msedge" in pathlib.Path(binary).stem.lower()
        browser = cdp.Browser(
            binary, scratch / "profile",
            extension=str(package) if on_command_line else None,
            extra_args=[f"--allowlisted-extension-id={ext_id}"])
        browser.launch()
        time.sleep(3)
        # Edge 159 still honours --load-extension; Chrome dropped it in M137
        # and wants the Extensions CDP domain. REC-05 already works out which
        # a build accepts, so that is reused rather than reimplemented.
        journey.EXTENSION_ID = ext_id
        mechanism = load_extension(browser, package, journal)
        if not mechanism:
            return
        _, page = browser.open_page(f"{site}/index.html")
        browser.wait_for_load(page)
        # The extension page is only an extension page once the browser has
        # registered the unpacked package. Opening it too early yields a page
        # that looks loaded and has no chrome.tabs at all -- which is how the
        # first Chrome run failed, three steps after the real cause.
        panel = None
        for attempt in range(6):
            _, panel = browser.open_page(
                f"chrome-extension://{ext_id}/popup.html", new_window=True)
            ok, _ = settle(browser, panel,
                           "Boolean(self.chrome && chrome.tabs "
                           "&& chrome.tabs.query)",
                           lambda v: v is True, timeout=6)
            if ok:
                break
            # Chrome hands an extension page opened through the debugging
            # protocol a document without the extension APIs until it is
            # navigated in its own right. Reloading is enough.
            try:
                browser.navigate(panel,
                                 f"chrome-extension://{ext_id}/popup.html")
                browser.wait_for_load(panel)
            except Exception:
                pass
            ok, _ = settle(browser, panel,
                           "Boolean(self.chrome && chrome.tabs "
                           "&& chrome.tabs.query)",
                           lambda v: v is True, timeout=6)
            if ok:
                break
            time.sleep(2)
        journal.step("the extension page has its privileged APIs",
                     bool(browser.evaluate(
                         panel, "Boolean(self.chrome && chrome.tabs)")),
                     extension_id=ext_id, attempts=attempt + 1,
                     mechanism=mechanism,
                     url=browser.evaluate(panel, "location.href"),
                     chrome_keys=browser.evaluate(
                         panel, "self.chrome ? Object.keys(chrome).join(',') "
                                ": 'no chrome object'"),
                     title=browser.evaluate(panel, "document.title"))
        if not browser.evaluate(panel,
                                "Boolean(self.chrome && chrome.tabs)"):
            # Measured, not assumed: Chrome accepts Extensions.loadUnpacked
            # and echoes the right id, and then serves chrome-error for the
            # package's own pages. Nothing here can enable an extension a
            # browser has declined to serve, so the run stops and says so
            # rather than reporting a product defect it has not observed.
            journal.step("inline affordance verified in this browser", False,
                         blocked="the browser did not serve the unpacked "
                                 "package's pages; an operator-witnessed "
                                 "journey is required for this browser",
                         extension_id=ext_id)
            return

        # The panel is the privileged context: it injects the content script
        # the same way pressing Detect does.
        tabs = json.loads(browser.evaluate(panel,
            "chrome.tabs.query({}).then(t => JSON.stringify("
            "t.map(x => ({ id: x.id, url: x.url }))))", await_promise=True))
        tab_id = next((t["id"] for t in tabs
                       if "index.html" in (t["url"] or "")), None)
        injected = browser.evaluate(panel, f"""
          chrome.scripting.executeScript({{
            target: {{ tabId: {tab_id} }},
            files: ["field-registry.generated.js", "fields.js", "content.js"]
          }}).then(() => 'OK').catch((e) => e.message)
        """, await_promise=True)
        detection = browser.evaluate(panel, f"""
          chrome.tabs.sendMessage({tab_id}, {{ type: "detect",
            policy: {json.dumps(policy)} }})
            .then((d) => JSON.stringify(d)).catch((e) => e.message)
        """, await_promise=True)
        detected = json.loads(detection) if detection.startswith("{") else {}
        journal.step("the content script detected the form",
                     injected == "OK" and bool(detected.get("fields")),
                     injection=injected,
                     controls=detected.get("controlCount"),
                     policy_loaded=detected.get("policyLoaded"))

        # ---- 1. it appears for a permitted control, with both workflows ----
        click_element(browser, page, "#full_name")
        appeared, _ = settle(browser, page,
                             "(()=>{const h=document.querySelector("
                             "'[data-scaner-inline]');return Boolean(h) && "
                             "h.style.display!=='none';})()",
                             lambda v: v is True)
        shown = inline(browser, page)
        labels = [b["text"] for b in shown["buttons"]]
        journal.step("the affordance offers this field and all matched fields",
                     appeared and len(labels) == 2
                     and labels[0] == "Fill this field"
                     and labels[1].startswith("Fill all matched"),
                     buttons=labels, node_count=shown["nodes"])
        journal.step("no confirm button is placed in the page (F-BRW-008)",
                     shown["confirms"] == 0 and
                     "confirm" not in shown["text"].lower(),
                     panel_text=shown["text"][:120])
        browser.screenshot(page, str(evidence / "inline-on-a-matched-field.png"))

        # ---- 2. never for a control the policy refuses --------------------
        offered = {}
        for field_id in FORBIDDEN:
            click_element(browser, page, f"#{field_id}")
            time.sleep(0.4)
            offered[field_id] = inline(browser, page)["visible"]
        journal.step("nothing is offered for a blocked control",
                     not any(offered.values()), offered_for=offered)
        browser.screenshot(page,
                           str(evidence / "inline-refuses-a-password.png"))

        # ---- 3. one node, however many times it is used -------------------
        for _ in range(10):
            click_element(browser, page, "#full_name")
            click_element(browser, page, "#passport")
        counts = inline(browser, page)
        journal.step("twenty appearances produced one node, not twenty",
                     counts["nodes"] == 1, nodes=counts["nodes"])

        # ---- 4. a real click hands over to the privileged panel ------------
        click_element(browser, page, "#full_name")
        ready, _ = settle(browser, page,
                          "(()=>{const h=document.querySelector("
                          "'[data-scaner-inline]');return Boolean(h) && "
                          "h.style.display!=='none';})()",
                          lambda v: v is True, timeout=8)
        clicked = click_inline_button(browser, page, 0)
        time.sleep(1.0)
        intent = browser.evaluate(panel,
            "chrome.storage.session.get('panelIntent')"
            ".then(s => JSON.stringify(s.panelIntent || null))",
            await_promise=True)
        recorded = json.loads(intent) if intent else None
        journal.step("clicking Fill this field hands the request to the panel",
                     bool(recorded) and recorded.get("mode") == "one",
                     affordance_visible=ready,
                     button=clicked and clicked["text"],
                     refused=(clicked or {}).get("refused", "no"),
                     affordance_says=inline(browser, page)["text"][:120],
                     intent_mode=recorded and recorded.get("mode"),
                     intent_has_no_value="value" not in (recorded or {}))
        journal.step("the handover carries a field and an origin, no value",
                     bool(recorded) and bool(recorded.get("key"))
                     and recorded.get("origin", "").startswith("http"),
                     keys=sorted((recorded or {}).keys()))

        # Whether the side panel actually opened is reported, not asserted.
        # chrome.sidePanel.open() requires a user gesture the browser
        # recognises, and a mouse event synthesised over the debugging
        # protocol is not one -- so a verification run exercises the fallback
        # path, and the panel opening for a real click is a thing only an
        # operator can witness. The affordance saying so in plain words,
        # rather than doing nothing, is what is checked here.
        said = inline(browser, page)["text"]
        journal.step("a refused panel-open is disclosed, not swallowed",
                     "toolbar" in said.lower() or "SCANER is not running"
                     in said,
                     affordance_says=said[:160],
                     note="synthesised clicks are not a user gesture; an "
                          "operator-witnessed open is an owner action")

        # ---- 5. a page-script click is not an operator ---------------------
        browser.evaluate(panel,
            "chrome.storage.session.remove('panelIntent').then(()=>'ok')",
            await_promise=True)
        click_element(browser, page, "#full_name")
        time.sleep(0.4)
        browser.evaluate(page, """
          (() => {
            const host = document.querySelector('[data-scaner-inline]');
            host.shadowRoot.querySelectorAll('button')[1].click();
            return 'clicked';
          })()
        """)
        time.sleep(1.0)
        after = browser.evaluate(panel,
            "chrome.storage.session.get('panelIntent')"
            ".then(s => JSON.stringify(s.panelIntent || null))",
            await_promise=True)
        journal.step("a click dispatched by page script is ignored",
                     json.loads(after) is None,
                     page_script_result=json.loads(after))

        # ---- 6. stale suggestions ------------------------------------------
        click_element(browser, page, "#full_name")
        time.sleep(0.4)
        before_change = inline(browser, page)["visible"]
        browser.evaluate(page, """
          (() => {
            const input = document.createElement('input');
            input.name = 'late_arrival';
            document.querySelector('form').appendChild(input);
            return 'added';
          })()
        """)
        gone, _ = settle(browser, page,
                         "(()=>{const h=document.querySelector("
                         "'[data-scaner-inline]');return !h || "
                         "h.style.display==='none';})()",
                         lambda v: v is True, timeout=8)
        journal.step("a material form change retires the suggestion",
                     before_change and gone,
                     visible_before=before_change, hidden_after=gone)

        click_element(browser, page, "#full_name")
        time.sleep(0.4)
        browser.evaluate(page, "history.pushState({}, '', '#step2')")
        gone_nav, _ = settle(browser, page,
                             "(()=>{const h=document.querySelector("
                             "'[data-scaner-inline]');return !h || "
                             "h.style.display==='none';})()",
                             lambda v: v is True, timeout=8)
        journal.step("single-page navigation retires the suggestion",
                     gone_nav, hidden_after=gone_nav)
        browser.screenshot(page, str(evidence / "inline-after-navigation.png"))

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
        journal.write({"browser": binary, "scratch": str(scratch),
                       "kept": bool(keep)})
        print(f"\njournal {journal.path}")
        if not keep:
            import shutil
            for _ in range(3):
                try:
                    shutil.rmtree(scratch, ignore_errors=False)
                    break
                except OSError:
                    time.sleep(1.5)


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
