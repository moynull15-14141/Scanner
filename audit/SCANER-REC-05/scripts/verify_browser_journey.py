"""The REC-05 section 6 operator journey, in a real browser.

    Start SCANER -> open synthetic webpage -> open extension -> select
    verified profile -> detect fields -> inspect matches -> preview ->
    confirm -> verify actual populated controls.

Every step is performed against an installed browser through the DevTools
protocol, and the last one is the point: the run passes only if the values are
read back out of the live DOM afterwards. Asserting that confirm returned 200
would prove the backend works, which the pytest suite already proves. What was
missing from REC-04 was evidence that a person's click puts a value in a box.

What this run touches
---------------------
* A disposable browser profile, created and deleted per run. The owner's
  normal profile is never opened (REC-01 section 8).
* A disposable SCANER workspace under the scratch root, with a synthetic
  identity. No real document or record is used (standing constraint).
* The native messaging host registered under HKCU, which the owner authorised.
* Loopback only. Nothing leaves the machine.
"""
from __future__ import annotations

import argparse
import base64
import http.server
import json
import os
import pathlib
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))

from cdp import CHROME, EDGE, Browser, ProtocolError      # noqa: E402
from package_extension import (FILES as FILES_IN_PACKAGE,  # noqa: E402
                               build, build_verification, differences,
                               extension_id, validate)
from _harness import cleanup_scratch, make_scratch, require_loopback  # noqa: E402

#: Set per run from the package's path, because that is what the browser does.
EXTENSION_ID = ""

#: Overridden by --evidence-dir so a re-run cannot overwrite an accepted
#: batch's evidence.
EVIDENCE_ROOT = ""
TEST_SITE = ROOT / "src" / "app" / "extension" / "test-site"
PACKAGE = ROOT / "audit" / "SCANER-REC-05" / "package"
VENV_PYTHON = ROOT / "src" / "app" / "backend" / ".venv" / "Scripts" / "python.exe"

#: The synthetic person. Invented for this run; resembles no real record.
#:
#: The keys are SCANER's own extraction vocabulary -- document_number,
#: issue_date, expiry_date -- not a second set invented here. A first draft of
#: this file used passport_number and date_of_expiry, and the run reported them
#: as unmatched: the matcher was right and the fixture was wrong. Two
#: vocabularies for the same field is exactly how an autofill feature comes to
#: silently skip the fields that matter most.
SUBJECT = {
    "full_name": "ARIF CHOWDHURY",
    "given_names": "ARIF",
    "surname": "CHOWDHURY",
    "date_of_birth": "1990-01-15",
    "document_number": "BX0481927",
    "nationality": "Bangladeshi",
    "issue_date": "2021-06-02",
    "expiry_date": "2031-06-01",
    "email": "arif.synthetic@example.invalid",
    "phone": "+8801700000000",
    "address": "12 Synthetic Road, Dhaka",
}


class Journal:
    """Records what was observed, in order, with the evidence attached."""

    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.steps = []
        self.shots = []

    def step(self, name, passed, **detail):
        self.steps.append({"step": name, "passed": bool(passed), **detail})
        mark = "PASS" if passed else "FAIL"
        print(f"  [{mark}] {name}")
        for key, value in detail.items():
            text = json.dumps(value) if not isinstance(value, str) else value
            if len(text) > 300:
                text = text[:300] + "..."
            print(f"         {key}: {text}")
        return passed

    @property
    def ok(self):
        return all(s["passed"] for s in self.steps)

    def write(self, extra=None):
        payload = {"steps": self.steps, "screenshots": self.shots}
        if extra:
            payload.update(extra)
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# ------------------------------------------------------------------ server

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_one_request(self):
        # A browser closing a keep-alive connection raises here and the default
        # handler prints a traceback. Those tracebacks end up in the evidence
        # file beside real findings, where they read as failures; a dropped
        # connection from a browser that has finished with the page is not one.
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, TimeoutError):
            self.close_connection = True


def serve(directory):
    """Serve the synthetic pages on loopback.

    A file:// page would be simpler, but it has no origin, and origin is half
    of what the preview binding covers. Serving over http is what makes the
    cross-origin and navigation cases real rather than notional.
    """
    handler = type("Handler", (QuietHandler,),
                   {"directory": str(directory)})
    handler.directory = str(directory)

    def build(*args, **kwargs):
        return QuietHandler(*args, directory=str(directory), **kwargs)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), build)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ----------------------------------------------------------------- backend

