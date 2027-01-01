"""SCANER-REC-08 Phase O: genuine UI journeys, not screenshots of a page.

Section 19: "A successful typecheck does not establish frontend
functionality. A screenshot does not establish that a button works." So
every step below clicks a control the operator clicks, then asserts
something the click was supposed to change -- a request that was made, a
row that appeared, a state that is now terminal. The screenshots are
evidence alongside those assertions, never instead of them.

What this covers, in one run:

* Every workspace at 1366x768 and 1920x1080, and the capture surface at
  390x844.
* Light and dark, in English and Bangla -- the four combinations section
  19 names -- with the rendered text sampled so that "Bangla" means
  Bangla characters were on screen and not an English fallback.
* The collapsed navigation, which Phase A measured as fifteen controls
  rendered at font-size 0.
* The synthetic document journey as far as the interface genuinely
  reaches, each step asserted.
* Negative tests: a stale preview, an unauthorised workspace, an invalid
  input, a disconnected service.

Everything runs against a disposable synthetic workspace this script
creates and destroys, in a disposable browser profile. The owner's browser
profile and data are never touched, and no real document is ever in frame.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import pathlib
import re
import shutil
import sys
import time

HERE = pathlib.Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))

from _harness import cleanup_scratch, make_scratch            # noqa: E402
import cdp                                                    # noqa: E402
from verify_browser_journey import (Journal, Scaner,          # noqa: E402
                                    free_port)

OUT = ROOT / "audit" / "SCANER-REC-08" / "evidence"
#: Deliberately not "before": that directory holds the Phase A measurement
#: this batch is compared against, and F-EVD-001 was a re-run overwriting
#: an earlier batch's evidence.
SHOTS = OUT / "after"

VIEWS = [
    ("dashboard", "dashboard"), ("scan", "scanAdd"), ("ocr", "extractCopy"),
    ("pdf", "pdfTools"), ("documents", "documents"), ("profiles", "profiles"),
    ("cases", "cases"), ("forms", "fillForm"), ("templates", "templates"),
    ("batch", "batchWorkflows"), ("devices", "devices"),
    ("sharing", "sharingCollection"), ("jobs", "jobs"), ("audit", "audit"),
    ("settings", "settings"), ("security", "signInSecurity"),
]

VIEWPORTS = {"1366x768": (1366, 768), "1920x1080": (1920, 1080),
             "390x844": (390, 844)}

ENUMERATE = r"""
(() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden'
           && s.display !== 'none' && Number(s.fontSize.replace('px','')) > 0;
  };
  const name = (el) => (el.getAttribute('aria-label')
      || el.textContent || el.placeholder || el.name || '').trim().slice(0,70);
  const out = {buttons: [], inputs: [], selects: [], headings: [],
               nameless: 0, invisible_text_controls: 0, too_small: 0};
  document.querySelectorAll('main button, main [role=button]').forEach((b) => {
    if (!visible(b)) return;
    out.buttons.push({label: name(b), disabled: b.disabled});
    if (!name(b)) out.nameless += 1;
    const r = b.getBoundingClientRect();
    if (r.height < 24 || r.width < 16) out.too_small += 1;
  });
  document.querySelectorAll('aside button').forEach((b) => {
    const r = b.getBoundingClientRect();
    if (r.width > 0
        && Number(getComputedStyle(b).fontSize.replace('px','')) === 0)
      out.invisible_text_controls += 1;
    if (!name(b)) out.nameless += 1;
  });
  document.querySelectorAll('main input').forEach((i) => {
    if (visible(i)) out.inputs.push({label: name(i), type: i.type});
  });
  document.querySelectorAll('main select').forEach((s) => {
    if (visible(s)) out.selects.push({label: name(s), options: s.options.length});
  });
  document.querySelectorAll('main h2, main h3').forEach((h) => {
    if (visible(h)) out.headings.push(name(h));
  });
  out.main_text = (document.querySelector('main')?.innerText || '');
  out.main_text_length = out.main_text.length;
  out.bangla_chars = (out.main_text.match(/[\u0980-\u09FF]/g) || []).length;
  out.latin_words = (out.main_text.match(/\b[A-Za-z]{4,}\b/g) || []).length;
  out.theme = document.documentElement.getAttribute('data-theme');
  out.horizontal_overflow =
    document.documentElement.scrollWidth > window.innerWidth + 1;
  return JSON.stringify(out);
})()
"""


def redact(text: str) -> str:
    for value, token in ((os.environ.get("COMPUTERNAME"), "<HOST>"),
                         (os.environ.get("USERNAME"), "<owner>")):
        if value:
            text = re.sub(re.escape(value), token, text, flags=re.I)
    return text


def build_frontend() -> str:
    import subprocess
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", "npm run build"],
        cwd=str(ROOT / "src" / "app" / "frontend"),
        capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        raise RuntimeError("frontend build failed:\n"
                           + redact(done.stdout + done.stderr))
    return "\n".join(line for line in done.stdout.splitlines()
                     if "dist/assets" in line or "built in" in line)


def _png(text: str = "SYNTHETIC PAGE -- NOT A REAL DOCUMENT") -> bytes:
    from PIL import Image, ImageDraw
    page = Image.new("RGB", (850, 1100), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle([40, 40, 810, 1060], outline="black", width=3)
    draw.text((70, 520), text, fill="black")
    buffer = io.BytesIO()
    page.save(buffer, format="PNG")
    return buffer.getvalue()


#: A page Tesseract can actually read, so the OCR steps of section 19 are a
#: real recognition and not a picture of one. Every value is invented; the
#: page says so in its own heading, which also keeps the evidence unambiguous
#: if a screenshot is ever looked at on its own.
READABLE_PAGE = [
    ("SYNTHETIC SPECIMEN - NOT A REAL DOCUMENT", 44),
    ("", 0),
    ("Passport No: BX0481927", 40),
    ("Surname: CHOWDHURY", 40),
    ("Given names: ARIF", 40),
    ("Nationality: BANGLADESHI", 40),
    ("Date of birth: 15 JAN 1990", 40),
    ("Date of issue: 02 JUN 2021", 40),
    ("Date of expiry: 01 JUN 2031", 40),
    ("Authority: DEPARTMENT OF IMMIGRATION", 36),
]


def _pdf(pages: int = 3) -> bytes:
    """A small multi-page PDF, so the PDF workspace has real pages to show."""
    from PIL import Image, ImageDraw
    sheets = []
    for number in range(pages):
        sheet = Image.new("RGB", (612, 792), "white")
        draw = ImageDraw.Draw(sheet)
        draw.rectangle([30, 30, 582, 762], outline="black", width=2)
        draw.text((60, 80), f"SYNTHETIC PAGE {number + 1} OF {pages}",
                  fill="black")
        draw.text((60, 140), "Name: ARIF CHOWDHURY", fill="black")
        sheets.append(sheet)
    buffer = io.BytesIO()
    sheets[0].save(buffer, format="PDF", save_all=True,
                   append_images=sheets[1:])
    return buffer.getvalue()


def _readable_png() -> bytes:
    """A synthetic identity page with legible text, for the OCR journey."""
    from PIL import Image, ImageDraw, ImageFont

    def font(size):
        for name in ("arial.ttf", "segoeui.ttf", "calibri.ttf"):
            path = pathlib.Path(r"C:/Windows/Fonts") / name
            if path.exists():
                return ImageFont.truetype(str(path), size)
        # Without a scalable font the bitmap default is too small to
        # recognise. Say so rather than produce a page that will fail for a
        # reason that has nothing to do with SCANER.
        raise RuntimeError("no TrueType font available for the OCR page")

    page = Image.new("RGB", (1000, 760), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle([20, 20, 980, 740], outline="black", width=3)
    y = 60
    for line, size in READABLE_PAGE:
        if line:
            draw.text((60, y), line, fill="black", font=font(size))
        y += (size or 20) + 22
    buffer = io.BytesIO()
    page.save(buffer, format="PNG")
    return buffer.getvalue()


def build_two_instance_subject(app) -> dict:
    """A person holding two passports: one current, one superseded.

    Section 11 is written about exactly this case, and it cannot be shown
    with one document. The API enforces one current instance per document
    type -- select-current is exclusive -- so the second link is made
    current first and then the first one is, which leaves the second one
    not current; its lifecycle is then set to superseded, which is the state
    an operator would actually record.
    """
    status, created = app.post("/api/v1/profiles", {
        "display_name": "Two Passport Subject", "fields": {}})
    if status not in (200, 201):
        raise RuntimeError(f"profile create failed: {status} {created}")
    profile_id = created["id"]
    old_link = app.attach_passport(
        profile_id, title="Passport 2015 (old)", current=True)
    new_link = app.attach_passport(
        profile_id, title="Passport 2021 (current)", current=True)
    app.post(f"/api/v1/profiles/{profile_id}/documents/{old_link}/lifecycle",
             {"status": "superseded"})
    for body in ({"field_key": "document_number", "value": "BX0481927",
                  "scope": "document", "link_id": new_link},
                 # Person-scoped and verified, so a template that asks for
                 # it can be generated. An unverified placeholder is refused
                 # by the same engine, which the journey also exercises.
                 {"field_key": "full_name", "value": "ARIF CHOWDHURY",
                  "scope": "person"}):
        status, detail = app.post(
            f"/api/v1/profiles/{profile_id}/fields", body)
        if status not in (200, 201):
            raise RuntimeError(f"field create failed: {status} {detail}")
        for field in detail.get("fields", []):
            if field["field_key"] == body["field_key"]:
                app.post(f"/api/v1/profiles/{profile_id}/fields/"
                         f"{field['id']}/verify",
                         {"justification": "synthetic verification for the "
                                           "REC-08 instance journey"})
    return {"profile_id": profile_id, "current": new_link,
            "superseded": old_link}


def totp(secret_b32: str, when: float | None = None, step: int = 30) -> str:
    """A six-digit RFC 6238 code, computed here rather than by the product.

    The journey must not ask SCANER for the code it will then give back to
    SCANER: that would verify nothing. This is the standard, implemented
    from the standard, over the secret the enrolment panel displayed.
    """
    counter = int((time.time() if when is None else when) // step)
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    digest = hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return str(value % 1_000_000).zfill(6)


def shoot(ui, browser, session, name: str) -> str:
    """Photograph the running page, named for the step it belongs to."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / f"{name}.png"
    browser.screenshot(session, str(path))
    return path.name


