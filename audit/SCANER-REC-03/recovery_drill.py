"""SCANER-REC-03 section 4 - mandatory Windows backup and recovery drill.

Runs the nine prescribed steps end to end against disposable synthetic
workspaces only.  Nothing outside the directories this script creates is
read, written or deleted, and the ACTIVE workspace is never a restore target.

  1. Create a populated synthetic ENCRYPTED workspace.
  2. Generate a backup.
  3. Restore into a fresh isolated data directory.
  4. Simulate loss of access to the original DPAPI key storage.
  5. Recover using the approved secure recovery mechanism.
  6. Start the restored application.
  7. Authenticate and retrieve restored documents.
  8. Compare hashes, profile fields, versions, mappings and provenance.
  9. Verify restored sessions and integration tokens cannot create
     unintended access.

Usage:
    python recovery_drill.py --i-understand-this-is-synthetic [--keep]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "src" / "app"
BACKEND = APP / "backend"
PYTHON = BACKEND / ".venv" / "Scripts" / "python.exe"
LAUNCHER = APP / "packaging" / "launcher.py"
FIXTURES = REPO / "src" / "feasibility" / "fixtures"
FIXTURE_IMAGE = FIXTURES / "identity-synthetic" / "01_passport_clean.png"
FIXTURE_FORM = FIXTURES / "pdf-synthetic" / "acroform_synthetic.pdf"

SCRATCH = Path(os.environ.get("SCANER_DRILL_ROOT")
               or (Path(os.environ["TEMP"]) / "scaner-rec03-drill"))
SOURCE_DIR = SCRATCH / "source-workspace"
RESTORE_DIR = SCRATCH / "restored-workspace"
BACKUP_DIR = SCRATCH / "backups"          # outside the vault it protects
ARCHIVE = BACKUP_DIR / "drill.scanerbak"

SOURCE_PORT = 8771
RESTORE_PORT = 8772

RECOVERY_PASSPHRASE = "rec03-drill-recovery-passphrase"
DB_KEY = "rec03-drill-sqlcipher-key"
ADMIN_USERNAME = "drill-admin"
ADMIN_PASSWORD = "DrillSynthetic!2026"

results: list[tuple[str, bool, str]] = []


class DrillError(RuntimeError):
    pass


def step(title):
    def wrap(fn):
        def run(*a, **kw):
            started = time.time()
            try:
                detail = fn(*a, **kw) or ""
                ok = True
            except Exception as exc:                     # noqa: BLE001
                detail = f"{type(exc).__name__}: {exc}"
                ok = False
            results.append((title, ok, detail))
            print(f"{'PASS' if ok else 'FAIL'}  {title}  "
                  f"({time.time() - started:.1f}s) {detail}")
            if not ok:
                raise SystemExit(_summary())
            return detail
        return run
    return wrap


def _summary() -> int:
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/9 drill steps passed ({len(results)} attempted)")
    return 0 if passed == 9 and len(results) == 9 else 1


# --- a tiny HTTP client, cookie + CSRF aware -------------------------------

class Client:
    def __init__(self, port: int):
        self.base = f"http://127.0.0.1:{port}"
        self.cookies: dict[str, str] = {}
        self.csrf = ""

    def call(self, method, path, *, body=None, raw=None, headers=None,
             expect=(200, 201, 202)):
        url = self.base + path
        data = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(url, data=data, method=method)
        if raw is not None:
            req.add_header("content-type", "application/octet-stream")
        elif body is not None:
            req.add_header("content-type", "application/json")
        if self.cookies:
            req.add_header("cookie", "; ".join(
                f"{k}={v}" for k, v in self.cookies.items()))
        if self.csrf and method != "GET":
            req.add_header("x-csrf-token", self.csrf)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                payload, status = response.read(), response.status
                for raw_cookie in response.headers.get_all("set-cookie") or []:
                    name, _, rest = raw_cookie.partition("=")
                    self.cookies[name.strip()] = rest.split(";")[0]
        except urllib.error.HTTPError as err:
            payload, status = err.read(), err.code
        if status not in expect:
            raise DrillError(f"{method} {path} -> {status}: "
                             f"{payload[:400].decode('utf-8', 'replace')}")
        if payload[:4] in (b"%PDF", b"\x89PNG"):
            return {"_bytes": payload}
        try:
            return json.loads(payload)
        except ValueError:
            return {"_bytes": payload}

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, **kw):
        return self.call("POST", path, **kw)

    def download(self, path) -> bytes:
        got = self.call("GET", path)
        if "_bytes" not in got:
            raise DrillError(f"{path} returned no bytes")
        return got["_bytes"]

    def login(self, username=ADMIN_USERNAME, password=ADMIN_PASSWORD):
        out = self.post("/api/v1/auth/login",
                        body={"username": username, "password": password})
        self.csrf = out.get("csrf_token", "") or self.cookies.get(
            "scaner_csrf", "")
        return out


# --- server control ---------------------------------------------------------

def server_env(data_dir: Path, port: int, *, dpapi: bool) -> dict:
    env = dict(os.environ)
    env["SCANER_DATA_DIR"] = str(data_dir)
    env["SCANER_PORT"] = str(port)
    env["SCANER_DB_KEY"] = DB_KEY
    env.pop("SCANER_MASTER_KEY_B64", None)
    if not dpapi:
        # No DPAPI file and no environment key: the process must fail closed
        # rather than mint a fresh key over restored ciphertext.
        env.pop("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", None)
    return env


def launcher(command: str, env: dict, *, extra=()) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(PYTHON), str(LAUNCHER), command, "--allow-no-frontend", *extra],
        env=env, capture_output=True, text=True, timeout=180, cwd=str(APP))


def wait_healthy(port: int, timeout: float = 45) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/v1/health", timeout=3) as r:
                if r.status == 200:
                    return True
        except Exception:                                 # noqa: BLE001
            time.sleep(0.5)
    return False


def migrate(data_dir: Path, env: dict) -> None:
    out = subprocess.run([str(PYTHON), "-m", "alembic", "upgrade", "head"],
                         env=env, capture_output=True, text=True,
                         timeout=300, cwd=str(BACKEND))
    if out.returncode != 0:
        raise DrillError(f"alembic upgrade failed:\n{out.stdout}\n{out.stderr}")


# --- the drill ---------------------------------------------------------------

state: dict = {}


def _template_by_id(api: "Client", template_id: str) -> dict:
    """Select a template by its EXACT id.

    There is no GET /forms/templates/{id}; taking the first row of the list
    would be the very anti-pattern REC-03 section 10 forbids, so the row is
    filtered on its own id and anything but one match is an error.
    """
    rows = api.get("/api/v1/forms/templates").get("templates") or []
    matches = [t for t in rows if t.get("id") == template_id]
    if len(matches) != 1:
        raise DrillError(f"expected exactly 1 template {template_id}, "
                         f"found {len(matches)}")
    return matches[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--i-understand-this-is-synthetic", action="store_true",
                        dest="synthetic")
    parser.add_argument("--keep", action="store_true",
                        help="leave the drill directories in place")
    args = parser.parse_args()
    if not args.synthetic:
        print("REFUSED: this drill creates, encrypts, backs up and restores\n"
              "         whole workspaces. Re-run with "
              "--i-understand-this-is-synthetic.\n"
              "         It must never be pointed at real records.")
        return 2
    for required in (PYTHON, LAUNCHER, FIXTURE_IMAGE, FIXTURE_FORM):
        if not required.exists():
            print(f"missing prerequisite: {required}")
            return 2

    print(f"SCANER REC-03 recovery drill\nscratch: {SCRATCH}\n")
    if SCRATCH.exists():
        shutil.rmtree(SCRATCH)
    for folder in (SOURCE_DIR, RESTORE_DIR, BACKUP_DIR):
        folder.mkdir(parents=True, exist_ok=True)

    source_env = server_env(SOURCE_DIR, SOURCE_PORT, dpapi=True)
    try:
        step_1_populate(source_env)
        step_2_backup(source_env)
        step_3_restore()
        step_4_lose_dpapi()
        step_5_recover()
        step_6_start_restored()
        step_7_authenticate_and_retrieve()
        step_8_compare()
        step_9_no_unintended_access()
    finally:
        for env, port in ((source_env, SOURCE_PORT),
                          (server_env(RESTORE_DIR, RESTORE_PORT, dpapi=True),
                           RESTORE_PORT)):
            try:
                launcher("stop", env)
            except Exception:                             # noqa: BLE001
                pass
        if not args.keep and SCRATCH.exists():
            shutil.rmtree(SCRATCH, ignore_errors=True)
    return _summary()


@step("1. populated synthetic ENCRYPTED workspace")
def step_1_populate(env):
    from_scratch = dict(env)
    migrate(SOURCE_DIR, from_scratch)

    # Provision the master key through DPAPI, so step 4 has something real
    # to take away.
    provision = subprocess.run(
        [str(PYTHON), "-c",
         "from scaner.core import crypto;"
         "k=crypto.OSKeystoreProvider().master_key(create=True);"
         "print(len(k))"],
        env=from_scratch, capture_output=True, text=True, cwd=str(BACKEND))
    if provision.returncode != 0 or provision.stdout.strip() != "32":
        raise DrillError(f"DPAPI provisioning failed: {provision.stderr}")
    key_file = SOURCE_DIR / "master-key.dpapi"
    if not key_file.exists():
        raise DrillError("no DPAPI key file was written")

    started = launcher("start", from_scratch)
    if not wait_healthy(SOURCE_PORT):
        raise DrillError(f"source server did not start:\n{started.stdout}")

    api = Client(SOURCE_PORT)
    if api.get("/api/v1/auth/setup-status")["needs_setup"]:
        api.post("/api/v1/auth/setup", body={
            "username": ADMIN_USERNAME, "display_name": "Drill Admin",
            "password": ADMIN_PASSWORD,
            "workspace_name": "REC-03 Recovery Drill (synthetic)"})
    api.login()

    image = FIXTURE_IMAGE.read_bytes()
    doc = api.call(
        "POST", "/api/v1/documents?filename=passport.png&title=Drill%20passport",
        raw=image)
    state["document_id"] = doc["id"]
    versions = api.get(f"/api/v1/documents/{doc['id']}/versions")["versions"]
    state["source_versions"] = [
        {"id": v["id"], "version_no": v["version_no"], "sha256": v["sha256"],
         "operation": v["operation"]} for v in versions]
    state["source_bytes_sha"] = hashlib.sha256(image).hexdigest()

    form = api.call("POST",
                    "/api/v1/documents?filename=form.pdf&title=Drill%20form",
                    raw=FIXTURE_FORM.read_bytes())
    state["form_id"] = form["id"]

    profile = api.post("/api/v1/profiles", body={
        "display_name": "Drill Subject",
        "fields": {"full_name": "ARIF CHOWDHURY",
                   "nationality": "BGD"}})
    state["profile_id"] = profile["id"]
    state["source_profile"] = api.get(f"/api/v1/profiles/{profile['id']}")
    if not state["source_profile"].get("fields"):
        raise DrillError("the drill profile has no fields to compare")

    template = api.post("/api/v1/forms/templates", body={
        "name": "Drill template",
        "mappings": [{"target": "full_name", "source_key": "full_name"}]})
    state["template_id"] = template["id"]
    state["source_template"] = _template_by_id(api, template["id"])

    token = api.post("/api/v1/integration/token", body={
        "client": "browser_extension", "scopes": ["autofill:discover"]})
    state["source_token"] = token.get("token", "")
    if not state["source_token"]:
        raise DrillError("no integration token was issued")
    # Keep the pre-backup session cookies for the step 9 replay check.
    state["source_cookies"] = dict(api.cookies)

    return (f"workspace populated: 2 documents, 1 profile, 1 template, "
            f"1 integration token; sqlcipher key from env, master key in "
            f"{key_file.name}")


@step("2. generate a backup (destination outside the vault)")
def step_2_backup(env):
    api = Client(SOURCE_PORT)
    api.login()
    out = api.post("/api/v1/admin/backup/archive", body={
        "destination": str(ARCHIVE),
        "passphrase": RECOVERY_PASSPHRASE})
    if not ARCHIVE.exists():
        raise DrillError("no archive file was written")
    state["backup"] = out
    verify = api.post("/api/v1/admin/backup/verify", body={
        "archive": str(ARCHIVE), "passphrase": RECOVERY_PASSPHRASE})
    if not verify.get("verified"):
        raise DrillError(f"the fresh backup does not verify: {verify}")
    state["verify_report"] = verify
    launcher("stop", env)
    return (f"archive={ARCHIVE.name} bytes={ARCHIVE.stat().st_size} "
            f"entries={out.get('entries', verify.get('entries'))} "
            f"verified={verify.get('verified')} "
            f"complete={verify.get('complete')}")


@step("3. restore into a fresh isolated data directory")
def step_3_restore():
    sys.path.insert(0, str(BACKEND / "src"))
    os.environ["SCANER_DATA_DIR"] = str(SOURCE_DIR)
    from scaner.modules.admin import backup as backup_mod

    preview = backup_mod.restore_backup(
        ARCHIVE, target_dir=RESTORE_DIR, passphrase=RECOVERY_PASSPHRASE,
        active_data_dir=SOURCE_DIR, confirm=False)
    if preview.get("restored"):
        raise DrillError("preview wrote data; it must not")
    if any(RESTORE_DIR.iterdir()):
        raise DrillError("preview left files in the target directory")

    # The active workspace must be refused as a target.
    try:
        backup_mod.restore_backup(
            ARCHIVE, target_dir=SOURCE_DIR, passphrase=RECOVERY_PASSPHRASE,
            active_data_dir=SOURCE_DIR, confirm=True)
    except backup_mod.BackupError as exc:
        if exc.code != "restore.target_is_active_workspace":
            raise DrillError(f"wrong refusal for the active workspace: {exc}")
    else:
        raise DrillError("the ACTIVE WORKSPACE was accepted as a restore "
                         "target")

    done = backup_mod.restore_backup(
        ARCHIVE, target_dir=RESTORE_DIR, passphrase=RECOVERY_PASSPHRASE,
        active_data_dir=SOURCE_DIR, confirm=True)
    if not done.get("restored"):
        raise DrillError(f"restore reported failure: {done}")
    state["restore"] = done
    return (f"preview wrote nothing; active workspace refused; "
            f"entries_restored={done['entries_restored']} "
            f"db_restored={done['database_restored']}")


@step("4. simulate loss of the original DPAPI key storage")
def step_4_lose_dpapi():
    import zipfile

    # The archive must not carry the DPAPI-protected key file: an archive that
    # contains its own key storage is an unprotected archive.
    with zipfile.ZipFile(ARCHIVE) as archive:
        smuggled = [n for n in archive.namelist()
                    if "master-key" in n or n.endswith(".dpapi")]
    if smuggled:
        raise DrillError(f"the archive carries key storage: {smuggled}")

    # Take the original away for real: the restored copy never had one, and
    # the source workspace's key file is now gone as it would be after a
    # profile loss or a machine change.
    removed = []
    for path in (SOURCE_DIR / "master-key.dpapi",
                 RESTORE_DIR / "master-key.dpapi"):
        if path.exists():
            path.unlink()
            removed.append(str(path.relative_to(SCRATCH)))
    if (SOURCE_DIR / "master-key.dpapi").exists() or \
            (RESTORE_DIR / "master-key.dpapi").exists():
        raise DrillError("a DPAPI key file survived the simulated loss")

    env = server_env(RESTORE_DIR, RESTORE_PORT, dpapi=False)
    env.pop("SCANER_DB_KEY", None)
    probe = subprocess.run(
        [str(PYTHON), "-c",
         "from scaner.core import config, crypto\n"
         "config.settings.reload()\n"
         "try:\n"
         "    crypto.resolve_master_key(config.settings, allow_create=False)\n"
         "    print('KEY-OBTAINED')\n"
         "except Exception as exc:\n"
         "    print('FAIL-CLOSED:', type(exc).__name__)\n"],
        env=env, capture_output=True, text=True, cwd=str(BACKEND))
    if "FAIL-CLOSED" not in probe.stdout:
        raise DrillError(
            "with no DPAPI file and no environment key the process did not "
            f"fail closed: {probe.stdout!r} {probe.stderr[-300:]!r}")
    state["fail_closed"] = probe.stdout.strip()
    return (f"archive carries no key storage; DPAPI key files deleted "
            f"({removed}); key resolution {probe.stdout.strip()}")


@step("5. recover using the approved secure recovery mechanism")
def step_5_recover():
    from scaner.modules.admin import backup as backup_mod

    try:
        backup_mod.recover_keys(ARCHIVE, "wrong-passphrase-entirely")
    except backup_mod.BackupError:
        pass
    else:
        raise DrillError("an incorrect recovery passphrase was accepted")

    keys = backup_mod.recover_keys(ARCHIVE, RECOVERY_PASSPHRASE)
    master = keys.get("master_key")
    db_key = keys.get("db_key")
    if not master or len(master) != 32:
        raise DrillError("no usable master key came out of recovery")
    if db_key != DB_KEY:
        raise DrillError("the recovered database key does not match")
    state["recovered_master_b64"] = base64.b64encode(master).decode()
    state["recovered_db_key"] = db_key
    return ("wrong passphrase refused; master key (32 bytes) and database "
            "key recovered from the archive, independent of DPAPI")


@step("6. start the restored application")
def step_6_start_restored():
    env = server_env(RESTORE_DIR, RESTORE_PORT, dpapi=True)
    env["SCANER_MASTER_KEY_B64"] = state["recovered_master_b64"]
    env["SCANER_DB_KEY"] = state["recovered_db_key"]
    state["restored_env"] = env
    started = launcher("start", env)
    if not wait_healthy(RESTORE_PORT):
        log = (RESTORE_DIR / "logs" / "server.log")
        tail = log.read_text(errors="replace")[-1200:] if log.exists() else ""
        raise DrillError(f"restored server did not start:\n"
                         f"{started.stdout}\n{tail}")
    return f"restored application healthy on port {RESTORE_PORT} using " \
           f"recovered keys only"


@step("7. authenticate and retrieve restored documents")
def step_7_authenticate_and_retrieve():
    api = Client(RESTORE_PORT)
    api.login()
    state["restored_api"] = api
    docs = api.get("/api/v1/documents")
    ids = {d["id"] for d in (docs.get("documents") or docs.get("items") or [])}
    for needed in (state["document_id"], state["form_id"]):
        if needed not in ids:
            raise DrillError(f"document {needed} is missing after restore")
    data = api.download(
        f"/api/v1/documents/{state['document_id']}/preview"
        f"?version_id={state['source_versions'][0]['id']}")
    state["restored_bytes_sha"] = hashlib.sha256(data).hexdigest()
    return (f"authenticated against the restored workspace; "
            f"{len(ids)} documents listed; original version bytes retrieved")


@step("8. compare hashes, fields, versions, mappings and provenance")
def step_8_compare():
    api = state["restored_api"]
    if state["restored_bytes_sha"] != state["source_bytes_sha"]:
        raise DrillError("restored document bytes differ from the original")

    versions = api.get(
        f"/api/v1/documents/{state['document_id']}/versions")["versions"]
    got = [{"id": v["id"], "version_no": v["version_no"],
            "sha256": v["sha256"], "operation": v["operation"]}
           for v in versions]
    if got != state["source_versions"]:
        raise DrillError(f"version records differ:\n{got}\n"
                         f"{state['source_versions']}")

    integrity = api.get(f"/api/v1/documents/{state['document_id']}/integrity")
    if not integrity.get("all_match"):
        raise DrillError(f"restored integrity check failed: {integrity}")

    profile = api.get(f"/api/v1/profiles/{state['profile_id']}")
    before = state["source_profile"]
    for key in ("id", "display_name", "status", "version"):
        if profile.get(key) != before.get(key):
            raise DrillError(f"profile field {key} differs after restore")
    fields_before = {f["field_key"]: f.get("value")
                     for f in (before.get("fields") or [])}
    fields_after = {f["field_key"]: f.get("value")
                    for f in (profile.get("fields") or [])}
    if fields_before != fields_after:
        raise DrillError(f"profile fields differ: {fields_before} != "
                         f"{fields_after}")

    template = _template_by_id(api, state["template_id"])
    if template.get("id") != state["template_id"]:
        raise DrillError("the form template (mappings) did not survive")
    if (template.get("mappings") or []) != (
            state["source_template"].get("mappings") or []):
        raise DrillError("form mappings differ after restore")

    events = api.get("/api/v1/system/audit")["events"]
    document_events = [e for e in events
                       if e.get("object_id") == state["document_id"]]
    if not document_events:
        raise DrillError(
            f"no audit provenance for the restored document survived "
            f"({len(events)} records restored in total)")

    return (f"bytes identical; {len(got)} version records identical; "
            f"integrity all_match; profile fields {len(fields_after)} "
            f"identical; mappings identical; {len(events)} audit records "
            f"restored, {len(document_events)} of them provenance for the "
            f"compared document")


@step("9. restored sessions and tokens grant no unintended access")
def step_9_no_unintended_access():
    revoked = (state["restore"].get("credentials_revoked") or {})
    if not revoked.get("applied"):
        raise DrillError(f"the restore did not revoke credentials: {revoked}")
    state["revoked"] = revoked

    # No session at all.
    anonymous = Client(RESTORE_PORT)
    anonymous.call("GET", "/api/v1/documents", expect=(401, 403))

    # A session cookie captured BEFORE the backup must not be usable.
    replay = Client(RESTORE_PORT)
    replay.cookies = dict(state["source_cookies"])
    if not replay.cookies:
        raise DrillError("no pre-backup session cookie was captured, so the "
                         "replay check would prove nothing")
    stale = replay.call("GET", "/api/v1/documents", expect=(401, 403))

    # An integration token issued in the SOURCE workspace must not
    # authenticate against the restored one.
    token_probe = Client(RESTORE_PORT)
    token_use = token_probe.call(
        "GET", "/api/v1/integration/profiles",
        headers={"authorization": f"Bearer {state['source_token']}"},
        expect=(401, 403, 200))
    if token_use.get("profiles") is not None:
        raise DrillError(
            "an integration token issued before the backup authenticated "
            "against the restored workspace and returned profile data")

    return (f"anonymous refused; pre-backup session refused "
            f"({stale.get('code')}); pre-backup integration token refused "
            f"({token_use.get('code')}); rows cleared on restore: "
            f"{revoked['deleted']}")


if __name__ == "__main__":
    raise SystemExit(main())