class Scaner:
    """The local SCANER service, started the way an operator starts it."""

    def __init__(self, data_dir, port):
        self.data_dir = pathlib.Path(data_dir)
        self.port = port
        self.base = require_loopback(f"http://127.0.0.1:{port}")
        self.log = self.data_dir.parent / "scaner-server.log"
        self.proc = None
        self.csrf = None
        self.cookies = {}

    def env(self):
        env = dict(os.environ)
        env["SCANER_DATA_DIR"] = str(self.data_dir)
        env["SCANER_PORT"] = str(self.port)
        # A real key for each run, rather than the plaintext flag. The journey
        # then exercises the encrypted path the operator actually gets, and the
        # disposable workspace is unreadable once the run deletes the key with
        # it.
        env["SCANER_DB_KEY"] = base64.b64encode(secrets.token_bytes(32)).decode()
        env["SCANER_MASTER_KEY_B64"] = base64.b64encode(
            secrets.token_bytes(32)).decode()
        env.pop("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", None)
        env["PYTHONPATH"] = str(ROOT / "src" / "app" / "backend" / "src")
        return env

    def migrate(self):
        """Bring the workspace schema up to head.

        The launcher does not do this -- starting the service against an empty
        workspace yields a running server, HTTP 200 on /health, and HTTP 500
        on the first request that touches a table. Registered as a finding;
        here the documented operator step is performed explicitly so the
        journey measures autofill rather than that gap.
        """
        completed = subprocess.run(
            [str(VENV_PYTHON), "-m", "alembic", "upgrade", "head"],
            cwd=str(ROOT / "src" / "app" / "backend"), env=self._env,
            capture_output=True, text=True, timeout=300)
        if completed.returncode != 0:
            raise RuntimeError("alembic upgrade failed:\n"
                               + (completed.stdout or "")
                               + (completed.stderr or ""))
        return completed

    def start(self, timeout=90):
        self._env = self.env()
        # Refuse a port something is already listening on. Without this the
        # startup loop below raced: uvicorn failed to bind and was exiting,
        # the health check reached the *other* server first and returned
        # True, and the run then drove whatever was on that port -- which on
        # this machine once meant the owner's own running SCANER, with the
        # owner's own documents. A journey that silently adopts a foreign
        # workspace produces evidence about the wrong system and writes
        # synthetic data into a real one. (F-EVD-003)
        probe = socket.socket()
        probe.settimeout(0.5)
        try:
            if probe.connect_ex(("127.0.0.1", self.port)) == 0:
                raise RuntimeError(
                    f"port {self.port} is already in use; refusing to start. "
                    "Something else is listening there and this run would "
                    "have driven it instead of its own workspace.")
        finally:
            probe.close()
        self.migrate()
        self.proc = subprocess.Popen(
            [str(VENV_PYTHON), "-m", "uvicorn", "scaner.main:app",
             "--host", "127.0.0.1", "--port", str(self.port), "--log-level",
             "warning"],
            cwd=str(ROOT / "src" / "app" / "backend"),
            env=self._env, stdout=self.log.open("ab", buffering=0),
            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(
                    "SCANER exited during startup:\n"
                    + self.log.read_text(errors="replace")[-3000:])
            try:
                self.get("/api/v1/health")
                return True
            except OSError:
                time.sleep(0.4)
        raise RuntimeError(f"SCANER did not answer within {timeout}s")

    # -- minimal authenticated client ------------------------------------

    def request(self, method, path, body=None):
        url = self.base + path
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        if data:
            request.add_header("Content-Type", "application/json")
        if self.cookies:
            request.add_header("Cookie", "; ".join(
                f"{k}={v}" for k, v in self.cookies.items()))
        if self.csrf:
            request.add_header("x-csrf-token", self.csrf)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                for header in response.headers.get_all("Set-Cookie") or []:
                    name, _, rest = header.partition("=")
                    self.cookies[name] = rest.split(";")[0]
                text = response.read().decode()
                return response.status, (json.loads(text) if text else {})
        except urllib.error.HTTPError as exc:
            # A 500 from an unhandled exception can carry no body at all, and
            # reading one that is not coming blocks until the socket timeout --
            # which made a server-side error look like a hung verification run.
            try:
                text = exc.read().decode()
            except (OSError, TimeoutError):
                text = ""
            try:
                return exc.code, json.loads(text)
            except ValueError:
                return exc.code, {"raw": text[:400] or
                                  "(no response body; see the server log)"}

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, body=None):
        return self.request("POST", path, body or {})

    def sign_in(self, password="synthetic-journey-password"):
        status, setup = self.get("/api/v1/auth/setup-status")
        if setup.get("needs_setup"):
            self.post("/api/v1/auth/setup", {
                "username": "operator", "display_name": "Synthetic Operator",
                "password": password,
                "workspace_name": "Synthetic Verification Workspace"})
        status, login = self.post("/api/v1/auth/login",
                                  {"username": "operator",
                                   "password": password})
        if status != 200:
            raise RuntimeError(f"login failed: {status} {login}")
        self.csrf = login["csrf_token"]
        return login

    #: Keys that describe a document rather than a person. They are written
    #: against a linked document instance, never at person scope -- see
    #: build_subject.
    DOCUMENT_KEYS = ("document_number", "issue_date", "expiry_date",
                     "issuing_authority", "place_of_issue")

    def upload(self, path, payload: bytes):
        request = urllib.request.Request(self.base + path, data=payload,
                                         method="POST")
        request.add_header("Content-Type", "application/octet-stream")
        if self.cookies:
            request.add_header("Cookie", "; ".join(
                f"{k}={v}" for k, v in self.cookies.items()))
        if self.csrf:
            request.add_header("x-csrf-token", self.csrf)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                text = response.read().decode()
                return response.status, (json.loads(text) if text else {})
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode())
            except Exception:                              # noqa: BLE001
                return exc.code, {}

    def attach_passport(self, profile_id, *, title="Synthetic passport",
                        document_type="passport_like", current=True):
        """Upload a synthetic image and link it to the profile."""
        from PIL import Image
        import io as _io
        buffer = _io.BytesIO()
        Image.new("RGB", (64, 40), (235, 235, 235)).save(buffer, format="PNG")
        status, document = self.upload(
            "/api/v1/documents?filename=passport.png&title="
            + title.replace(" ", "%20"), buffer.getvalue())
        if status not in (200, 201):
            raise RuntimeError(f"document upload failed: {status} {document}")
        status, linked = self.post(
            f"/api/v1/profiles/{profile_id}/documents",
            {"document_id": document["id"], "document_type": document_type})
        if status != 201:
            raise RuntimeError(f"document link failed: {status} {linked}")
        link = [d for d in linked["documents"]
                if d["document_id"] == document["id"]][0]
        if current:
            self.post(f"/api/v1/profiles/{profile_id}/documents/"
                      f"{link['id']}/select-current")
        return link["id"]

    def build_subject(self):
        """A profile whose fields are human-verified, which is the only kind
        autofill will ever propose.

        Every field was originally written at person scope, passport number
        and its dates included. That produced exactly the state REC-06's
        addendum was asked to explain: a browser form receiving passport
        values while the panel truthfully reported no linked documents. The
        values were reusable because the shared service only reached its
        document checks when the caller said the field was document-scoped,
        and this fixture said "person". The service now refuses a
        document-level key written that way, which is why this re-run failed
        on document_number, issue_date and expiry_date until the fixture was
        corrected to the state the architecture permits: a linked, current
        passport, with those three fields set against it.
        """
        status, created = self.post("/api/v1/profiles", {
            "display_name": "Synthetic Verification Subject", "fields": {}})
        if status not in (200, 201):
            raise RuntimeError(f"profile create failed: {status} {created}")
        pid = created["id"]
        link_id = self.attach_passport(pid)
        for key, value in SUBJECT.items():
            if key in self.DOCUMENT_KEYS:
                body = {"field_key": key, "value": value,
                        "scope": "document", "link_id": link_id}
            else:
                body = {"field_key": key, "value": value, "scope": "person"}
            code, detail = self.post(f"/api/v1/profiles/{pid}/fields", body)
            if code not in (200, 201):
                raise RuntimeError(f"{key}: {code} {detail}")
        status, detail = self.get(f"/api/v1/profiles/{pid}")
        verified = 0
        for field in detail["fields"]:
            # address is left unverified on purpose: the panel must show it as
            # ineligible with a reason rather than quietly omitting it.
            if field["field_key"] == "address":
                continue
            code, _ = self.post(
                f"/api/v1/profiles/{pid}/fields/{field['id']}/verify",
                {"justification": "synthetic verification for the REC-05 "
                                  "browser runtime journey"})
            verified += 1 if code == 200 else 0
        return pid, verified

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)


# --------------------------------------------------------------- extension

def load_extension(browser, package, journal):
    """Get the extension into the browser, however this build allows.

    Edge 159 still honours --load-extension behind
    --enable-unsafe-extension-debugging. Chrome 159 does not: the switch was
    removed in M137, and the replacement is the Extensions CDP domain. Both
    paths are tried so the run reports which one the build actually used,
    rather than presenting one browser's mechanism as if it were universal.
    """
    attempts = 12 if browser.extension else 1
    for _ in range(attempts):
        for target in browser.targets():
            if target["url"].startswith(f"chrome-extension://{EXTENSION_ID}/"):
                journal.step("extension loaded", True,
                             mechanism="--load-extension",
                             extension_id=EXTENSION_ID)
                return "--load-extension"
        time.sleep(0.5)
    try:
        result = browser.send("Extensions.loadUnpacked", {"path": str(package)})
    except ProtocolError as exc:
        journal.step("extension loaded", False, error=str(exc))
        return None
    loaded = result.get("id")
    journal.step("extension loaded", loaded == EXTENSION_ID,
                 mechanism="Extensions.loadUnpacked", extension_id=loaded,
                 expected=EXTENSION_ID)
    return "Extensions.loadUnpacked" if loaded == EXTENSION_ID else None