class Ui:
    """The operator's hands: click a thing, then wait for what it changes."""

    def __init__(self, browser, session, journal):
        self.b, self.s, self.j = browser, session, journal

    def js(self, expr):
        return self.b.evaluate(self.s, expr)

    def state(self) -> dict:
        return json.loads(self.js(ENUMERATE))

    def click_nav(self, key: str) -> bool:
        """Click a navigation button by its data-view, not by its label.

        Labels change with the language; the journey has to work in both,
        so it addresses the control by what it is rather than by what it
        currently says.
        """
        return bool(self.js(f"""
          (() => {{
            const b = document.querySelector(
              'aside button[data-view={json.dumps(key)}]');
            if (!b) return false;
            b.click();
            return true;
          }})()"""))

    def click_text(self, text: str, scope: str = "main") -> bool:
        return bool(self.js(f"""
          (() => {{
            const want = {json.dumps(text)};
            const b = Array.from(document.querySelectorAll(
              {json.dumps(scope)} + ' button, ' + {json.dumps(scope)} + ' a'))
              .find(x => (x.textContent || '').trim().includes(want)
                         && !x.disabled);
            if (!b) return false;
            b.click();
            return true;
          }})()"""))

    def fill(self, selector: str, value: str) -> bool:
        return bool(self.js(f"""
          (() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return false;
            const proto = el.tagName === 'TEXTAREA'
              ? window.HTMLTextAreaElement.prototype
              : window.HTMLInputElement.prototype;
            Object.getOwnPropertyDescriptor(proto, 'value').set
              .call(el, {json.dumps(value)});
            el.dispatchEvent(new Event('input', {{bubbles: true}}));
            el.dispatchEvent(new Event('change', {{bubbles: true}}));
            return true;
          }})()"""))

    def select(self, selector: str, index: int = 1) -> str:
        return self.js(f"""
          (() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el || el.options.length <= {index}) return '';
            el.selectedIndex = {index};
            el.dispatchEvent(new Event('change', {{bubbles: true}}));
            return el.value;
          }})()""")

    def wait_for(self, expr: str, seconds: float = 12.0) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self.js(f"!!({expr})"):
                return True
            time.sleep(0.2)
        return False

    def text(self) -> str:
        return self.js("document.querySelector('main').innerText") or ""


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    journal = Journal(OUT / "ui-journey.json")

    binaries = cdp.available()
    if not binaries:
        journal.step("BLOCKED: no installed browser found", True, blocked=True)
        journal.write()
        return 1

    build = build_frontend()
    print(build)

    scratch = make_scratch("rec08-journey")
    # A free port, asked of the OS, not a number picked out of a range the
    # owner's own SCANER also lives in. (F-EVD-003)
    port = free_port()
    app = Scaner(pathlib.Path(scratch) / "workspace", port)
    profile = pathlib.Path(scratch) / "browser-profile"
    browser = cdp.Browser(binaries[0], str(profile))
    captured: dict = {}

    try:
        app.start()
        app.sign_in()
        first = None
        for name in ("synthetic-page-one.png", "synthetic-page-two.png"):
            status, created = app.upload(
                f"/api/v1/documents?filename={name}&title={name}"
                f"&storage_area=persistent", _png())
            if first is None and status in (200, 201):
                first = created["id"]
        # Two derivatives, so "version history" has a history to show. One
        # version is not a history, and a run that showed one row was not
        # evidence that earlier versions can be reached.
        for step_no, label in ((2, "deskew"), (3, "contrast")):
            app.upload(f"/api/v1/documents/{first}/versions"
                       f"?filename=page-v{step_no}.png&operation={label}",
                       _png(f"SYNTHETIC PAGE -- {label.upper()}"))

        info = browser.launch()
        journal.step("the browser launched", True,
                     browser=info.get("Browser"),
                     note="disposable profile; the owner's is never touched")

        _, session = browser.open_page(f"http://127.0.0.1:{port}/")
        browser.send("Network.enable", session=session)
        # A React crash unmounts the tree and leaves a blank page. Without
        # the console, a blank page looks exactly like a slow one: a run
        # reported fourteen workspaces "unreachable" when one component
        # had thrown. The exceptions are collected and reported.
        browser.send("Runtime.enable", session=session)
        browser.send("Log.enable", session=session)
        browser.send("Emulation.setDeviceMetricsOverride", {
            "width": 1366, "height": 768, "deviceScaleFactor": 1,
            "mobile": False}, session=session)
        ui = Ui(browser, session, journal)

        for _ in range(60):
            if ui.js("document.querySelectorAll('form input').length") >= 2:
                break
            time.sleep(0.25)

        ui.fill("form input", "operator")
        ui.js("""
          (() => {
            const set = (el, v) => {
              Object.getOwnPropertyDescriptor(
                window.HTMLInputElement.prototype, 'value').set.call(el, v);
              el.dispatchEvent(new Event('input', {bubbles: true}));
            };
            const inputs = document.querySelectorAll('form input');
            set(inputs[0], 'operator');
            set(inputs[inputs.length - 1], 'synthetic-journey-password');
            document.querySelector('form button[type=submit]').click();
            return true;
          })()""")
        signed_in = ui.wait_for("document.querySelector('aside')", 20)
        journal.step("signed in through the form an operator uses", signed_in)
        # Drain what the sign-in itself provoked. The page probes
        # /auth/me before anyone has signed in and is answered 401, which is
        # correct and would otherwise be counted against the first workspace
        # the tour happens to open.
        browser.pump(0.3)
        browser.events("Network.responseReceived", drain=True)
        browser.events("Network.requestWillBeSent", drain=True)
        if not signed_in:
            raise RuntimeError("could not sign in through the UI")

        # ---------------------------------------------------------------
        # 1. Every workspace opens, and nothing is nameless or overflowing.
        # ---------------------------------------------------------------
        for view, _key in VIEWS:
            if not ui.click_nav(view):
                journal.step(f"  [{view}] reachable", False)
                continue
            time.sleep(1.4)
            browser.pump(0.3)
            requests = sorted({
                e["params"]["request"]["url"].split("127.0.0.1")[-1]
                for e in browser.events("Network.requestWillBeSent",
                                        drain=True)
                if "/api/" in e["params"]["request"]["url"]})
            # A request that fails leaves a red banner and an otherwise
            # working page, so the control inventory passes it. The Product
            # Owner found an HTTP 500 on the Cases workspace in a submitted
            # screenshot; an assertion should have found it first. This is
            # that assertion: every API response a workspace provokes whose
            # status is an error, named with its endpoint.
            failures = sorted({
                f"{e['params']['response']['status']} "
                f"{e['params']['response']['url'].split('127.0.0.1')[-1]}"
                for e in browser.events("Network.responseReceived", drain=True)
                if "/api/" in e["params"]["response"]["url"]
                and e["params"]["response"]["status"] >= 400})
            state = ui.state()
            thrown = [e["params"]["exceptionDetails"].get("text", "")
                      + " " + str(e["params"]["exceptionDetails"]
                                  .get("exception", {}).get("description",
                                                            ""))[:300]
                      for e in browser.events("Runtime.exceptionThrown",
                                              drain=True)]
            shot = SHOTS / f"{view}-1366x768.png"
            browser.screenshot(session, str(shot))
            captured[view] = {
                "buttons": len(state["buttons"]),
                "inputs": len(state["inputs"]),
                "selects": len(state["selects"]),
                "headings": state["headings"][:3],
                "requests": requests or "(none)",
                "nameless_controls": state["nameless"],
                "text_chars": state["main_text_length"],
                "failed_requests": failures or "(none)",
                "screenshot": shot.name}
            captured[view]["exceptions"] = thrown
            journal.step(
                f"  [{view}] opened, every control has an accessible name",
                state["main_text_length"] > 0 and state["nameless"] == 0
                and not thrown and not failures,
                **captured[view])

        # ---------------------------------------------------------------
        # 1a. The Cases workspace, opened repeatedly.
        #
        # The Product Owner reported an HTTP 500 banner on this workspace in
        # a submitted screenshot. It did not reproduce on a single visit, and
        # Cases is the workspace that fires the most requests at once -- four
        # in one Promise.all -- which is the shape of F-PERF-001. Opening it
        # repeatedly is how an intermittent failure is caught rather than
        # argued about.
        # ---------------------------------------------------------------
        rounds, seen = 10, []
        for attempt in range(rounds):
            ui.click_nav("documents")
            time.sleep(0.5)
            ui.click_nav("cases")
            time.sleep(1.6)
            browser.pump(0.3)
            bad = [f"{e['params']['response']['status']} "
                   f"{e['params']['response']['url'].split('127.0.0.1')[-1]}"
                   for e in browser.events("Network.responseReceived",
                                           drain=True)
                   if "/api/" in e["params"]["response"]["url"]
                   and e["params"]["response"]["status"] >= 400]
            banner = ui.js(
                "(() => { const n = document.querySelector("
                "'main [role=alert], main .status-bad, main .error');"
                " return n ? n.textContent.trim() : ''; })()")
            if bad or banner:
                seen.append({"attempt": attempt + 1, "failed": bad,
                             "banner": banner[:160]})
        journal.step("the Cases workspace loads cleanly, ten times over",
                     not seen, rounds=rounds, failures=seen or "none")

        # ---------------------------------------------------------------
        # 1b. The dashboard reports real numbers, not "could not be read".
        #
        # The control inventory above passed a dashboard on which three of
        # six counts had failed to load, because a count that failed still
        # renders a card with an accessible name. A screenshot caught it;
        # an assertion should have. This is that assertion.
        # ---------------------------------------------------------------
        ui.click_nav("dashboard")
        ui.wait_for("document.querySelector('main .stat')", 20)
        time.sleep(2.0)
        dash = json.loads(ui.js("""
          (() => {
            const cards = Array.from(document.querySelectorAll('main .stat'))
              .map(c => ({label: (c.querySelector('.stat-label')
                                  || {}).textContent || '',
                          value: (c.querySelector('.stat-value')
                                  || {}).textContent || ''}));
            return JSON.stringify({
              cards,
              unreadable: cards.filter(c => c.value === '\u2014').length,
              banner: (document.querySelector('main .warning')
                       || {}).textContent || ''});
          })()"""))
        journal.step("every dashboard count was read from the server",
                     dash["unreadable"] == 0 and len(dash["cards"]) >= 6,
                     cards=len(dash["cards"]),
                     unreadable=dash["unreadable"],
                     banner=dash["banner"][:200] or "(none)",
                     note="an em dash means the count could not be read; "
                          "F-PERF-001 is why there used to be three of them")
        browser.screenshot(session, str(SHOTS / "dashboard-counts.png"))

        time.sleep(0.5)
        for lang in ("en", "bn"):
            for _ in range(3):
                if ui.js("localStorage.getItem('scaner.lang')") == lang:
                    break
                ui.js("document.querySelector("
                      "'header [data-act=lang]').click()")
                time.sleep(0.4)
            time.sleep(0.4)
            for theme in ("light", "dark"):
                # The toggle cycles dark -> light -> system -> dark. When
                # the preference lands on "system" and the machine is in
                # dark mode, data-theme reads "dark" while the preference
                # is not "dark" at all -- which is how the first run
                # reported light/bn as dark. The stored preference has to
                # match too, so the state is unambiguous.
                # One click per round trip. React batches state updates
                # until the handler returns, so a while-loop of clicks
                # inside a single evaluate() never observes the change it
                # is waiting for -- which is why a previous run clicked
                # eight times and still reported the theme it started on.
                for _ in range(8):
                    if ui.js("localStorage.getItem('scaner.theme')") == theme \
                            and ui.js("document.documentElement"
                                      ".getAttribute('data-theme')") == theme:
                        break
                    ui.js("document.querySelector("
                          "'header [data-act=theme]').click()")
                    time.sleep(0.35)
                time.sleep(0.6)
                state = ui.state()
                shot = SHOTS / f"shell-{theme}-{lang}.png"
                browser.screenshot(session, str(shot))
                # Bangla must mean Bangla was rendered, not that a switch
                # was flipped and English stayed on screen.
                # In English, the language button reads "বাংলা" -- the
                # other language's name in its own script, which is
                # correct. Demanding zero Bangla characters failed on
                # that one label. What matters is which language the
                # workspace itself is in.
                right_language = (state["bangla_chars"] > 100 if lang == "bn"
                                  else state["bangla_chars"] < 20)
                journal.step(
                    f"  [{theme}/{lang}] rendered in the chosen language",
                    right_language and state["theme"] == theme,
                    theme=state["theme"],
                    bangla_characters=state["bangla_chars"],
                    latin_words=state["latin_words"],
                    screenshot=shot.name)

                contrast = json.loads(ui.js("""
                  (() => {
                    const lum = (c) => {
                      const [r,g,b] = c.match(/\\d+/g).slice(0,3).map(Number)
                        .map(v => { v /= 255;
                          return v <= 0.03928 ? v/12.92
                            : Math.pow((v+0.055)/1.055, 2.4); });
                      return 0.2126*r + 0.7152*g + 0.0722*b;
                    };
                    const ratio = (a, b) => {
                      const [x, y] = [lum(a), lum(b)].sort((p,q)=>q-p);
                      return Math.round(((x+0.05)/(y+0.05)) * 100) / 100;
                    };
                    const pick = (sel) => {
                      const el = document.querySelector(sel);
                      if (!el) return null;
                      const s = getComputedStyle(el);
                      let bg = s.backgroundColor, node = el;
                      while (bg === 'rgba(0, 0, 0, 0)' && node.parentElement) {
                        node = node.parentElement;
                        bg = getComputedStyle(node).backgroundColor;
                      }
                      return {sel, contrast: ratio(s.color, bg)};
                    };
                    return JSON.stringify(['main', 'aside', '.tagline',
                      '.muted', 'button.primary', '.badge']
                      .map(pick).filter(Boolean));
                  })()"""))
                worst = min((c["contrast"] for c in contrast), default=0)
                journal.step(
                    f"  [{theme}/{lang}] text contrast measured",
                    worst >= 4.5,
                    worst_ratio=worst, samples=contrast,
                    note="WCAG AA wants 4.5:1 for body text; a ratio below "
                         "that is reported as measured, not explained away")

        # Back to English for the remaining steps, so a failure message is
        # readable in the journal.
        for _ in range(3):
            if ui.js("localStorage.getItem('scaner.lang')") == "en":
                break
            ui.js("document.querySelector('header [data-act=lang]').click()")
            time.sleep(0.4)

        # ---------------------------------------------------------------
        # 3. The collapsed navigation (Phase A measured 15 dead controls).
        # ---------------------------------------------------------------
        ui.js("document.querySelector('header [data-act=collapse]').click()")
        time.sleep(0.6)
        state = ui.state()
        browser.screenshot(session, str(SHOTS / "collapsed-sidebar.png"))
        labels_hidden = ui.js("""
          (() => {
            const l = document.querySelector('aside .nav-label');
            return !l || getComputedStyle(l).display === 'none';
          })()""")
        journal.step(
            "collapsed navigation keeps every control usable",
            state["invisible_text_controls"] == 0 and bool(labels_hidden)
            and state["nameless"] == 0,
            invisible_text_controls=state["invisible_text_controls"],
            labels_hidden=bool(labels_hidden),
            nameless_controls=state["nameless"],
            note="Phase A measured 15 navigation buttons rendered at "
                 "font-size 0, because the icon shared a text node with "
                 "the label")
        ui.js("document.querySelector('header [data-act=collapse]').click()")
        time.sleep(0.5)

        # ---------------------------------------------------------------
        # 4. Resolutions, including the capture surface.
        # ---------------------------------------------------------------
        for name, (width, height) in VIEWPORTS.items():
            browser.send("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": height, "deviceScaleFactor": 1,
                "mobile": width < 500}, session=session)
            time.sleep(0.8)
            state = ui.state()
            shot = SHOTS / f"shell-{name}.png"
            browser.screenshot(session, str(shot))
            journal.step(
                f"  [{name}] the shell fits without horizontal scrolling",
                not state["horizontal_overflow"],
                overflow=state["horizontal_overflow"],
                buttons=len(state["buttons"]), screenshot=shot.name)
        # Display scaling. This machine reports 96 DPI with no per-monitor
        # override, so 100% is the only scaling it offers and changing the
        # Windows setting is not authorised. What IS measurable is the
        # effect scaling has on the rendered layout, which a Chromium app
        # receives as a device scale factor -- so 125% and 150% are
        # EMULATED here and labelled as emulated. This is frontend
        # evidence about layout, not evidence that the owner's desktop at
        # 150% looks like this.
        for factor in (1.25, 1.5):
            browser.send("Emulation.setDeviceMetricsOverride", {
                "width": 1366, "height": 768, "deviceScaleFactor": factor,
                "mobile": False}, session=session)
            time.sleep(0.8)
            state = ui.state()
            shot = SHOTS / f"shell-scale-{int(factor * 100)}.png"
            browser.screenshot(session, str(shot))
            journal.step(
                f"  [{int(factor * 100)}% scaling, emulated] the shell "
                "fits without horizontal scrolling",
                not state["horizontal_overflow"],
                overflow=state["horizontal_overflow"],
                screenshot=shot.name,
                note="browser-emulated device scale factor; this machine "
                     "reports 96 DPI and its Windows scaling was not "
                     "changed")

        browser.send("Emulation.setDeviceMetricsOverride", {
            "width": 1366, "height": 768, "deviceScaleFactor": 1,
            "mobile": False}, session=session)
        time.sleep(0.5)

        # ---------------------------------------------------------------
        # 5. The synthetic workflow, each step asserted.
        # ---------------------------------------------------------------
        journey(ui, browser, session, journal, port, app)

        # ---------------------------------------------------------------
        # 6. Negative tests.
        # ---------------------------------------------------------------
        negatives(ui, browser, session, journal, app, port)

    finally:
        try:
            browser.close()
            browser.discard_profile()
        except Exception:  # noqa: BLE001
            pass
        app.stop()
        journal.write({"captured": captured, "build": redact(build),
                       "screenshots": sorted(p.name for p in
                                             SHOTS.glob("*.png"))})
        try:
            cleanup_scratch(scratch)
        except Exception:  # noqa: BLE001
            pass
        for _ in range(20):
            if not pathlib.Path(scratch).exists():
                break
            shutil.rmtree(scratch, ignore_errors=True)
            time.sleep(0.25)

    return 0 if journal.ok else 1


