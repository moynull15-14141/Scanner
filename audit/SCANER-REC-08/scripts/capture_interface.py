"""SCANER-REC-08 Phase A: the interface, as it actually is.

Starts the accepted application, drives an installed browser over the
DevTools protocol, visits every workspace, and records three things per
workspace: a genuine screenshot, every interactive control that is actually
on screen, and every backend request the workspace made while loading.

Why the requests are recorded as well as the controls: section 5 asks for
each visible action to be traced to the endpoint behind it, and a workspace
full of buttons that issues no requests is the shape of a demonstration
rather than a workspace. The two lists together are what make a dead control
visible.

Nothing here clicks a control. Some of them delete things, and an inventory
run is not the place to find out which. Controls are enumerated, not
exercised; Phase O is where journeys are driven.

Screenshots are of a disposable synthetic workspace created and destroyed by
this script. No real data is ever in frame.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import secrets
import shutil
import sys
import time

HERE = pathlib.Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))

from _harness import cleanup_scratch, make_scratch            # noqa: E402
import cdp                                                    # noqa: E402
from verify_browser_journey import Journal, Scaner             # noqa: E402

OUT = ROOT / "audit" / "SCANER-REC-08" / "evidence"
SHOTS = OUT / "before"

#: Every view App.tsx can show, with the nav label that reaches it. The
#: labels are read off the rendered buttons rather than guessed, so a view
#: with no way to reach it shows up as unreachable.
VIEWS = [
    ("dashboard", "Dashboard"),
    ("scan", "Scan / Add document"),
    ("ocr", "Extract / Copy text"),
    ("pdf", "PDF & Image tools"),
    ("documents", "Documents"),
    ("profiles", "Profiles"),
    ("cases", "Cases"),
    ("forms", "Fill form"),
    ("templates", "Templates"),
    ("batch", "Batch & Workflows"),
    ("devices", "Devices"),
    ("sharing", "Sharing & Collection"),
    ("jobs", "Jobs"),
    ("audit", "Audit"),
    ("settings", "Settings"),
]

#: Views App.tsx routes but no navigation button reaches.
ROUTED = {"dashboard", "documents", "scan", "ocr", "profiles", "pdf", "forms",
          "cases", "mobile", "jobs", "audit", "settings", "templates",
          "batch", "sharing", "devices"}

VIEWPORTS = {"1366x768": (1366, 768), "1920x1080": (1920, 1080)}

#: Reads the controls the operator can actually see and use.
ENUMERATE = r"""
(() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden'
           && s.display !== 'none' && Number(s.fontSize.replace('px','')) > 0;
  };
  const label = (el) => (el.getAttribute('aria-label')
      || el.textContent || el.placeholder || el.name || '').trim().slice(0, 70);
  const out = {buttons: [], inputs: [], selects: [], links: [],
               headings: [], invisible_text_controls: 0};
  document.querySelectorAll('main button, main [role=button]').forEach((b) => {
    if (visible(b)) out.buttons.push({label: label(b), disabled: b.disabled});
  });
  document.querySelectorAll('aside button').forEach((b) => {
    const r = b.getBoundingClientRect();
    if (r.width > 0 && Number(getComputedStyle(b).fontSize.replace('px','')) === 0)
      out.invisible_text_controls += 1;
  });
  document.querySelectorAll('main input').forEach((i) => {
    if (visible(i)) out.inputs.push({label: label(i), type: i.type});
  });
  document.querySelectorAll('main select').forEach((s) => {
    if (visible(s)) out.selects.push({
      label: label(s), options: s.options.length});
  });
  document.querySelectorAll('main a[href]').forEach((a) => {
    if (visible(a)) out.links.push(label(a));
  });
  document.querySelectorAll('main h1, main h2, main h3').forEach((h) => {
    if (visible(h)) out.headings.push(label(h));
  });
  out.main_text_length = (document.querySelector('main')?.innerText || '').length;
  return JSON.stringify(out);
})()
"""


def redact(text: str) -> str:
    for value, token in ((os.environ.get("COMPUTERNAME"), "<HOST>"),
                         (os.environ.get("USERNAME"), "<owner>")):
        if value:
            text = re.sub(re.escape(value), token, text, flags=re.I)
    return text


def static_endpoints() -> dict:
    """Which endpoints each component's source actually calls.

    Read from source rather than from behaviour, because a control whose
    handler is never triggered during an inventory run still has an endpoint
    or conspicuously does not.
    """
    src = ROOT / "src" / "app" / "frontend" / "src"
    found = {}
    for path in sorted(src.glob("*.tsx")):
        text = path.read_text(encoding="utf-8")
        calls = set(re.findall(r'(?:api|fetch)[<(]?[^("\n]*\(\s*[`"\']'
                               r'(/api/v1/[^`"\'?$]*)', text))
        calls |= set(re.findall(r'\$\{[^}]*\}|(/api/v1/[^`"\'?${\s]*)', text))
        found[path.name] = sorted(c for c in calls if c)
    return found


def build_frontend() -> str:
    """The app is served by the backend from dist/, so it must be built."""
    import subprocess
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         "npm run build"],
        cwd=str(ROOT / "src" / "app" / "frontend"),
        capture_output=True, text=True, timeout=600)
    if completed.returncode != 0:
        raise RuntimeError("frontend build failed:\n"
                           + redact(completed.stdout + completed.stderr))
    tail = [l for l in completed.stdout.splitlines() if "dist/assets" in l
            or "built in" in l]
    return "\n".join(tail)


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    journal = Journal(OUT / "interface-inventory.json")

    binaries = cdp.available()
    if not binaries:
        journal.step("BLOCKED: no installed browser found", True, blocked=True)
        journal.write()
        return 1

    print("building the frontend so the backend serves the real bundle")
    build = build_frontend()
    print(build)

    scratch = make_scratch("rec08-interface")
    port = 8000 + secrets.randbelow(900)
    app = Scaner(pathlib.Path(scratch) / "workspace", port)
    profile = pathlib.Path(scratch) / "browser-profile"
    browser = cdp.Browser(binaries[0], str(profile))
    inventory = {}

    try:
        app.start()
        app.sign_in()
        # A little synthetic content, so the inventory sees populated states
        # as well as empty ones. Two documents is enough to show a list.
        for name in ("synthetic-page-one.png", "synthetic-page-two.png"):
            app.upload(f"/api/v1/documents?filename={name}&title={name}"
                       f"&storage_area=persistent", _png())

        info = browser.launch()
        journal.step("the browser launched", True,
                     browser=info.get("Browser"),
                     note="disposable profile; the owner's profile is never "
                          "touched")

        _, session = browser.open_page(f"http://127.0.0.1:{port}/")
        browser.send("Network.enable", session=session)
        browser.send("Emulation.setDeviceMetricsOverride", {
            "width": 1366, "height": 768, "deviceScaleFactor": 1,
            "mobile": False}, session=session)

        # React renders after readyState complete, so the form is not there
        # the moment the document is. Waiting for the address alone put a
        # value setter on `undefined`, which throws "Illegal invocation" --
        # a confusing way for a page to say "not ready yet".
        for _ in range(60):
            if browser.evaluate(
                    session,
                    "document.querySelectorAll('form input').length") >= 2:
                break
            time.sleep(0.25)

        # Sign in through the interface, as an operator does.
        browser.evaluate(session, """
          (() => {
            const set = (el, v) => {
              const setter = Object.getOwnPropertyDescriptor(
                window.HTMLInputElement.prototype, 'value').set;
              setter.call(el, v);
              el.dispatchEvent(new Event('input', {bubbles: true}));
            };
            const inputs = document.querySelectorAll('form input');
            set(inputs[0], 'operator');
            set(inputs[inputs.length - 1], 'synthetic-journey-password');
            document.querySelector('form button[type=submit]').click();
            return true;
          })()""")
        time.sleep(2.5)
        signed_in = browser.evaluate(session, "!!document.querySelector('aside')")
        journal.step("signed in through the interface", bool(signed_in),
                     note="the same form an operator uses, not an API call")
        if not signed_in:
            raise RuntimeError("could not sign in through the UI")

        # What the navigation actually offers.
        nav = json.loads(browser.evaluate(session, """
          JSON.stringify(Array.from(document.querySelectorAll('aside button'))
            .map(b => b.textContent.trim()))"""))
        journal.step("the navigation was read off the rendered shell", True,
                     entries=len(nav), labels=nav)
        unreachable = sorted(ROUTED - {v for v, _ in VIEWS})
        journal.step("every routed view has a way to reach it",
                     not unreachable, unreachable=unreachable,
                     note="a view App.tsx renders but no button reaches is "
                          "dead weight in the shell")

        for view, label in VIEWS:
            clicked = browser.evaluate(session, f"""
              (() => {{
                const want = {json.dumps(label)};
                const b = Array.from(document.querySelectorAll('aside button'))
                  .find(x => x.textContent.trim().endsWith(want));
                if (!b) return false;
                b.click();
                return true;
              }})()""")
            if not clicked:
                journal.step(f"  [{view}] reachable from the navigation",
                             False, wanted_label=label)
                continue
            time.sleep(1.6)
            browser.pump(0.4)
            requests = sorted({
                e["params"]["request"]["url"].split("127.0.0.1")[-1]
                for e in browser.events("Network.requestWillBeSent",
                                        drain=True)
                if "/api/" in e["params"]["request"]["url"]})
            controls = json.loads(browser.evaluate(session, ENUMERATE))
            shot = SHOTS / f"{view}-1366x768.png"
            browser.screenshot(session, str(shot))
            inventory[view] = {"controls": controls, "requests": requests,
                               "screenshot": shot.name}
            journal.step(
                f"  [{view}] captured",
                controls["main_text_length"] > 0,
                buttons=len(controls["buttons"]),
                inputs=len(controls["inputs"]),
                selects=len(controls["selects"]),
                headings=controls["headings"][:3],
                api_requests=requests or "(none)",
                text_chars=controls["main_text_length"])

        # Themes and the collapsed shell, where real defects live.
        for theme in ("light", "dark"):
            browser.evaluate(session, f"""
              (() => {{
                let guard = 0;
                const btn = Array.from(document.querySelectorAll('header button'))
                  .find(b => b.getAttribute('aria-label') === 'Toggle theme');
                while (document.querySelector('.shell')
                       .getAttribute('data-theme') !== {json.dumps(theme)}
                       && guard < 4) {{ btn.click(); guard += 1; }}
                return document.querySelector('.shell').getAttribute('data-theme');
              }})()""")
            time.sleep(0.6)
            browser.screenshot(session, str(SHOTS / f"dashboard-{theme}.png"))
            # Contrast is the thing light mode gets wrong, so measure it.
            sampled = json.loads(browser.evaluate(session, """
              (() => {
                const pick = (sel) => {
                  const el = document.querySelector(sel);
                  if (!el) return null;
                  const s = getComputedStyle(el);
                  return {sel, color: s.color, background: s.backgroundColor,
                          border: s.borderColor};
                };
                return JSON.stringify(['table th', '.dropzone', '.stat',
                  'main', 'aside', '.preview'].map(pick).filter(Boolean));
              })()"""))
            journal.step(f"  theme '{theme}' sampled", True,
                         samples=sampled)

        browser.evaluate(session, """
          Array.from(document.querySelectorAll('header button'))
            .find(b => b.getAttribute('aria-label') === 'Toggle sidebar').click()""")
        time.sleep(0.6)
        collapsed = json.loads(browser.evaluate(session, ENUMERATE))
        browser.screenshot(session, str(SHOTS / "collapsed-sidebar.png"))
        journal.step("the collapsed sidebar keeps its controls legible",
                     collapsed["invisible_text_controls"] == 0,
                     controls_rendered_at_zero_font=collapsed[
                         "invisible_text_controls"],
                     note="the shell hides labels with font-size:0, and the "
                          "icons share the same text node, so collapsing "
                          "empties the buttons instead of reducing them")

        for name, (w, h) in VIEWPORTS.items():
            browser.send("Emulation.setDeviceMetricsOverride", {
                "width": w, "height": h, "deviceScaleFactor": 1,
                "mobile": False}, session=session)
            time.sleep(0.5)
            browser.screenshot(session, str(SHOTS / f"shell-{name}.png"))
        journal.step("captured at both required desktop resolutions", True,
                     resolutions=list(VIEWPORTS))

    finally:
        try:
            browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            app.stop()
        except Exception:  # noqa: BLE001
            pass
        detail = cleanup_scratch(scratch)
        for _ in range(20):
            if not pathlib.Path(scratch).exists():
                break
            time.sleep(0.5)
            shutil.rmtree(scratch, ignore_errors=True)
        journal.step("   workspace and browser profile removed",
                     not pathlib.Path(scratch).exists(),
                     detail=redact(detail))
        journal.write({"inventory": inventory,
                       "static_endpoints_by_component": static_endpoints(),
                       "build": build if "build" in dir() else ""})

    passed = sum(1 for s in journal.steps if s["passed"])
    print(f"\n{passed}/{len(journal.steps)} observations PASS")
    print(f"inventory: {journal.path}")
    print(f"screenshots: {SHOTS}")
    return 0 if journal.ok else 1


def _png() -> bytes:
    """A small synthetic page, drawn rather than fetched."""
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (850, 1100), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([40, 40, 810, 1060], outline="black", width=3)
    draw.text((80, 90), "SYNTHETIC PAGE -- NOT A REAL DOCUMENT", fill="black")
    import io as _io
    buffer = _io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


if __name__ == "__main__":
    raise SystemExit(main())