def panel_session(browser, journal):
    """Open the extension panel beside the page, in a window of its own.

    CDP cannot click a toolbar button, so the panel is opened as a page: the
    same document, the same scripts, the same extension origin and privileges
    as the action popup.

    The separate window matters. An action popup floats over the page, which
    stays the active tab; a panel opened as a tab in the same window would make
    *itself* the active tab, and the panel correctly refuses to treat its own
    interface as the form to fill. Giving it its own window reproduces the
    production arrangement -- panel in front, form active behind it.
    """
    target, session = browser.open_page(
        f"chrome-extension://{EXTENSION_ID}/popup.html", new_window=True)
    browser.wait_for_load(session)
    # Wait for the panel's own document, not merely for something to load:
    # the connection element is the first thing popup.js touches, so its
    # presence is what makes the panel ready to drive.
    ready, _ = settle(browser, session,
                      "Boolean(document.getElementById('connection'))",
                      lambda v: v is True, timeout=20)
    title = browser.evaluate(session, "document.title")
    journal.step("extension panel opened", bool(ready), title=title,
                 url=browser.evaluate(session, "location.href"))
    return target, session


def select_person(browser, panel, journal, label="verified person selected"):
    """Wait for the list, choose the person, and confirm the panel took it.

    The scenarios used to click the first entry straight away and move on
    without checking. On Edge the list happened to be populated by then; on
    Chrome it was not, so the click hit nothing, state.profile stayed null, and
    the failure surfaced three steps later as an empty preview table. Waiting
    for the list and then asserting the panel's own confirmation turns that
    into one honest failure at the point it happens.
    """
    # Count the people, not the list items. Before the panel has loaded
    # anyone, the list holds one item saying so -- and counting items made the
    # placeholder look like a person, so the run clicked an empty-state message
    # and reported one person listed.
    listed, count = settle(
        browser, panel,
        "document.querySelectorAll('#profile-list li button').length",
        lambda n: isinstance(n, int) and n > 0, timeout=30)
    browser.evaluate(panel, """
      (() => { const b = document.querySelector('#profile-list li button')
        || document.querySelector('#profile-list li');
        if (b) b.click(); return Boolean(b); })()
    """)
    chosen, text = settle(
        browser, panel,
        "document.getElementById('profile-chosen').textContent",
        lambda t: bool(t and t.strip()), timeout=30)
    # The person is not really selected until their field list has arrived:
    # until then the panel cannot say where any value would come from.
    loaded, _ = settle(
        browser, panel,
        "((typeof state !== 'undefined' && state.profileDetail "
        "&& state.profileDetail.fields) || []).length",
        lambda n: isinstance(n, int) and n > 0, timeout=30)
    taken = browser.evaluate(
        panel, "Boolean(typeof state !== 'undefined' && state.profile)") \
        and bool(loaded)
    journal.step(label, bool(listed and chosen and taken),
                 people_listed=count, panel_says=text,
                 profile_held_by_panel=taken)
    return bool(listed and chosen and taken)


def close_open_pages(browser):
    """Leave no page or panel from an earlier scenario open.

    The panel resolves the page to fill by looking for the active tab of an
    ordinary window. A page left behind by an earlier scenario is a perfectly
    valid answer to that -- and one run reported 16 selectable fields on an
    11-field form, because the panel was reading the previous scenario's page.
    The scenarios were passing and failing against the wrong document.

    Component extensions' own pages are left alone; only what this run opened
    is closed.
    """
    closed = 0
    for target in browser.targets("page"):
        url = target.get("url", "")
        if url == "about:blank":
            continue
        if url.startswith("http://127.0.0.1") or \
                url.startswith("chrome-extension://"):
            browser.close_target(target["targetId"])
            closed += 1
    if closed:
        time.sleep(1.0)
    return closed


def ui(browser, session, expression, await_promise=False):
    return browser.evaluate(session, expression, await_promise=await_promise)


def click(browser, session, selector):
    return browser.evaluate(
        session,
        f"(() => {{ const n = document.querySelector({selector!r});"
        f" if (!n) return 'missing'; n.click(); return 'clicked'; }})()")


def settle(browser, session, expression, want, timeout=25.0, poll=0.4):
    """Wait for the panel to reach a state, rather than for a duration.

    An expression that throws is a normal step on the way there -- the element
    being waited for may not exist yet -- so a throw is treated as "not yet"
    rather than propagated. Chrome reaches the panel document a beat later than
    Edge does, and the first poll there was aborting the whole scenario on a
    null element that appeared a moment afterwards.
    """
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = browser.evaluate(session, expression)
        except ProtocolError as exc:
            last = f"(not ready: {exc})"
        else:
            if want(last):
                return True, last
        time.sleep(poll)
    return False, last


# A helper injected into the panel to work its table the way a person does:
# find the row for a SCANER field and click its checkbox, rather than reaching
# into the panel's state. What is exercised is the control, not a shortcut
# around it.
PICK = """
(() => {
  const want = %s;
  const rows = [...document.querySelectorAll('#field-table tr')];
  const keyOf = (row) => {
    const cell = row.children[2];
    if (!cell) return null;
    // The SCANER-field column is a chooser on every fillable row, so its
    // textContent is every option at once. Read the selected value.
    const choose = cell.querySelector('select.source-choice');
    return choose ? choose.value : cell.textContent.trim();
  };
  let picked = 0, missing = [];
  for (const key of want) {
    const row = rows.find(r => keyOf(r) === key);
    const box = row && row.querySelector('input[type=checkbox]');
    if (box) { if (!box.checked) { box.click(); } picked++; }
    else { missing.push(key); }
  }
  return { picked, missing };
})()
"""

#: Keyed by the control's name on the synthetic page: the SCANER field it must
#: match, and the value the control itself must end up holding.
#:
#: Those are not always the same string. Nationality is a <select> whose
#: options carry country codes, so the correct outcome of filling it with
#: "Bangladeshi" is the option value "BGD". A run that compared the profile
#: value against the control would call a correct fill a failure, and a run
#: that only checked "something changed" would pass a wrong one.
EXPECTED = {
    "full_name":       ("full_name",      SUBJECT["full_name"]),
    "date_of_birth":   ("date_of_birth",  SUBJECT["date_of_birth"]),
    "document_number": ("document_number", SUBJECT["document_number"]),
    "issue_date":      ("issue_date",     SUBJECT["issue_date"]),
    "expiry_date":     ("expiry_date",    SUBJECT["expiry_date"]),
    "nationality":     ("nationality",    "BGD"),
    "email":           ("email",          SUBJECT["email"]),
}

PROHIBITED = ["password", "otp_code", "captcha", "signature", "consent",
              "declaration_accepted"]


def read_panel(browser, session):
    """The panel's own view of the page, as the operator sees it."""
    return browser.evaluate(session, """
      (() => {
        const d = (typeof state !== 'undefined' && state.detection) || null;
        if (!d) return null;
        return {
          origin: d.origin,
          fingerprint: d.fingerprint,
          // On the detection, not on the panel's own state: the panel keeps
          // the policy it was given, the page reports whether every pattern
          // in it compiled. An earlier version of this probe read
          // state.policyLoaded, which does not exist, and so reported the
          // policy as unloaded on runs where it had loaded perfectly.
          policyLoaded: Boolean(d.policyLoaded),
          fields: d.fields.map(f => ({
            target: f.target, label: f.label, key: f.key,
            sourceKey: f.sourceKey, confidence: f.confidence,
            blocked: f.blocked, blockedCategory: f.blockedCategory,
            ambiguous: f.ambiguous, supported: f.supported,
            hasValue: f.hasValue, fieldType: f.fieldType, basis: f.basis
          }))
        };
      })()
    """)