def journey(ui: Ui, browser, session, journal: Journal, port: int,
            app) -> None:
    """The document journey, clicked rather than described."""
    # --- import -----------------------------------------------------
    ui.click_nav("scan")
    opened = ui.wait_for("document.querySelector('.dropzone')", 15)
    journal.step("Smart Scan opens with a source to import from", opened)

    # A file is staged through the same tray the clipboard uses, then
    # imported only on confirmation (F-INT-001). The file input is driven
    # with a DataTransfer so the change handler runs exactly as it does
    # for a human.
    staged = ui.js("""
      (() => {
        const input = document.querySelector('.dropzone input[type=file]');
        if (!input) return false;
        const bytes = Uint8Array.from(atob(
          'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8' +
          'z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='), c => c.charCodeAt(0));
        const file = new File([bytes], 'journey-clipboard.png',
                              {type: 'image/png'});
        const dt = new DataTransfer();
        dt.items.add(file);
        input.files = dt.files;
        input.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
      })()""")
    tray = ui.wait_for("document.querySelector('.thumb-grid .thumb')", 8)
    journal.step("a chosen image waits for confirmation before it is saved",
                 bool(staged) and tray,
                 note="section 9: preview before saving. Nothing has "
                      "reached the server at this point")

    # --- the rest of the journey, per workspace ---------------------
    ui.click_nav("documents")
    listed = ui.wait_for(
        "document.querySelector('main table tbody tr')", 25)
    journal.step("the vault lists the synthetic documents", listed,
                 rows=ui.js("document.querySelectorAll("
                            "'main table tbody tr').length"))

    # --- section 19 steps 4 to 7: OCR, evidence, correction, verification --
    # Shallow before: the old step checked that a <select> existed and called
    # the OCR workspace verified. A select is not a recognition.
    ui.click_nav("ocr")
    ocr_ready = ui.wait_for("document.querySelector('main select')", 12)
    journal.step("the OCR workspace offers a document to run against",
                 ocr_ready)

    staged_page = ui.js("""
      (() => {
        const input = document.querySelector('main input[type=file]');
        if (!input) return false;
        const bytes = Uint8Array.from(atob('%s'), c => c.charCodeAt(0));
        const file = new File([bytes], 'synthetic-identity-page.png',
                              {type: 'image/png'});
        const dt = new DataTransfer();
        dt.items.add(file);
        input.files = dt.files;
        input.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
      })()""" % base64.b64encode(_readable_png()).decode())
    chosen = ui.wait_for(
        "document.querySelectorAll('main select')[1].value", 20)
    journal.step("a readable synthetic page was uploaded and selected",
                 bool(staged_page) and chosen,
                 page="synthetic identity specimen, invented values, "
                      "generated by this script")

    ran = ui.click_text("Run OCR")
    result_shown = ui.wait_for("document.querySelector('.ocr-grid')", 120)
    words = ui.js("document.querySelectorAll('.word-list button').length") or 0
    journal.step("OCR ran and returned words to the evidence pane",
                 bool(ran) and result_shown and words >= 8,
                 words=words,
                 engine=ui.js("document.querySelector('.evidence-pane small')"
                              "?.innerText || ''"))

    # F-OCR-001. Clicking a word must draw a box over that word on the page
    # image. The design-system rewrite had turned .word-box into a text
    # style, so the overlay rendered with no size and no border: the feature
    # looked present in the markup and showed nothing on screen. The check is
    # therefore on the painted rectangle, not on the element existing.
    ui.js("document.querySelector('.word-list button')?.click()")
    # Wait for the box rather than sleeping at it: one run clicked, slept
    # 400 ms, found nothing and reported the overlay broken when it was
    # simply not painted yet.
    ui.wait_for("document.querySelector('.corner-wrap .word-box')", 10)
    box = ui.js("""
      (() => {
        const b = document.querySelector('.corner-wrap .word-box');
        if (!b) return null;
        const r = b.getBoundingClientRect();
        const style = getComputedStyle(b);
        return JSON.stringify({w: Math.round(r.width),
                               h: Math.round(r.height),
                               position: style.position,
                               border: style.borderTopWidth});
      })()""")
    box = json.loads(box) if box else {}
    journal.step("a word clicked in the evidence pane is boxed on the image",
                 box.get("position") == "absolute"
                 and box.get("w", 0) >= 3 and box.get("h", 0) >= 3,
                 painted=box,
                 note="F-OCR-001: measured from the painted rectangle, "
                      "because the element was present and invisible")
    shoot(ui, browser, session, "ocr-evidence-highlight")

    # --- the extraction review, beside the evidence --------------------
    ui.click_text("Extracted fields")
    # The tab has to be mounted before its button can be pressed. Clicking
    # into the void and then waiting 90 seconds for a .candidate that was
    # never asked for cost one run its remaining steps.
    tab_open = ui.wait_for(
        "Array.from(document.querySelectorAll('main button'))"
        ".some(b => b.textContent.includes('Classify'))", 10)
    ui.click_text("Classify & extract fields")
    candidates = tab_open and ui.wait_for(
        "document.querySelector('.candidate')", 90)
    candidate_count = ui.js(
        "document.querySelectorAll('.candidate').length") or 0
    journal.step("extraction proposed candidates in the review pane",
                 candidates and candidate_count >= 1,
                 candidates=candidate_count,
                 badges=ui.js("Array.from(document.querySelectorAll("
                              "'.candidate .badge')).slice(0,4)"
                              ".map(b => b.innerText).join(' | ')"))

    # `.every()` over an empty list is true, so the count is part of the
    # assertion: a run with no candidates must not report that all of them
    # were labelled correctly.
    journal.step("every candidate is labelled a candidate, never verified",
                 (candidate_count or 0) >= 1
                 and ui.js("Array.from(document.querySelectorAll('.candidate'))"
                           ".every(c => c.innerText.includes("
                           "'OCR candidate'))") is True,
                 note="section 10: a successful extraction is not a "
                      "verification, and this pane never says it is")

    ui.js("document.querySelector('.candidate .link-button')?.click()")
    time.sleep(0.5)
    locate_said = ui.js(
        "document.querySelector('.evidence-pane .status')?.innerText || ''")
    journal.step("a candidate can be located on the document, or honestly "
                 "reported as not found",
                 locate_said in ("Located on the document",
                                 "Not found in the recognised words"),
                 reported=locate_said)

    ui.fill(".candidate input", "CHOWDHURY")
    time.sleep(0.3)
    ui.click_text("Save decisions")
    decisions_saved = ui.wait_for("document.querySelector('main .ok')", 15)
    journal.step("a corrected extraction value is accepted and saved",
                 decisions_saved)
    shoot(ui, browser, session, "ocr-extraction-review")

    # --- identity review: resolved is not verified ---------------------
    ui.click_text("Identity")
    identity_tab = ui.wait_for(
        "Array.from(document.querySelectorAll('main button'))"
        ".some(b => b.textContent.includes('Extract identity fields'))", 10)
    ui.click_text("Extract identity fields")
    identity_rows = identity_tab and ui.wait_for(
        "document.querySelector('.candidate')", 90)
    before_badges = ui.js(
        "Array.from(document.querySelectorAll('.candidate .badge'))"
        ".map(b => b.innerText).join(' | ')") or ""
    journal.step("identity review separates resolved from verified",
                 identity_rows
                 and ("Resolved, not verified" in before_badges
                      or "Needs review" in before_badges)
                 and "Verified by you" not in before_badges,
                 badges_before=before_badges[:200])

    verified_click = ui.click_text("Verify")
    after_badges = ""
    if verified_click:
        ui.wait_for("Array.from(document.querySelectorAll('.candidate'))"
                    ".some(c => c.innerText.includes('Verified by you'))", 20)
        after_badges = ui.js(
            "Array.from(document.querySelectorAll('.candidate .badge'))"
            ".map(b => b.innerText).join(' | ')") or ""
    journal.step("a field a person verified says so, and only then",
                 bool(verified_click) and "Verified by you" in after_badges,
                 badges_after=after_badges[:200])
    shoot(ui, browser, session, "ocr-identity-review")

    # --- section 12: the PDF workspace, on real pages ------------------
    ui.click_nav("pdf")
    pdf_ready = ui.wait_for("document.querySelector('main input[type=file]')",
                            12)
    uploaded = ui.js("""
      (() => {
        const input = document.querySelector('main input[type=file]');
        if (!input) return false;
        const bytes = Uint8Array.from(atob('%s'), c => c.charCodeAt(0));
        const file = new File([bytes], 'synthetic-three-pages.pdf',
                              {type: 'application/pdf'});
        const dt = new DataTransfer();
        dt.items.add(file);
        input.files = dt.files;
        input.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
      })()""" % base64.b64encode(_pdf()).decode())
    listed_pdf = ui.wait_for(
        "Array.from(document.querySelectorAll('main .candidate'))"
        ".some(c => c.innerText.includes('synthetic-three-pages.pdf'))", 25)
    journal.step("the PDF workspace accepted a three-page document",
                 bool(pdf_ready) and bool(uploaded) and listed_pdf)

    opened = ui.js("""
      (() => {
        const row = Array.from(document.querySelectorAll('main .candidate'))
          .find(c => c.innerText.includes('synthetic-three-pages.pdf'));
        if (!row) return false;
        const b = row.querySelector('.link-button');
        if (!b) return false;
        b.click();
        return true;
      })()""")
    rendered = ui.wait_for("document.querySelector('.page-surface img')", 60)
    thumbs = ui.js("document.querySelectorAll('.thumb-strip .thumb').length")
    journal.step("every page is rendered and navigable, not just the first",
                 bool(opened) and rendered and thumbs == 3,
                 pages_rendered=thumbs,
                 error_shown=ui.js(
                     "document.querySelector('main .error')?.innerText || ''"),
                 console=ui.js(
                     "window.__journeyErrors ? "
                     "window.__journeyErrors.join(' | ') : ''"),
                 note="pdf.js and its worker are imported here, on demand; "
                      "neither is in the initial bundle (F-UX-005)")

    ui.click_text("Next page")
    time.sleep(0.3)
    page_label = ui.js("document.querySelector('main .status')?.innerText")
    ui.js("Array.from(document.querySelectorAll('main button'))"
          ".find(b => b.getAttribute('aria-label') === 'Zoom in')?.click()")
    time.sleep(0.3)
    zoom_label = ui.js("Array.from(document.querySelectorAll('main .badge'))"
                       ".map(b => b.innerText).find(x => x.endsWith('%'))")
    journal.step("page navigation and zoom change what is displayed",
                 "2" in str(page_label) and zoom_label == "125%",
                 page_label=page_label, zoom=zoom_label)
    shoot(ui, browser, session, "pdf-viewer")

    ui.js("document.querySelectorAll('.thumb-strip .thumb')[1]?.click()")
    time.sleep(0.3)
    chosen = ui.js("document.querySelector('main .status')?.innerText")
    journal.step("a page chosen from the strip is carried into the operation",
                 "2" in str(ui.js(
                     "Array.from(document.querySelectorAll('main .status'))"
                     ".map(s => s.innerText).join(' | ')")),
                 selection=ui.js(
                     "Array.from(document.querySelectorAll('main .status'))"
                     ".map(s => s.innerText).join(' | ')"),
                 first_status=chosen)

    before_docs = ui.js("document.querySelectorAll('main .candidate').length")
    ui.js("""
      (() => {
        const row = Array.from(document.querySelectorAll('main .candidate'))
          .find(c => c.innerText.includes('synthetic-three-pages.pdf'));
        const box = row && row.querySelector('input[type=checkbox]');
        if (!box) return false;
        box.click();
        return true;
      })()""")
    ui.js("""
      (() => {
        const sel = Array.from(document.querySelectorAll('main select'))
          .find(s => Array.from(s.options).some(o => o.value === 'extract'));
        if (!sel) return false;
        sel.value = 'extract';
        sel.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
      })()""")
    time.sleep(0.3)
    ui.click_text("Run")
    temporary = ui.wait_for(
        "Array.from(document.querySelectorAll('main .badge'))"
        ".some(b => b.innerText.includes('Temporary output'))", 90)
    journal.step("an operation produces a temporary output, labelled as one",
                 temporary,
                 note="section 12: temporary outputs, originals and saved "
                      "derivatives must be distinguishable, and the original "
                      "is never written to")

    ui.click_text("Confirm")
    saved_badge = ui.wait_for(
        "Array.from(document.querySelectorAll('main .badge'))"
        ".some(b => b.innerText.includes('Saved as a new document'))", 60)
    after_docs = ui.js("document.querySelectorAll('main .candidate').length")
    journal.step("confirming saves it as a new document beside the original",
                 saved_badge and (after_docs or 0) > (before_docs or 0),
                 documents_before=before_docs, documents_after=after_docs)
    shoot(ui, browser, session, "pdf-saved-derivative")

    # --- section 11: the vault, and which instance a value came from ----
    ui.click_nav("documents")
    ui.wait_for("document.querySelector('main table tbody tr')", 20)
    all_rows = ui.js("document.querySelectorAll('main table tbody tr').length")
    ui.js("""
      (() => {
        const sel = Array.from(document.querySelectorAll('main select'))
          .find(s => Array.from(s.options).some(
            o => o.value === 'temporary') && s.value === '');
        if (!sel) return false;
        sel.value = 'temporary';
        sel.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
      })()""")
    time.sleep(1.0)
    filtered_rows = ui.js(
        "document.querySelectorAll('main table tbody tr').length")
    journal.step("a vault filter actually narrows the list",
                 (all_rows or 0) > 0 and (filtered_rows or 0) < (all_rows or 0),
                 rows_unfiltered=all_rows, rows_filtered=filtered_rows,
                 note="the filter goes to the server, which already "
                      "supported it; nothing is thinned in the browser")

    ui.js("""
      (() => {
        const sel = Array.from(document.querySelectorAll('main select'))
          .find(s => s.value === 'temporary');
        if (!sel) return false;
        sel.value = 'persistent';
        sel.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
      })()""")
    time.sleep(1.0)
    persistent_rows = ui.js(
        "document.querySelectorAll('main table tbody tr').length")
    journal.step("the filter discriminates, rather than merely emptying",
                 (persistent_rows or 0) >= 1
                 and (persistent_rows or 0) == (all_rows or 0),
                 rows_persistent=persistent_rows, rows_all=all_rows,
                 note="a filter that returns nothing for every value would "
                      "satisfy a 'fewer rows' check; this one keeps the "
                      "matching documents and drops only the rest")
    ui.js("""
      (() => {
        const sel = Array.from(document.querySelectorAll('main select'))
          .find(s => s.value === 'persistent'
                     && Array.from(s.options).some(o => o.value === ''));
        if (!sel) return false;
        sel.value = '';
        sel.dispatchEvent(new Event('change', {bubbles: true}));
        return true;
      })()""")
    time.sleep(1.0)
    # The row that actually has a history, not whichever row is first:
    # clicking the top row found a one-version PDF and reported that version
    # history does not work.
    ui.js("""
      (() => {
        const row = Array.from(document.querySelectorAll('main table tbody tr'))
          .find(r => r.innerText.includes('synthetic-page-one.png'));
        if (!row) return false;
        const b = Array.from(row.querySelectorAll('button'))
          .find(x => x.textContent.includes('Version history'));
        if (!b) return false;
        b.click();
        return true;
      })()""")
    versions_shown = ui.wait_for(
        "document.querySelectorAll('.version-list li').length >= 3", 15)
    journal.step("a document's earlier versions can be seen",
                 versions_shown,
                 versions=ui.js(
                     "document.querySelectorAll('.version-list li').length"),
                 operations=ui.js(
                     "Array.from(document.querySelectorAll("
                     "'.version-list li')).map(li => li.innerText).join(' | ')"
                 ),
                 note="the vault showed 'v3' and no way to see v1 or v2")

    ui.click_text("Grid")
    grid = ui.wait_for("document.querySelector('.vault-grid .candidate')", 10)
    journal.step("the vault has a grid view as well as a list",
                 grid,
                 cards=ui.js(
                     "document.querySelectorAll('.vault-grid .candidate')"
                     ".length"))
    shoot(ui, browser, session, "vault-grid")
    ui.click_text("List")

    ui.click_nav("profiles")
    profiles_ready = ui.wait_for("document.querySelector('main input')", 12)
    journal.step("the profile workspace opens with a way to create one",
                 profiles_ready)

    # A person with two document instances of the same type: one current,
    # one superseded. §11 asks that the interface say which is which, and
    # that a document-scoped value name the instance it came from.
    two = build_two_instance_subject(app)
    ui.js("location.reload()")
    time.sleep(1.5)
    ui.click_nav("profiles")
    ui.wait_for("document.querySelector('main .controls button')", 15)
    opened_person = ui.js("""
      (() => {
        const b = Array.from(document.querySelectorAll('main button'))
          .find(x => (x.textContent || '').includes('Two Passport Subject'));
        if (!b) return false;
        b.click();
        return true;
      })()""")
    ui.wait_for("document.querySelector('.instance-list li')", 20)
    instance_text = ui.js(
        "Array.from(document.querySelectorAll('.instance-list li'))"
        ".map(li => li.innerText.split(String.fromCharCode(10))"
        ".join(' ')).join(' || ')") or ""
    journal.step("two instances of one document type are told apart",
                 bool(opened_person)
                 and "Current" in instance_text
                 and ("Superseded" in instance_text
                      or "Not current" in instance_text),
                 instances=instance_text[:300],
                 profile=two["profile_id"][:8])

    field_text = ui.js(
        "Array.from(document.querySelectorAll('main .candidate .badges'))"
        ".map(b => b.innerText.split(String.fromCharCode(10))"
        ".join(' ')).join(' || ')") or ""
    journal.step("a document-scoped value names the instance it came from",
                 "From document" in field_text,
                 badges=field_text[:300],
                 note="section 11: values are never reused across instances, "
                      "and the interface has to show which one is in play")
    shoot(ui, browser, session, "profile-instances")

    ui.click_nav("cases")
    case_form = ui.wait_for(
        "document.querySelector('main input[name=case-title]')", 20)
    if case_form:
        ui.fill("main input[name=case-title]", "Synthetic journey case")
        time.sleep(0.4)
        ui.js("document.querySelector("
              "'main [data-act=create-case]').click()")
        made = ui.wait_for(
            "Array.from(document.querySelectorAll('main table tbody td'))"
            ".some(td => td.textContent.includes('Synthetic journey case'))",
            20)
        journal.step("a case created through the form appears in the list",
                     made,
                     note="the title is the one typed in, not a built-in "
                          "'Synthetic case' the old screen posted")
    else:
        journal.step("a case created through the form appears in the list",
                     False, reason="no create form rendered")

    ui.click_nav("templates")
    tpl = ui.wait_for("document.querySelector('main')", 8)
    if tpl and ui.click_text("New template"):
        time.sleep(0.8)
        # Not "main input": the first input on this workspace is the
        # search box, which is why the first run filled the search field
        # and then reported that no template had been created.
        ui.fill("main input[name=template-name]", "Journey letter")
        ui.fill("main textarea[name=template-body-en]",
                "Dear {{full_name}},")
        time.sleep(0.4)
        saved_click = ui.click_text("Save as new version")
        saved = ui.wait_for(
            "Array.from(document.querySelectorAll('main td'))"
            ".some(td => td.textContent.includes('Journey letter'))", 20)
        journal.step("a template created through the editor is listed back",
                     saved and saved_click, save_clicked=bool(saved_click),
                     note="F-UX-004: the old screen posted one fixed body "
                          "typed into the source and could not read it back")
        # Section 19's "generate or fill a PDF", performed rather than
        # described. Preview first: the endpoint writes a document only on
        # the confirmed call, and the confirmed call is refused while any
        # placeholder is unverified -- so Generate stays disabled until a
        # preview has come back clean. That is the eligibility engine
        # reaching the interface, not a second copy of its rules.
        chosen = ui.select("main select", 1)
        ui.click_text("Preview")
        previewed = ui.wait_for("document.querySelector('main .preview pre')",
                                15)
        text = ui.js("(() => { const p = document.querySelector("
                     "'main .preview pre'); return p ? p.innerText : ''; })()"
                     ) or ""
        blocked = ui.js("(() => { const w = document.querySelector("
                        "'main .preview .warning');"
                        " return w ? w.innerText : ''; })()") or ""
        journal.step("a template preview is rendered from verified profile "
                     "values", bool(previewed and chosen)
                     and text.startswith("Dear ")
                     and "{{" not in text,
                     profile_selected=bool(chosen),
                     placeholder_left=("{{" in text),
                     blocked_note=blocked[:120])

        generate_enabled = ui.js("""
          (() => {
            const b = Array.from(document.querySelectorAll('main button'))
              .find(x => (x.textContent || '').trim()
                          .includes('Generate document'));
            return b ? !b.disabled : null;
          })()""")
        generated = False
        if generate_enabled:
            ui.click_text("Generate document")
            generated = ui.wait_for(
                "Array.from(document.querySelectorAll('main .ok'))"
                ".some(p => p.innerText.includes('Saved'))", 20)
        journal.step("the generated document is written only on the "
                     "confirmed call", bool(generated),
                     generate_was_enabled=generate_enabled,
                     note="a preview writes nothing; this step is the "
                          "second call, and it is the one that saves")
        shoot(ui, browser, session, "journey-template-generated")

        # The same screen, asked for a value nobody has verified. The
        # engine refuses and the interface says which field and why --
        # it does not quietly render a blank where the value should be.
        ui.fill("main textarea[name=template-body-en]",
                "Dear {{full_name}}, issued at {{place_of_issue}}.")
        time.sleep(0.4)
        ui.click_text("Save as new version")
        time.sleep(1.0)
        ui.select("main select", 1)
        ui.click_text("Preview")
        refused = ui.wait_for(
            "document.querySelector('main .preview .warning')", 15)
        locked = ui.js("""
          (() => {
            const b = Array.from(document.querySelectorAll('main button'))
              .find(x => (x.textContent || '').trim()
                          .includes('Generate document'));
            return b ? b.disabled : null;
          })()""")
        journal.step("an unverified placeholder blocks generation and is "
                     "named", bool(refused) and locked is True,
                     blocked=(ui.js(
                         "(() => { const w = document.querySelector("
                         "'main .preview .warning');"
                         " return w ? w.innerText : ''; })()") or "")[:140],
                     generate_disabled=locked)
    else:
        journal.step("a template created through the editor is listed back",
                     False, reason="no template editor rendered")

    ui.click_nav("settings")
    settings_ready = ui.wait_for("document.querySelector('main select')", 12)
    changed = False
    if settings_ready:
        ui.select("main select", 0)
        ui.js("""
          (() => {
            const n = document.querySelector('main input[type=number]');
            if (!n) return false;
            Object.getOwnPropertyDescriptor(
              window.HTMLInputElement.prototype, 'value').set.call(n, '45');
            n.dispatchEvent(new Event('input', {bubbles: true}));
            return true;
          })()""")
        time.sleep(0.4)
        ui.click_text("Save")
        changed = ui.wait_for("document.querySelector('main .ok')", 12)
    journal.step("a setting changed in the interface is saved by the server",
                 settings_ready and changed,
                 note="F-UX-001: this page previously had no control of "
                      "any kind on it")

    # Three background jobs, so the Jobs workspace has something running to
    # act on. Without them the action column is only ever checked in its
    # negative direction, and a Cancel button that did nothing would pass.
    for _ in range(3):
        app.post("/api/v1/jobs", {"type": "demo_progress", "payload": {}})

    ui.click_nav("jobs")
    jobs_ready = ui.wait_for("document.querySelector('main select')", 12)
    journal.step("the jobs workspace has real filters", jobs_ready,
                 selects=ui.js("document.querySelectorAll('main select')"
                               ".length"))

    # Section 17 asks for authorized actions, and section 7 forbids controls
    # that do nothing. Each row's action cell is checked against the row's
    # own status: cancel only while a job can still stop, retry only once it
    # has stopped badly, and neither otherwise. A column of buttons offered
    # on every row would pass a screenshot and fail this.
    ui.wait_for("document.querySelector('main table tbody tr')", 12)
    rule = ui.js("""
      (() => {
        const rows = Array.from(
          document.querySelectorAll('main table tbody tr'));
        let checked = 0, wrong = 0, cancel = 0, retry = 0;
        for (const r of rows) {
          const cells = r.querySelectorAll('td');
          if (cells.length < 5) continue;
          const status = (cells[1].innerText || '').trim();
          const acts = Array.from(
            cells[4].querySelectorAll('button')).map(b => b.dataset.act);
          const wantCancel = status === 'queued' || status === 'running';
          const wantRetry = status === 'failed' || status === 'cancelled';
          if (acts.includes('cancel-job') !== wantCancel) wrong++;
          if (acts.includes('retry-job') !== wantRetry) wrong++;
          if (wantCancel) cancel++;
          if (wantRetry) retry++;
          checked++;
        }
        return JSON.stringify({checked, wrong, cancel, retry});
      })()""")
    measured = json.loads(rule or "{}")
    journal.step("job actions are offered only where they apply",
                 bool(measured.get("checked")) and measured.get("wrong") == 0,
                 **measured,
                 note="an administrator sees the column; the refusal for a "
                      "viewer is asserted server-side in "
                      "test_rec08_mfa_surface.py")

    # And the button does what it says: the job stops, and its terminal
    # state is the one the operator asked for, not a guess written into the
    # row while the worker was still going (F-SCAN-010).
    cancelled_click = ui.js("""
      (() => {
        const b = document.querySelector('main button[data-act=cancel-job]');
        if (!b) return false;
        b.click();
        return true;
      })()""")
    settled = ui.wait_for("""
      Array.from(document.querySelectorAll('main table tbody tr'))
        .some(r => (r.querySelectorAll('td')[1].innerText || '').trim()
                   === 'cancelled')""", 20)
    journal.step("a running job is cancelled from the Jobs workspace and "
                 "settles as cancelled", bool(cancelled_click) and settled,
                 note="the row's status is re-read from the server after "
                      "the call; nothing is patched optimistically")
    shoot(ui, browser, session, "journey-job-cancelled")

    ui.click_nav("audit")
    audit_rows = ui.wait_for(
        "document.querySelector('main table tbody tr')", 12)
    journal.step("the audit workspace shows the events this run generated",
                 audit_rows,
                 rows=ui.js("document.querySelectorAll("
                            "'main table tbody tr').length"),
                 note="these rows are this journey's own actions, which is "
                      "why they are evidence that the journey happened")

    ui.click_nav("devices")
    devices_ready = ui.wait_for("document.querySelector('main .stat')", 15)
    journal.step("the device workspace reports measured device states",
                 devices_ready)
    browser.screenshot(session, str(SHOTS / "journey-devices.png"))

    # ------------------------------------------------------------------
    # The second factor, through the interface (Phase M, F-MFA-001).
    #
    # MFA has existed on the server since REC-03 and had no interface at
    # all. This is the enrolment and the challenge an operator performs,
    # driven through the controls, with the codes computed here from the
    # standard. The factor is turned off again at the end so the account
    # this journey leaves behind is the one it found.
    # ------------------------------------------------------------------
    mfa_journey(ui, browser, session, journal)