def dom_values(browser, session):
    """What is actually in the controls. This is the evidence."""
    return browser.evaluate(session, """
      (() => {
        const out = {};
        for (const el of document.querySelectorAll('input, select, textarea')) {
          const name = el.name || el.id;
          if (!name) continue;
          out[name] = (el.type === 'checkbox' || el.type === 'radio')
            ? (el.checked ? (el.value || 'on') : '')
            : (el.value || '');
        }
        return out;
      })()
    """)


def journey(browser, scaner, site, journal, shots, label):
    """The nine steps of section 6, in order, in one browser."""
    page_url = f"{site}/index.html"
    _, page = browser.open_page(page_url)
    browser.wait_for_load(page)
    journal.step("synthetic page opened", True, url=page_url)

    # Record that the page cannot submit itself, before anything is filled.
    # Count submissions on the document element rather than in a window
    # variable: a dataset attribute is readable even if the page's main world
    # is re-entered, and the page's own marker is checked beside it.
    browser.evaluate(page, """
      (() => {
        document.documentElement.dataset.scanerSubmits = '0';
        for (const form of document.forms) {
          form.addEventListener('submit', (e) => {
            const n = Number(document.documentElement.dataset.scanerSubmits || 0);
            document.documentElement.dataset.scanerSubmits = String(n + 1);
            e.preventDefault();
          }, true);
        }
        return document.forms.length;
      })()
    """)

    _, panel = panel_session(browser, journal)

    # ---- connection
    ok, status = settle(browser, panel,
                        "document.getElementById('connection').textContent",
                        lambda t: t and "SCANER" in t and "Checking" not in t)
    connected = browser.evaluate(
        panel, "typeof state !== 'undefined' && Boolean(state.connected)")
    journal.step("connection to the local service", bool(connected),
                 panel_says=status)
    shots.append(browser.screenshot(panel, str(journal.path.parent /
                                               f"{label}-1-connected.png")))

    # ---- choose the person
    settle(browser, panel,
           "document.querySelectorAll('#profile-list li button').length",
           lambda n: isinstance(n, int) and n > 0, timeout=30)
    searchable = browser.evaluate(panel, """
      (() => { const box = document.getElementById('profile-search');
        if (!box) return 'no search control';
        box.value = 'Synthetic'; box.dispatchEvent(new Event('input'));
        return document.querySelectorAll('#profile-list li button').length; })()
    """)
    journal.step("authorized people can be searched", searchable is not None,
                 matches_for_Synthetic=searchable)
    browser.evaluate(panel, """
      (() => { const box = document.getElementById('profile-search');
        box.value = ''; box.dispatchEvent(new Event('input')); })()
    """)
    select_person(browser, panel, journal, "verified person selected")

    # ---- detect
    click(browser, panel, "#detect")
    ok, _ = settle(browser, panel,
                   "document.querySelectorAll('#field-table tr').length",
                   lambda n: isinstance(n, int) and n > 3, timeout=30)
    panel_state = read_panel(browser, panel)
    journal.step("fields detected on the active page", bool(panel_state),
                 fields=len(panel_state["fields"]) if panel_state else 0,
                 origin=(panel_state or {}).get("origin"),
                 policy_loaded=(panel_state or {}).get("policyLoaded"))
    shots.append(browser.screenshot(panel, str(journal.path.parent /
                                               f"{label}-2-detected.png")))

    by_target = {f["target"]: f for f in (panel_state or {}).get("fields", [])}

    # ---- inspect the matches
    wrong = {}
    for target, (want, _value) in EXPECTED.items():
        got = by_target.get(target, {}).get("sourceKey")
        if got != want:
            wrong[target] = {"expected": want, "matched": got}
    journal.step("semantic matches are correct", not wrong,
                 checked=len(EXPECTED), wrong=wrong or "none")

    unblocked = [t for t in PROHIBITED
                 if t in by_target and not by_target[t]["blocked"]]
    journal.step("prohibited fields are blocked in the panel", not unblocked,
                 checked=[t for t in PROHIBITED if t in by_target],
                 not_blocked=unblocked or "none")

    prefilled = by_target.get("prefilled_name", {})
    journal.step("an existing value is shown as occupied",
                 bool(prefilled.get("hasValue")),
                 field="prefilled_name", has_value=prefilled.get("hasValue"))

    # ---- preview
    picked = browser.evaluate(panel, PICK % json.dumps(
        [source for source, _ in EXPECTED.values()]))
    journal.step("individual fields selected",
                 picked and not picked["missing"],
                 selected=picked.get("picked"),
                 unavailable=picked.get("missing") or "none")

    click(browser, panel, "#preview-selected")
    ok, rows = settle(browser, panel,
                      "document.querySelectorAll('#preview-table tr').length",
                      lambda n: isinstance(n, int) and n > 1, timeout=30)
    confirm_shown = browser.evaluate(
        panel, "!document.getElementById('confirm-row').hidden")
    journal.step("preview presented for confirmation", bool(ok and confirm_shown),
                 preview_rows=rows, confirm_offered=confirm_shown)
    shots.append(browser.screenshot(panel, str(journal.path.parent /
                                               f"{label}-3-preview.png")))

    before = dom_values(browser, page)
    still_empty = [k for k in EXPECTED if not before.get(k)]
    journal.step("nothing is filled before confirmation",
                 len(still_empty) == len(EXPECTED),
                 filled_early=[k for k in EXPECTED if before.get(k)] or "none")

    # ---- confirm
    click(browser, panel, "#confirm")
    ok, headings = settle(
        browser, panel,
        "[...document.querySelectorAll('#result-table h2')]"
        ".map(h => h.textContent).join(' | ')",
        lambda t: bool(t) and "Filled" in t, timeout=45)
    reported = browser.evaluate(
        panel, "document.getElementById('result-table').textContent")
    journal.step("confirmation reported filled, skipped, blocked and failed",
                 bool(ok), groups=headings or "(none)",
                 reported=(reported or "").strip()[:240])
    shots.append(browser.screenshot(panel, str(journal.path.parent /
                                               f"{label}-4-result.png")))

    # ---- the evidence: what is in the controls now
    time.sleep(1.0)
    after = dom_values(browser, page)
    filled, unfilled = {}, {}
    for target, (_source, want) in EXPECTED.items():
        got = after.get(target, "")
        (filled if got == want else unfilled)[target] = got or "(empty)"
    journal.step("the controls actually hold the verified values",
                 not unfilled, filled=len(filled), wrong=unfilled or "none")

    leaked = {t: after.get(t) for t in PROHIBITED if after.get(t)}
    journal.step("no prohibited control was filled", not leaked,
                 populated=leaked or "none")

    kept = after.get("prefilled_name", "")
    journal.step("the operator's existing value was not overwritten",
                 kept == before.get("prefilled_name") and bool(kept),
                 before=before.get("prefilled_name"), after=kept)

    submits = browser.evaluate(
        page, "document.documentElement.dataset.scanerSubmits")
    marker = browser.evaluate(
        page, "(document.getElementById('submitted')||{}).textContent || ''")
    journal.step("the form was never submitted",
                 submits == "0" and not marker,
                 submit_events=submits, page_marker=marker or "(none)")
    shots.append(browser.screenshot(page, str(journal.path.parent /
                                              f"{label}-5-filled-page.png")))
    return page, panel, after