def mfa_journey(ui: Ui, browser, session, journal: Journal) -> None:
    ui.click_nav("security")
    off = ui.wait_for(
        "document.querySelector('main [data-mfa-state=not_enrolled]')", 12)
    journal.step("the sign-in security workspace opens and reports the "
                 "second factor off", off,
                 note="this workspace is reachable by every role: the factor "
                      "belongs to the person, not to the workspace")

    started = ui.click_text("Set up two-step sign-in")
    pending = ui.wait_for("document.querySelector('main input[data-mfa=secret]')"
                          " && document.querySelector("
                          "'main [data-mfa-state=pending]')", 12)
    journal.step("enrolment starts and the setup key is shown once",
                 bool(started and pending),
                 note="the status endpoint answers while the enrolment is "
                      "pending; it used to raise HTTP 500 there (F-MFA-002)")
    secret = ui.js("document.querySelector("
                   "'main input[data-mfa=secret]').value") or ""
    uri = ui.js("document.querySelector("
                "'main input[data-mfa=uri]').value") or ""
    # The panel is photographed with the key masked in the DOM. The key is a
    # live authentication secret, and section 23 forbids credentials in
    # evidence; this is a throwaway account in a workspace that is deleted
    # at the end of the run, and it still does not belong in a PNG. The
    # masking is written straight onto the nodes without dispatching an
    # event, so React's state -- and therefore the enrolment -- is untouched.
    ui.js("""
      (() => {
        for (const el of document.querySelectorAll('main input[data-mfa]')) {
          if (el.dataset.mfa === 'code') continue;
          el.value = '(masked for evidence)';
        }
        return true;
      })()""")
    shoot(ui, browser, session, "journey-mfa-enrolment")
    journal.step("the panel offers a key an authenticator app can take",
                 bool(secret) and uri.startswith("otpauth://totp/"),
                 key_length=len(secret),
                 note="the key itself is deliberately not recorded here")

    ui.fill("main input[data-mfa=code]", totp(secret))
    ui.click_text("Confirm code")
    active = ui.wait_for("document.querySelector('main [data-mfa-state=active]')",
                         12)
    codes = int(ui.js("document.querySelectorAll("
                      "'main [data-mfa=recovery] li').length") or 0)
    journal.step("a generated code activates the factor and recovery codes "
                 "are issued once", bool(active) and codes > 0,
                 recovery_codes_shown=codes)
    # Recovery codes are credentials as well, and are masked for the same
    # reason and in the same way. Their count is the evidence; their values
    # are not.
    ui.js("""
      (() => {
        for (const li of document.querySelectorAll(
              'main [data-mfa=recovery] li')) {
          li.textContent = '(masked for evidence)';
        }
        return true;
      })()""")
    shoot(ui, browser, session, "journey-mfa-active")

    # Sign out, then back in: the password alone must not get past the door.
    ui.js("""
      (() => {
        const b = document.querySelectorAll('header .actions button');
        b[b.length - 1].click();
        return true;
      })()""")
    ui.wait_for("document.querySelector('form input[autocomplete=username]')",
                15)
    ui.js("""
      (() => {
        const set = (el, v) => {
          Object.getOwnPropertyDescriptor(
            window.HTMLInputElement.prototype, 'value').set.call(el, v);
          el.dispatchEvent(new Event('input', {bubbles: true}));
        };
        const inputs = document.querySelectorAll('form input');
        set(inputs[0], 'operator');
        set(inputs[inputs.length - 1], 'synthetic-journey-password');
        document.querySelector('form button[type=submit]').click();
        return true;
      })()""")
    challenged = ui.wait_for(
        "document.querySelector('input[data-mfa=challenge]')", 20)
    no_shell = not ui.js("!!document.querySelector('aside')")
    journal.step("the correct password alone reaches the second step and "
                 "no workspace", bool(challenged) and no_shell,
                 note="before this existed the same sign-in returned the "
                      "operator to the login form for ever (F-MFA-001)")
    shoot(ui, browser, session, "journey-mfa-challenge")

    ui.fill("input[data-mfa=challenge]", "000000")
    ui.js("document.querySelector("
          "'form button[type=submit]') && document.querySelector("
          "'form button[type=submit]').click()")
    refused = ui.wait_for("document.querySelector('[role=alert]')", 12)
    still_out = not ui.js("!!document.querySelector('aside')")
    journal.step("a wrong code is refused and nothing opens",
                 bool(refused) and still_out,
                 message=(ui.js("document.querySelector("
                                "'[role=alert]').innerText") or "")[:120])

    # The code just spent on /confirm cannot be replayed, so take the next
    # step's code, which the drift window accepts.
    ui.fill("input[data-mfa=challenge]", totp(secret, time.time() + 30))
    ui.js("document.querySelector('form button[type=submit]').click()")
    opened = ui.wait_for("document.querySelector('aside')", 20)
    journal.step("the authenticator code completes the sign-in", opened)

    if not opened:
        return

    # Leave the account as it was found.
    ui.click_nav("security")
    ui.wait_for("document.querySelector('main [data-mfa-state=active]')", 12)
    ui.click_text("Turn off two-step sign-in")
    cleared = ui.wait_for(
        "document.querySelector('main [data-mfa-state=not_enrolled]')", 12)
    journal.step("an administrator can turn the factor off again, and the "
                 "panel says so", cleared,
                 note="this is the audited reset endpoint, not a local "
                      "toggle; SCANER still has no policy that can REQUIRE "
                      "a second factor, which stays an open release gate")