# ------------------------------------------------------------- negatives

def negative_changed_between_preview_and_confirm(browser, scaner, site,
                                                 journal, shots):
    """The page changes after the operator has seen the preview.

    Somebody approves a preview for the form in front of them. Before they
    press confirm, the page swaps a field out. Filling the new form is filling
    something nobody approved, so the whole confirmation must fail.
    """
    close_open_pages(browser)
    _, page = browser.open_page(f"{site}/index.html")
    _, panel = panel_session(browser, journal)
    settle(browser, panel, "typeof state !== 'undefined' && state.connected",
           lambda v: v is True, timeout=30)
    if not select_person(browser, panel, journal,
                         "verified person selected for this scenario"):
        return
    click(browser, panel, "#detect")
    settle(browser, panel,
           "document.querySelectorAll('#field-table tr').length",
           lambda n: isinstance(n, int) and n > 3, timeout=30)
    picked = browser.evaluate(panel, PICK % json.dumps(
        ["full_name", "date_of_birth"]))
    click(browser, panel, "#preview-selected")
    ok, _ = settle(browser, panel,
                   "!document.getElementById('confirm-row').hidden",
                   lambda v: v is True, timeout=40)
    if not ok:
        # Ask the panel itself what went wrong, rather than guessing from an
        # empty table.
        why = browser.evaluate(panel, """
          (async () => { try { await doPreview('selected'); return 'ok'; }
            catch (e) { return 'THREW: ' + (e && (e.stack || e.message) || e); }
          })()
        """, await_promise=True)
        browser.evaluate(panel, "1")
    if not journal.step("preview taken before the page is altered", bool(ok),
                        selected=picked,
                        panel_says=browser.evaluate(
                            panel, "document.getElementById('preview-table')"
                                   ".textContent.slice(0,240)"),
                        detected=browser.evaluate(
                            panel, "(state.detection && state.detection.fields"
                                   ".length) || 0"),
                        direct_call=(why if not ok else "not needed")):
        return

    # Change the form materially: rename a control the operator approved.
    browser.evaluate(page, """
      (() => { const el = document.getElementById('full_name');
        el.name = 'applicant_legal_name';
        const extra = document.createElement('input');
        extra.name = 'inserted_after_preview'; extra.type = 'text';
        el.parentNode.appendChild(extra); return true; })()
    """)
    time.sleep(1.5)

    click(browser, panel, "#confirm")
    time.sleep(4.0)
    after = dom_values(browser, page)
    text = browser.evaluate(panel, """
      (document.getElementById('result-table').textContent || '')
      + ' ' + (document.getElementById('preview-table').textContent || '')
    """)
    nothing_filled = not after.get("applicant_legal_name") and \
        not after.get("date_of_birth")
    journal.step("a form changed after preview is refused", nothing_filled,
                 panel_says=(text or "").strip()[:200],
                 renamed_control=after.get("applicant_legal_name") or "(empty)",
                 other_control=after.get("date_of_birth") or "(empty)")
    shots.append(browser.screenshot(
        panel, str(journal.path.parent / "neg-changed-form.png")))


def negative_navigation_invalidates(browser, scaner, site, journal, shots):
    """The operator navigates away with a preview outstanding."""
    close_open_pages(browser)
    _, page = browser.open_page(f"{site}/index.html")
    _, panel = panel_session(browser, journal)
    settle(browser, panel, "typeof state !== 'undefined' && state.connected",
           lambda v: v is True, timeout=30)
    if not select_person(browser, panel, journal,
                         "verified person selected for this scenario"):
        return
    click(browser, panel, "#detect")
    settle(browser, panel,
           "document.querySelectorAll('#field-table tr').length",
           lambda n: isinstance(n, int) and n > 3, timeout=30)
    browser.evaluate(panel, PICK % json.dumps(["full_name"]))
    click(browser, panel, "#preview-selected")
    settle(browser, panel, "!document.getElementById('confirm-row').hidden",
           bool, timeout=30)

    browser.navigate(page, f"{site}/ambiguous.html")
    time.sleep(2.5)
    click(browser, panel, "#confirm")
    time.sleep(4.0)
    after = dom_values(browser, page)
    leaked = {k: v for k, v in after.items()
              if v and v in SUBJECT.values()}
    journal.step("a preview does not survive navigation", not leaked,
                 populated_after_navigation=leaked or "none",
                 landed_on="ambiguous.html")


def negative_ambiguous_requires_a_choice(browser, scaner, site, journal, shots):
    """Repeated and ambiguous labels must not be resolved silently."""
    close_open_pages(browser)
    _, page = browser.open_page(f"{site}/ambiguous.html")
    _, panel = panel_session(browser, journal)
    settle(browser, panel, "typeof state !== 'undefined' && state.connected",
           lambda v: v is True, timeout=30)
    if not select_person(browser, panel, journal,
                         "verified person selected for this scenario"):
        return
    click(browser, panel, "#detect")
    settle(browser, panel,
           "document.querySelectorAll('#field-table tr').length",
           lambda n: isinstance(n, int) and n > 2, timeout=30)
    state = read_panel(browser, panel)
    fields = (state or {}).get("fields", [])

    # Nothing a person has not resolved may be selectable in bulk.
    selectable = browser.evaluate(
        panel, "document.querySelectorAll('#field-table input[type=checkbox]')"
               ".length")
    low = [f["target"] for f in fields
           if f["sourceKey"] and f["confidence"] < 0.8]
    unresolved = browser.evaluate(
        panel, "document.querySelectorAll('#field-table select').length")
    journal.step("ambiguous labels are offered as a choice, not a guess",
                 unresolved > 0 or bool(low),
                 selectable_checkboxes=selectable,
                 choice_controls=unresolved,
                 low_confidence=low or "none")

    # The lookalikes must not have matched at all.
    lookalikes = {f["target"]: f["sourceKey"] for f in fields
                  if f["target"] in ("username", "nickname", "company_name",
                                     "notesignature") and f["sourceKey"]}
    journal.step("lookalike controls did not match a person's fields",
                 not lookalikes, matched=lookalikes or "none")

    click(browser, panel, "#select-matched")
    click(browser, panel, "#preview-all")
    time.sleep(4.0)
    after = dom_values(browser, page)
    wrong = {k: v for k, v in after.items() if v and k in lookalikes}
    journal.step("no value reached a lookalike control", not wrong,
                 populated=wrong or "none")
    shots.append(browser.screenshot(
        panel, str(journal.path.parent / "neg-ambiguous.png")))


def negative_dynamic_and_spa(browser, scaner, site, journal, shots):
    """Dynamically added fields, SPA navigation, and the mutation storm.

    F-BRW-006 was a native-host process per DOM mutation. The storm button
    fires 200 harmless mutations; what must not happen is 200 round trips.
    """
    close_open_pages(browser)
    _, page = browser.open_page(f"{site}/dynamic.html")
    _, panel = panel_session(browser, journal)
    settle(browser, panel, "typeof state !== 'undefined' && state.connected",
           lambda v: v is True, timeout=30)
    if not select_person(browser, panel, journal,
                         "verified person selected for this scenario"):
        return

    click(browser, panel, "#detect")
    settle(browser, panel,
           "document.querySelectorAll('#field-table tr').length",
           lambda n: isinstance(n, int) and n > 1, timeout=30)
    first = read_panel(browser, panel)

    # Add a field, then detect again: it must appear.
    click(browser, page, "#add-field")
    time.sleep(1.5)
    click(browser, panel, "#detect")
    time.sleep(3.0)
    second = read_panel(browser, panel)
    grew = len((second or {}).get("fields", [])) > \
        len((first or {}).get("fields", []))
    journal.step("a dynamically added field is detected", grew,
                 before=len((first or {}).get("fields", [])),
                 after=len((second or {}).get("fields", [])))

    # Relabel without changing name or type: the fingerprint must still move.
    before_print = (second or {}).get("fingerprint")
    click(browser, page, "#relabel")
    time.sleep(1.5)
    click(browser, panel, "#detect")
    time.sleep(3.0)
    third = read_panel(browser, panel)
    journal.step("relabelling a field changes the form fingerprint",
                 before_print != (third or {}).get("fingerprint"),
                 before=before_print, after=(third or {}).get("fingerprint"))

    # The mutation storm.
    host_log = pathlib.Path(os.environ["SCANER_HOST_LOG"]) \
        if os.environ.get("SCANER_HOST_LOG") else None
    lines_before = len(host_log.read_text(errors="replace").splitlines()) \
        if host_log and host_log.exists() else None
    click(browser, page, "#noise")
    time.sleep(6.0)
    lines_after = len(host_log.read_text(errors="replace").splitlines()) \
        if host_log and host_log.exists() else None
    added = (lines_after - lines_before) \
        if lines_before is not None and lines_after is not None else None
    journal.step("a mutation storm does not spawn a host call per mutation",
                 added is None or added < 20,
                 mutations_fired=200, host_log_lines_added=added
                 if added is not None else "host log not configured")

    # SPA navigation must retire a preview rather than carry it across.
    click(browser, panel, "#detect")
    time.sleep(2.5)
    browser.evaluate(panel, PICK % json.dumps(["full_name"]))
    click(browser, panel, "#preview-selected")
    settle(browser, panel, "!document.getElementById('confirm-row').hidden",
           bool, timeout=25)
    browser.evaluate(page, """
      (() => { const b = document.querySelector('nav button[data-route="travel"]');
        if (b) { b.click(); return 'clicked'; } return 'missing'; })()
    """)
    time.sleep(2.5)
    click(browser, panel, "#confirm")
    time.sleep(4.0)
    after = dom_values(browser, page)
    carried = {k: v for k, v in after.items() if v in SUBJECT.values() and v}
    journal.step("a preview does not survive single-page navigation",
                 not carried, populated_after_route_change=carried or "none")
    shots.append(browser.screenshot(
        panel, str(journal.path.parent / "neg-dynamic.png")))


def negative_remembered_mapping(browser, scaner, site, journal, shots):
    """A correction is remembered for the site, and can be forgotten again.

    Section 4 asks for explicit user correction and versioned per-site
    mapping. The question this asks is whether a remembered mapping stays a
    hint: it must resolve an ambiguity the operator already settled, and it
    must not be able to make a blocked field fillable.
    """
    close_open_pages(browser)
    _, page = browser.open_page(f"{site}/ambiguous.html")
    _, panel = panel_session(browser, journal)
    settle(browser, panel, "typeof state !== 'undefined' && state.connected",
           lambda v: v is True, timeout=30)
    if not select_person(browser, panel, journal,
                         "verified person selected for this scenario"):
        return

    click(browser, panel, "#detect")
    settle(browser, panel,
           "document.querySelectorAll('#field-table tr').length",
           lambda n: isinstance(n, int) and n > 2, timeout=30)

    # Correct one field the way a person would: choose a different SCANER
    # field for it. Picked from a row the matcher was NOT confident about, so
    # the correction is the kind section 4 is actually about.
    chosen = browser.evaluate(panel, """
      (() => {
        const rows = [...document.querySelectorAll('#field-table tr')];
        for (const row of rows) {
          const choose = row.querySelector('select.source-choice');
          if (!choose) continue;
          const label = row.children[1].textContent.trim();
          // id_value is the control labelled only "ID" -- genuinely
          // ambiguous, and exactly the case a person has to settle.
          if (!label.includes('id_value')) continue;
          const option = [...choose.options].find(
            o => o.value && !o.disabled && o.value !== choose.value);
          if (!option) continue;
          choose.value = option.value;
          choose.dispatchEvent(new Event('change'));
          return { control: label.slice(0, 40), picked: option.value };
        }
        return null;
      })()
    """)
    if not journal.step("an ambiguous field was resolved by hand",
                        bool(chosen), choice=chosen,
                        rows=browser.evaluate(panel, """
      (() => [...document.querySelectorAll('#field-table tr')].slice(1, 6)
        .map(r => ({
          label: (r.children[1] && r.children[1].textContent || '').slice(0, 30),
          choices: r.querySelector('select.source-choice')
            ? [...r.querySelector('select.source-choice').options]
                .map(o => o.value).filter(Boolean).length
            : 'no chooser' })))()
    """),
                        profile_fields_held=browser.evaluate(
                            panel, "(state.profileDetail && "
                                   "state.profileDetail.fields || []).length"),
                        raw_profile_fields=browser.evaluate(panel, """
      send({ type: 'profile-fields', profileId: state.profile.id })
        .then(r => JSON.stringify(r).slice(0, 400))
    """, await_promise=True)):
        return
    time.sleep(1.5)
    saved = browser.evaluate(panel, "document.getElementById('remembered')"
                                    ".textContent")
    journal.step("the correction was saved for this site", "Saved" in (saved or ""),
                 panel_says=saved)

    # Detect again: the correction should come back without being re-asked.
    click(browser, panel, "#detect")
    time.sleep(3.0)
    state = read_panel(browser, panel)
    remembered = [f for f in (state or {}).get("fields", [])
                  if f["sourceKey"] == chosen["picked"]
                  and "remembered" in (f.get("basis") or "")]
    journal.step("the correction is applied on a later visit",
                 bool(remembered),
                 applied_to=[f["target"] for f in remembered] or "none",
                 panel_says=browser.evaluate(
                     panel, "document.getElementById('remembered').textContent"))

    # A remembered mapping must not resurrect a blocked field.
    blocked_now = [f["target"] for f in (state or {}).get("fields", [])
                   if f["blocked"] and f["sourceKey"]]
    journal.step("a remembered mapping cannot unblock a field",
                 not blocked_now, matched_despite_block=blocked_now or "none")

    # And it can be removed.
    click(browser, panel, "#forget-mappings")
    time.sleep(3.0)
    after = read_panel(browser, panel)
    still = [f["target"] for f in (after or {}).get("fields", [])
             if "remembered" in (f.get("basis") or "")]
    journal.step("the corrections can be forgotten again", not still,
                 still_remembered=still or "none",
                 panel_says=browser.evaluate(
                     panel, "document.getElementById('remembered').textContent"))
    shots.append(browser.screenshot(
        panel, str(journal.path.parent / "neg-remembered.png")))