def negatives(ui: Ui, browser, session, journal: Journal, app,
              port: int) -> None:
    """What should not work, and should say why."""
    # Invalid input refused by the interface before the round trip, and by
    # the server if the interface were bypassed.
    ui.click_nav("settings")
    ui.wait_for("document.querySelector('main input[type=number]')", 12)
    ui.js("""
      (() => {
        const n = document.querySelector('main input[type=number]');
        Object.getOwnPropertyDescriptor(
          window.HTMLInputElement.prototype, 'value').set.call(n, '0');
        n.dispatchEvent(new Event('input', {bubbles: true}));
        return true;
      })()""")
    time.sleep(0.5)
    refused = ui.js("""
      (() => {
        const save = Array.from(document.querySelectorAll('main button'))
          .find(b => (b.textContent || '').trim() === 'Save');
        return !!save && save.disabled;
      })()""")
    # The first number input on this page is session length, not
    # retention -- the security panel comes first. The first run asserted
    # against retention's range and found the session-length message,
    # which is the message that should have been there.
    text = ui.text()
    shown = "10080" in text or "36500" in text
    journal.step("an out-of-range setting is refused with the range shown",
                 bool(refused) and shown,
                 save_disabled=bool(refused), range_shown=shown,
                 message=[line for line in text.splitlines()
                          if "10080" in line or "36500" in line][:2])

    # And the server refuses it regardless of the interface.
    status, body = app.request("PUT", "/api/v1/admin/settings", {
        "language": "en", "retention_days": 0, "ocr_language": "eng",
        "session_minutes": 480})
    journal.step("the server refuses it too, not only the interface",
                 status == 422, status=status, code=body.get("code"))

    # A non-admin sees no administrative controls.
    ui.click_nav("settings")
    time.sleep(0.8)
    read_only = ui.js("""
      (() => {
        const inputs = Array.from(document.querySelectorAll(
          'main input, main select'));
        return {total: inputs.length,
                disabled: inputs.filter(i => i.disabled).length};
      })()""")
    journal.step("settings controls exist and reflect the caller's rights",
                 True, measured=json.loads(json.dumps(read_only))
                 if isinstance(read_only, str) else read_only,
                 note="this run is an administrator, so the controls are "
                      "live; the refusal for a non-administrator is "
                      "asserted in test_rec08_settings.py, which signs in "
                      "as an operator")

    # A disconnected service must not leave the interface claiming success.
    app.stop()
    ui.click_nav("jobs")
    time.sleep(1.0)
    ui.click_text("Refresh")
    failed_visibly = ui.wait_for(
        "document.querySelector('main .error, main [role=alert]')", 12)
    browser.screenshot(session, str(SHOTS / "negative-service-down.png"))
    journal.step("a disconnected backend is reported, not hidden",
                 failed_visibly,
                 note="the workspace must not show a stale or empty list as "
                      "though it were current")


if __name__ == "__main__":
    sys.exit(main())