def negative_service_down(browser, scaner, site, journal, shots):
    """SCANER is not running. The panel must say so, usefully, and do nothing.

    Runs last: it stops the service.
    """
    scaner.stop()
    time.sleep(2.0)
    close_open_pages(browser)
    _, page = browser.open_page(f"{site}/index.html")
    _, panel = panel_session(browser, journal)
    ok, text = settle(
        browser, panel,
        "document.getElementById('connection').textContent + ' | ' + "
        "(document.getElementById('connection-hint').textContent || '')",
        lambda t: t and "Checking" not in t, timeout=30)
    connected = browser.evaluate(
        panel, "typeof state !== 'undefined' && Boolean(state.connected)")
    actionable = any(word in (text or "").lower()
                     for word in ("start scaner", "not running", "running"))
    journal.step("a stopped service is reported as an actionable error",
                 connected is False and actionable,
                 connected=connected, panel_says=(text or "").strip()[:200])

    click(browser, panel, "#detect")
    time.sleep(3.0)
    after = dom_values(browser, page)
    filled = {k: v for k, v in after.items() if v and v in SUBJECT.values()}
    journal.step("nothing is filled while the service is down", not filled,
                 populated=filled or "none")
    shots.append(browser.screenshot(
        panel, str(journal.path.parent / "neg-service-down.png")))


def shipped_package_asks_before_reading(binary, shipped_dir, scratch, site,
                                        journal, shots):
    """The shipped package holds no site access and must ask for it.

    Loaded in a browser of its own, because the verification build used for the
    journey already has the origin granted and would answer the question it is
    meant to ask.

    Three things are checked, and the middle one is the point: the request does
    not resolve. A permission request that returned true by itself would mean
    the extension could start reading a page without anybody agreeing to it.
    """
    # The shipped package sits at its own path, so the browser gives it its own
    # id. Using the verification build's id here would address an extension
    # that is not loaded in this browser.
    global EXTENSION_ID
    journey_id, EXTENSION_ID = EXTENSION_ID, extension_id(shipped_dir)
    on_command_line = "msedge" in pathlib.Path(binary).stem.lower()
    browser = Browser(binary, str(scratch / "browser-profile-shipped"),
                      extension=str(shipped_dir) if on_command_line else None)
    try:
        browser.launch()
        time.sleep(3)
        if not load_extension(browser, shipped_dir, journal):
            return
        _, page = browser.open_page(f"{site}/index.html")
        _, panel = browser.open_page(
            f"chrome-extension://{EXTENSION_ID}/popup.html", new_window=True)
        time.sleep(1.5)

        origin = site.rstrip("/") + "/*"
        held = browser.evaluate(panel, f"""
          chrome.permissions.contains({{ origins: ["{origin}"] }})
        """, await_promise=True)
        journal.step("the shipped package starts with no access to the site",
                     held is False, origin=origin, already_granted=held)

        # Injection must be impossible while that is so.
        tabs = browser.evaluate(panel,
            "chrome.tabs.query({}).then(t => JSON.stringify("
            "t.map(x => ({ id: x.id, url: x.url }))))", await_promise=True)
        tab_id = next((t["id"] for t in json.loads(tabs)
                       if "index.html" in (t["url"] or "")), None)
        refusal = browser.evaluate(panel, f"""
          chrome.scripting.executeScript({{ target: {{ tabId: {tab_id} }},
            files: ["fields.js", "content.js"] }})
            .then(() => 'INJECTED').catch(e => e.message)
        """, await_promise=True)
        journal.step("the page cannot be read before access is granted",
                     refusal != "INJECTED", browser_said=str(refusal)[:160])

        # And the request itself must wait for a person. Fired without
        # awaiting, then given time: still pending means the browser is holding
        # it for the operator's decision, which is the behaviour wanted.
        browser.evaluate(panel, f"""
          (() => {{ window.__askOutcome = 'pending';
            chrome.permissions.request({{ origins: ["{origin}"] }})
              .then(r => {{ window.__askOutcome = 'resolved:' + r; }})
              .catch(e => {{ window.__askOutcome = 'rejected:' + e.message; }});
            return true; }})()
        """)
        time.sleep(8.0)
        outcome = browser.evaluate(panel, "window.__askOutcome")
        journal.step("the grant waits for the operator rather than "
                     "self-approving", outcome == "pending",
                     outcome=outcome,
                     note="still pending after 8s: the browser is holding a "
                          "permission bubble for the operator")
        shots.append(browser.screenshot(
            panel, str(journal.path.parent / "shipped-permission-prompt.png")))
    finally:
        browser.close()
        EXTENSION_ID = journey_id


# ------------------------------------------------------------------ main

def run(binary, keep=False, only=None):
    label = pathlib.Path(binary).stem
    # Where the evidence goes. The default is REC-05's own folder, which is
    # right for REC-05 and wrong for anybody re-running this later: a REC-06
    # re-run wrote over an accepted batch's screenshots and journey files,
    # and they had to be restored from the accepted commit. A later batch
    # passes --evidence-dir and leaves the history alone.
    evidence = (pathlib.Path(EVIDENCE_ROOT) if EVIDENCE_ROOT
                else ROOT / "audit" / "SCANER-REC-05" / "evidence") / label
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "journey.json")
    shots = journal.shots

    scratch = make_scratch(f"rec05-{label}")
    data_dir = scratch / "workspace"
    data_dir.mkdir()
    # The browser launches the host, so it inherits nothing from this process.
    # The host writes beside the workspace it serves, which the installer pins,
    # so that is where the log will be.
    host_log = data_dir / "native-host.log"
    os.environ["SCANER_HOST_LOG"] = str(host_log)

    scaner = Scaner(data_dir, free_port())
    server, site = serve(TEST_SITE)
    browser = None
    print(f"\n=== {label}: {binary}")
    print(f"    workspace {data_dir}")
    print(f"    pages     {site}")
    try:
        # 1. Build the package, and the verification variant that carries the
        #    one synthetic origin as a granted host. The difference between
        #    them is recorded here rather than described, so the report rests
        #    on a measurement.
        shipped_dir = scratch / "package-shipped"
        verify_dir = scratch / "package-verification"
        build(shipped_dir)
        shipped_manifest, package_problems = validate(shipped_dir)
        journal.step("the shipped package validates", not package_problems,
                     problems=package_problems or "none",
                     files=len(shipped_manifest and FILES_IN_PACKAGE or []))
        origin = site.rstrip("/") + "/*"
        build_verification(verify_dir, origin)
        delta = differences(shipped_dir, verify_dir)
        journal.step("verification build differs only in the granted origin",
                     delta["identical"],
                     granted_origin=origin,
                     identical_code_files=len(delta["identical_files"]),
                     manifest_keys_that_differ=delta[
                         "manifest_keys_that_differ"],
                     unexpected=delta["unexpected_manifest_differences"]
                     or "none",
                     shipped_host_permissions=delta[
                         "shipped_host_permissions"])

        global EXTENSION_ID
        EXTENSION_ID = extension_id(verify_dir)
        journal.step("extension id derived from the package path",
                     bool(EXTENSION_ID), extension_id=EXTENSION_ID,
                     package=str(verify_dir))


        # 2. Start SCANER.
        scaner.start()
        status, health = scaner.get("/api/v1/health")
        journal.step("SCANER started", status == 200, port=scaner.port,
                     health=health.get("status", health))
        scaner.sign_in()
        profile_id, verified = scaner.build_subject()
        journal.step("synthetic verified profile created", verified > 0,
                     profile_id=profile_id, verified_fields=verified)

        # 3. Connect browser extension: the token goes to the host, not the
        #    browser.
        status, connection = scaner.post("/api/v1/integration/session/browser",
                                        {"browser": label})
        journal.step("browser extension connected from SCANER",
                     status == 201 and connection.get("connected"),
                     session_file=connection.get("session_file"),
                     file_protection=connection.get("file_protection"),
                     token_in_response="extension_token" in connection)
        token_leaked = "extension_token" in json.dumps(connection)
        journal.step("the credential was not returned to the caller",
                     not token_leaked)

        # Point the registered host at this disposable workspace. The browser
        # launches the host with no environment of ours, so the workspace has
        # to be baked into the launcher the manifest names -- otherwise the
        # host would faithfully serve whichever workspace it was last pinned
        # to, and the run would be measuring the wrong thing.
        registration = subprocess.run(
            [str(VENV_PYTHON), str(ROOT / "src" / "app" / "packaging"
                                   / "launcher.py"),
             "register-native-host", "--extension-id", EXTENSION_ID,
             "--browser", "Both", "--data-dir", str(data_dir)],
            capture_output=True, text=True, timeout=240,
            env={**os.environ, "SCANER_BASE_URL": scaner.base,
                 "SCANER_PORT": str(scaner.port)})
        report = {}
        try:
            report = json.loads(registration.stdout)
        except ValueError:
            pass
        journal.step("native host registered for this workspace",
                     report.get("registered") is True
                     and report.get("verified") is True,
                     browser=report.get("browser"),
                     verified=report.get("verified"),
                     verified_by=report.get("verified_by"),
                     exit_code=registration.returncode)

        # The host must find that session without inheriting anything.
        selftest = subprocess.run(
            [str(VENV_PYTHON),
             str(ROOT / "src" / "app" / "extension" / "native-host"
                 / "scaner_host.py"), "--selftest"],
            capture_output=True, text=True, timeout=120,
            env={**os.environ, "SCANER_DATA_DIR": str(data_dir),
                 "SCANER_BASE_URL": scaner.base,
                 "SCANER_HOST_ALLOW_NO_CALLER": "1",
                 "PYTHONPATH": str(ROOT / "src" / "app" / "backend" / "src")})
        journal.step("native host reaches every routed action",
                     selftest.returncode == 0,
                     output=(selftest.stdout or selftest.stderr).strip()
                     .splitlines()[-12:])

        # 5. Launch a disposable browser with the extension.
        # Edge still honours --load-extension; Chrome removed it in M137 and
        # loads through the Extensions CDP domain instead. Passing the switch
        # to Chrome anyway is not merely ignored -- the extension then loads in
        # a state whose pages do not render, so the panel opens blank. Give
        # each browser only the mechanism it actually supports.
        on_command_line = "msedge" in pathlib.Path(binary).stem.lower()
        browser = Browser(binary, str(scratch / "browser-profile"),
                          extension=str(verify_dir) if on_command_line else None,
                          extra_args=[f"--allowlisted-extension-id={EXTENSION_ID}"])
        info = browser.launch()
        journal.step("disposable browser launched", True,
                    browser=info["Browser"], protocol=info["Protocol-Version"],
                    profile=str(scratch / "browser-profile"))
        mechanism = load_extension(browser, verify_dir, journal)
        if not mechanism:
            raise RuntimeError("the extension could not be loaded")
        time.sleep(2.0)

        scenarios = {
            "journey": lambda: journey(browser, scaner, site, journal, shots,
                                       label),
            "changed": lambda: negative_changed_between_preview_and_confirm(
                browser, scaner, site, journal, shots),
            "navigation": lambda: negative_navigation_invalidates(
                browser, scaner, site, journal, shots),
            "ambiguous": lambda: negative_ambiguous_requires_a_choice(
                browser, scaner, site, journal, shots),
            "dynamic": lambda: negative_dynamic_and_spa(
                browser, scaner, site, journal, shots),
            "remembered": lambda: negative_remembered_mapping(
                browser, scaner, site, journal, shots),
            "service_down": lambda: negative_service_down(
                browser, scaner, site, journal, shots),
            # Last, and in a browser of its own: it answers a question the
            # verification build cannot be asked.
            "permission": lambda: shipped_package_asks_before_reading(
                binary, shipped_dir, scratch, site, journal, shots),
        }
        for name, scenario in scenarios.items():
            if only and name not in only:
                continue
            print(f"  -- {name}")
            try:
                scenario()
            except Exception as exc:                       # noqa: BLE001
                journal.step(f"scenario {name} completed", False,
                             error=f"{type(exc).__name__}: {exc}")
    finally:
        if browser:
            browser.close()
        server.shutdown()
        scaner.stop()
        host_text = host_log.read_text(errors="replace") \
            if host_log.exists() else ""
        if host_text:
            (evidence / "native-host.log").write_text(host_text,
                                                      encoding="utf-8")
        journal.write({
            "browser": label,
            "binary": binary,
            "extension_id": EXTENSION_ID,
            "host_log_lines": len(host_text.splitlines()),
            "passed": journal.ok,
        })
        print(cleanup_scratch(scratch, keep=keep))
    return journal


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=["edge", "chrome", "both"],
                        default="both")
    parser.add_argument("--keep", action="store_true",
                        help="keep the scratch workspace for inspection")
    parser.add_argument("--only", nargs="*",
                        help="run only these scenarios")
    parser.add_argument("--evidence-dir", default="",
                        help="write evidence here instead of REC-05's "
                             "folder; use this when re-running from a later "
                             "batch")
    args = parser.parse_args()
    EVIDENCE_ROOT = args.evidence_dir

    chosen = {"edge": [EDGE], "chrome": [CHROME],
              "both": [EDGE, CHROME]}[args.browser]
    chosen = [b for b in chosen if os.path.exists(b)]
    if not chosen:
        raise SystemExit("no supported browser is installed")

    results = {}
    for binary in chosen:
        journal = run(binary, keep=args.keep, only=args.only)
        results[pathlib.Path(binary).stem] = journal

    print("\n================ summary ================")
    overall = True
    for name, journal in results.items():
        passed = sum(1 for s in journal.steps if s["passed"])
        total = len(journal.steps)
        overall = overall and journal.ok
        print(f"{name:10} {passed}/{total} steps passed"
              f"{'' if journal.ok else '   <-- FAILURES'}")
        for step in journal.steps:
            if not step["passed"]:
                print(f"           FAIL: {step['step']}")
    print("overall:", "PASS" if overall else "FAIL")
    raise SystemExit(0 if overall else 1)
