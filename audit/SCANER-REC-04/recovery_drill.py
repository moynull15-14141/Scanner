"""SCANER-REC-04 - Windows backup and recovery drill.

Carries the REC-03 section 4 drill forward with the corrections the architect
review required, and extends it to the REC-04 entry gate.

Corrected from the REC-03 drill
-------------------------------
* **Unsafe recursive cleanup.** The working directory came from the
  configurable ``SCANER_DRILL_ROOT`` and was then ``rmtree``-d twice,
  unconditionally. It is now a uniquely named directory this run creates,
  carrying an ownership marker that cleanup validates; nothing this script did
  not create is ever removed. See ``_harness.py``.
* **A token assertion that accepted HTTP 200.** Step 9 probed a pre-backup
  integration token with ``expect=(401, 403, 200)`` and then inspected the
  payload shape, so a credential that should have been rejected could return
  200 and the step would still pass as long as the body looked empty. An
  invalid old credential must return a rejection status, full stop.
* **Only three credential classes were replayed.** Sharing grants, collection
  requests and mobile pairings are bearer credentials too.
* **Integrity was never proved by decryption.** Hashes were compared with
  other recorded hashes. Step 2 now runs deep verification: every object is
  opened with the master key and its plaintext hashed against the database.
* **Recovery was an internal function call.** Step 5 now goes through the
  supported administrator-facing command, ``scaner.recovery_cli``.
* **The restored instance was handed keys through its environment.** Step 6
  now starts it with no key in the environment at all: the recovery command
  installs them into the restored directory's own DPAPI store, which is what a
  genuinely fresh machine would do.

Runs against disposable synthetic workspaces only. Nothing outside the
directory this script creates is read, written or deleted, and the ACTIVE
workspace is never a restore target.

  1. Create a populated synthetic ENCRYPTED workspace.
  2. Generate a backup.
  3. Restore into a fresh isolated data directory.
  4. Simulate loss of access to the original DPAPI key storage.
  5. Recover using the approved secure recovery mechanism.
  6. Start the restored application.
  7. Authenticate and retrieve restored documents.
  8. Compare hashes, profile fields, versions, mappings and provenance.
  9. Verify restored sessions, integration tokens, sharing tokens,
     collection tokens, pairing tokens and pending authorizations cannot
     create unintended access.
 10. Verify an incomplete or corrupted archive cannot be confirmed for
     restore, and that the manifest discloses no sensitive metadata.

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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _harness  # noqa: E402

#: Filled in by main() with a directory this run creates. Never read from a
#: configurable variable and then deleted -- that was the REC-03 defect.
SCRATCH: Path | None = None
SOURCE_DIR: Path | None = None
RESTORE_DIR: Path | None = None
FRESH_DIR: Path | None = None
BACKUP_DIR: Path | None = None
ARCHIVE: Path | None = None

SOURCE_PORT = 8771
RESTORE_PORT = 8772

RECOVERY_PASSPHRASE = "rec04-drill-recovery-passphrase"
DB_KEY = "rec04-drill-sqlcipher-key"
ADMIN_USERNAME = "drill-admin"
ADMIN_PASSWORD = "DrillSynthetic!2026"
TOTAL_STEPS = 10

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
    print(f"\n{passed}/{TOTAL_STEPS} drill steps passed "
          f"({len(results)} attempted)")
    return 0 if passed == TOTAL_STEPS and len(results) == TOTAL_STEPS else 1


# --- a tiny HTTP client, cookie + CSRF aware -------------------------------

class Client:
    def __init__(self, port: int):
        # Loopback only, checked rather than assumed.
        self.base = _harness.require_loopback(f"http://127.0.0.1:{port}")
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
                    _harness.require_loopback(f"http://127.0.0.1:{port}")
                    + "/api/v1/health", timeout=3) as r:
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

    # The drill opens SQLCipher databases in-process, so it must run on the
    # backend virtual environment's interpreter. Checked here rather than
    # left to surface mid-drill as "No module named 'sqlcipher3'", which
    # reads like a product defect and is not one.
    try:
        import sqlcipher3                                   # noqa: F401
    except ImportError:
        print(f"REFUSED: run this on the backend interpreter, which has "
              f"sqlcipher3:\n         {PYTHON} {Path(__file__).name} "
              f"--i-understand-this-is-synthetic")
        return 2

    # A directory this run CREATES, with a unique name and an ownership
    # marker. REC-03 took a configurable path and rmtree-d it unconditionally.
    global SCRATCH, SOURCE_DIR, RESTORE_DIR, FRESH_DIR, BACKUP_DIR, ARCHIVE
    SCRATCH = _harness.make_scratch("drill")
    SOURCE_DIR = SCRATCH / "source-workspace"
    RESTORE_DIR = SCRATCH / "restored-workspace"
    FRESH_DIR = SCRATCH / "fresh-machine"      # no original workspace, no key
    BACKUP_DIR = SCRATCH / "backups"           # outside the vault it protects
    ARCHIVE = BACKUP_DIR / "drill.scanerbak"

    print(f"SCANER REC-04 recovery drill\nscratch: {SCRATCH}\n")
    for folder in (SOURCE_DIR, RESTORE_DIR, FRESH_DIR, BACKUP_DIR):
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
        step_10_bad_archives_cannot_be_confirmed()
    finally:
        for env, port in ((source_env, SOURCE_PORT),
                          (server_env(FRESH_DIR, RESTORE_PORT, dpapi=True),
                           RESTORE_PORT)):
            try:
                launcher("stop", env)
            except Exception:                             # noqa: BLE001
                pass
        try:
            print(f"cleanup: {_harness.cleanup_scratch(SCRATCH, keep=args.keep)}")
        except _harness.UnsafePath as exc:
            print(f"cleanup REFUSED (nothing removed): {exc}")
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

    # Every class of bearer credential, so step 9 can replay all of them.
    # REC-03 minted only an integration token, which is why sharing,
    # collection and pairing tokens survived a restore unnoticed.
    token = api.post("/api/v1/integration/token", body={
        "client": "browser_extension", "scopes": ["autofill:discover"]})
    state["source_token"] = token.get("token", "")
    if not state["source_token"]:
        raise DrillError("no integration token was issued")

    credentials = {"integration_token": bool(state["source_token"])}

    # Sharing requires an explicit confirmation step; the preview mints
    # nothing, which is itself the designed behaviour.
    share = api.post("/api/v1/admin/shares", body={
        "document_id": state["document_id"], "scope": "view",
        "expires_hours": 24, "confirmed": True})
    state["source_share_token"] = share.get("token", "")
    credentials["share_grant"] = bool(state["source_share_token"])

    collection = api.post("/api/v1/admin/collections", body={
        "title": "Drill collection", "expires_hours": 24})
    state["source_collection_token"] = collection.get("token", "")
    credentials["collection_request"] = bool(state["source_collection_token"])

    pairing = api.post("/api/v1/mobile/pairings", body={})
    state["source_pairing_token"] = pairing.get("token", "")
    credentials["mobile_pairing"] = bool(state["source_pairing_token"])

    missing = [name for name, present in credentials.items() if not present]
    if missing:
        raise DrillError(
            f"these credential classes could not be minted, so step 9 "
            f"would not actually test them: {missing}")

    # Keep the pre-backup session cookies for the step 9 replay check.
    state["source_cookies"] = dict(api.cookies)

    return (f"workspace populated: 2 documents, 1 profile, 1 template; "
            f"credentials minted: {', '.join(sorted(credentials))}; "
            f"sqlcipher key from env, master key in {key_file.name}")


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

    # Deep: open every archived object with the master key and hash the
    # plaintext against the authoritative database record. REC-03 compared one
    # recorded hash with another and never decrypted anything.
    verify = api.post("/api/v1/admin/backup/verify", body={
        "archive": str(ARCHIVE), "passphrase": RECOVERY_PASSPHRASE,
        "deep": True})
    if not verify.get("verified"):
        raise DrillError(f"the fresh backup does not verify: "
                         f"{verify.get('problems')}")
    if not verify.get("complete"):
        raise DrillError(f"the fresh backup is incomplete: "
                         f"{verify.get('incomplete_entries')}")
    if verify.get("deep_verified") is not True:
        raise DrillError(
            f"objects did not decrypt to the recorded plaintext: "
            f"{verify.get('decrypt_failures')}")
    if not verify.get("objects_decrypted"):
        raise DrillError("deep verification decrypted nothing, so it proved "
                         "nothing")

    # The cleartext manifest must disclose no filename, plaintext hash or
    # document identifier to anyone holding the archive without the passphrase.
    import zipfile as _zip
    with _zip.ZipFile(ARCHIVE) as archive:
        manifest_text = archive.read("manifest.json").decode()
        listing = "\n".join(archive.namelist())
    leaked = [needle for needle in
              ("passport.png", "form.pdf", state["document_id"],
               state["form_id"], state["source_bytes_sha"])
              if needle and (needle in manifest_text or needle in listing)]
    if leaked:
        raise DrillError(
            f"the cleartext manifest or the archive's file listing discloses "
            f"sensitive metadata: {leaked}")
    state["verify_report"] = verify

    # Without the passphrase an operator learns counts, not contents.
    shallow = api.post("/api/v1/admin/backup/inspect",
                       body={"archive": str(ARCHIVE)})
    if shallow.get("contents") is not None:
        raise DrillError("inspect disclosed archive contents with no "
                         "passphrase")
    detailed = api.post("/api/v1/admin/backup/inspect",
                        body={"archive": str(ARCHIVE),
                              "passphrase": RECOVERY_PASSPHRASE})
    if not (detailed.get("contents") or {}).get("objects"):
        raise DrillError("the passphrase did not open the sealed metadata")

    launcher("stop", env)
    return (f"archive={ARCHIVE.name} bytes={ARCHIVE.stat().st_size} "
            f"entries={verify.get('entries')} verified=True complete=True "
            f"deep_verified=True objects_decrypted="
            f"{verify.get('objects_decrypted')}; manifest leaks nothing; "
            f"inspect withholds contents without the passphrase")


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
    state["isolated_restore"] = done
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


def _recovery_cli(*args, passphrase: str | None = None,
                  env: dict | None = None) -> subprocess.CompletedProcess:
    """Run the supported administrator-facing recovery command.

    The passphrase goes through an environment variable, never an argument:
    arguments are visible to every process on the machine.
    """
    call_env = dict(env or os.environ)
    if passphrase is not None:
        call_env["SCANER_RECOVERY_PASSPHRASE"] = passphrase
    return subprocess.run(
        [str(PYTHON), "-m", "scaner.recovery_cli", *args,
         "--archive", str(ARCHIVE),
         "--passphrase-env", "SCANER_RECOVERY_PASSPHRASE"],
        env=call_env, capture_output=True, text=True, timeout=300,
        cwd=str(BACKEND))


@step("5. recover through the administrator-facing operation")
def step_5_recover():
    # A fresh environment: no original workspace, no DPAPI key file, and no
    # key in the environment. This is what the owner would actually have after
    # losing the machine.
    # A new install's own empty data directory, which is NOT the directory
    # being restored into -- restoring over the configured workspace is
    # refused by design, and that refusal is asserted in step 3.
    machine_default = SCRATCH / "fresh-machine-default"
    machine_default.mkdir(parents=True, exist_ok=True)
    fresh_env = dict(os.environ)
    fresh_env["SCANER_DATA_DIR"] = str(machine_default)
    for secret in ("SCANER_DB_KEY", "SCANER_MASTER_KEY_B64",
                   "SCANER_ALLOW_PLAINTEXT_SYNTHETIC"):
        fresh_env.pop(secret, None)

    wrong = _recovery_cli("verify", passphrase="wrong-passphrase-entirely",
                          env=fresh_env)
    if wrong.returncode == 0:
        raise DrillError(
            f"an incorrect recovery passphrase was accepted: {wrong.stdout[:300]}")

    # Restore into the fresh directory using the command, not a function call.
    restored = _recovery_cli("restore", "--target-dir", str(FRESH_DIR),
                             "--confirm", passphrase=RECOVERY_PASSPHRASE,
                             env=fresh_env)
    if restored.returncode != 0:
        raise DrillError(f"recovery_cli restore failed: {restored.stdout}"
                         f"{restored.stderr[-400:]}")
    # This restore -- the one through the supported command -- is the one the
    # later steps run against, so its report is the authoritative one.
    state["restore"] = json.loads(restored.stdout)
    if not state["restore"].get("restored"):
        raise DrillError(f"the command reported no restore: {state['restore']}")

    # Install the recovered keys into the fresh directory's own DPAPI store,
    # so the application can start with NO key in its environment.
    provisioned = _recovery_cli("provision-keys", "--target-dir",
                                str(FRESH_DIR),
                                passphrase=RECOVERY_PASSPHRASE, env=fresh_env)
    if provisioned.returncode != 0:
        raise DrillError(f"recovery_cli provision-keys failed: "
                         f"{provisioned.stdout}{provisioned.stderr[-400:]}")
    report = json.loads(provisioned.stdout)
    if not report.get("master_key_installed") or \
            not report.get("database_key_installed"):
        raise DrillError(f"keys were not installed: {report}")

    # Nothing secret may appear on the command's output.
    combined = provisioned.stdout + provisioned.stderr + restored.stdout
    if DB_KEY in combined or RECOVERY_PASSPHRASE in combined:
        raise DrillError("the recovery command printed key material")

    state["fresh_env"] = fresh_env
    # Kept only to assert, in step 6, that the restored instance did NOT need
    # them in its environment.
    from scaner.modules.admin import backup as backup_mod
    keys = backup_mod.recover_keys(ARCHIVE, RECOVERY_PASSPHRASE)
    if len(keys["master_key"]) != 32 or keys["db_key"] != DB_KEY:
        raise DrillError("the recovered key material is not the original")
    state["recovered_master_b64"] = base64.b64encode(
        keys["master_key"]).decode()
    state["recovered_db_key"] = keys["db_key"]

    return (f"wrong passphrase refused (exit {wrong.returncode}); restored "
            f"and keys provisioned through `python -m scaner.recovery_cli` "
            f"into a fresh directory with no original workspace and no DPAPI "
            f"profile; key files {report['key_files']}; no key material in "
            f"the command output")


@step("6. start the restored application with no key in its environment")
def step_6_start_restored():
    # The fresh directory, recovered and key-provisioned in step 5. No
    # SCANER_DB_KEY, no SCANER_MASTER_KEY_B64, no synthetic fallback: the keys
    # come out of the DPAPI store the recovery command wrote.
    env = dict(state["fresh_env"])
    env["SCANER_DATA_DIR"] = str(FRESH_DIR)   # point the app at the restore
    env["SCANER_PORT"] = str(RESTORE_PORT)
    for secret in ("SCANER_DB_KEY", "SCANER_MASTER_KEY_B64",
                   "SCANER_ALLOW_PLAINTEXT_SYNTHETIC"):
        env.pop(secret, None)
    leftovers = [k for k in ("SCANER_DB_KEY", "SCANER_MASTER_KEY_B64")
                 if k in env]
    if leftovers:
        raise DrillError(f"a key was still in the environment: {leftovers}")

    state["restored_env"] = env
    state["restored_dir"] = FRESH_DIR
    started = launcher("start", env)
    if not wait_healthy(RESTORE_PORT):
        log = (FRESH_DIR / "logs" / "server.log")
        tail = log.read_text(errors="replace")[-1500:] if log.exists() else ""
        raise DrillError(f"restored server did not start:\n"
                         f"{started.stdout}\n{tail}")
    return (f"restored application healthy on port {RESTORE_PORT} with no key "
            f"in its environment: both keys came from the DPAPI store the "
            f"recovery command installed")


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


@step("9. no restored credential of any class grants access")
def step_9_no_unintended_access():
    """Every pre-backup credential must be REJECTED by status code.

    REC-03 probed the integration token with ``expect=(401, 403, 200)`` and
    then judged the result by the shape of the payload, so a credential that
    should have been refused could answer 200 and the step still passed
    provided the body looked empty. A rejection is a rejection status; an
    invalid old credential returning 200 is a failure however little it
    returns. Nothing here accepts 200.
    """
    revoked = (state["restore"].get("credentials_revoked") or {})
    if not revoked.get("applied"):
        raise DrillError(f"the restore did not revoke credentials: {revoked}")
    state["revoked"] = revoked

    refusals: dict[str, int] = {}

    def refuse(label: str, path: str, *, headers=None, cookies=None,
               method: str = "GET"):
        """Call with a stale credential and REQUIRE a rejection status."""
        probe = Client(RESTORE_PORT)
        if cookies:
            probe.cookies = dict(cookies)
        try:
            probe.call(method, path, headers=headers, expect=(401, 403, 404))
        except DrillError as exc:
            # Client.call raises when the status is outside `expect`; a 200
            # lands here and must stay a failure.
            raise DrillError(f"{label}: {exc}") from None
        refusals[label] = 1

    # 1. No credential at all.
    refuse("anonymous", "/api/v1/documents")

    # 2. A session cookie captured BEFORE the backup.
    if not state.get("source_cookies"):
        raise DrillError("no pre-backup session cookie was captured, so the "
                         "replay check would prove nothing")
    refuse("pre_backup_session", "/api/v1/documents",
           cookies=state["source_cookies"])

    # 3. An integration token issued in the SOURCE workspace.
    refuse("pre_backup_integration_token", "/api/v1/integration/profiles",
           headers={"authorization": f"Bearer {state['source_token']}"})

    # 4. A sharing link minted before the backup.
    refuse("pre_backup_share_grant",
           f"/api/v1/admin/shared/{state['source_share_token']}")

    # 5. A collection link minted before the backup. Upload is a POST, so the
    #    token is exercised the way a holder would actually use it.
    refuse("pre_backup_collection_request",
           f"/api/v1/admin/collections/upload/"
           f"{state['source_collection_token']}", method="POST")

    # 6. A phone pairing minted before the backup.
    refuse("pre_backup_mobile_pairing", "/api/v1/mobile/incoming",
           headers={"x-scaner-pairing": state["source_pairing_token"]})

    expected = {"sessions", "integration_tokens", "pending_fills",
                "share_grants", "collection_requests", "mobile_pairings"}
    reported = set(revoked.get("deleted") or {})
    if reported != expected:
        raise DrillError(
            f"the restore did not account for every credential table: "
            f"missing {sorted(expected - reported)}, "
            f"unexpected {sorted(reported - expected)}")

    return (f"{len(refusals)} credential classes all refused by status code "
            f"({', '.join(sorted(refusals))}); no probe was allowed to pass "
            f"with 200; rows cleared on restore: {revoked['deleted']}")


@step("10. an incomplete or corrupted archive cannot be confirmed")
def step_10_bad_archives_cannot_be_confirmed():
    """Verification is not the gate; confirmation is.

    A successful manifest check alone is not a successful restore, and an
    archive that is internally perfect but missing objects must not be
    confirmable either.
    """
    import shutil as _shutil
    import zipfile as _zip

    from scaner.modules.admin import backup as backup_mod

    findings: list[str] = []

    # --- corrupted: one object's bytes altered -------------------------
    corrupt = BACKUP_DIR / "corrupted.scanerbak"
    rebuilt_members = []
    with _zip.ZipFile(ARCHIVE) as src, _zip.ZipFile(corrupt, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename.startswith("vault/") and not rebuilt_members:
                data = bytes(bytearray(data)[:-1]) + b"\x00"
                rebuilt_members.append(info.filename)
            dst.writestr(info.filename, data)
    if not rebuilt_members:
        raise DrillError("the archive held no vault object to corrupt")

    report = backup_mod.verify_backup(corrupt, passphrase=RECOVERY_PASSPHRASE)
    if report["verified"]:
        raise DrillError("a corrupted archive verified")
    findings.append(f"corrupted archive rejected "
                    f"({report['problems'][0]['kind']})")

    target = SCRATCH / "refused-corrupt"
    try:
        backup_mod.restore_backup(
            corrupt, target_dir=target, passphrase=RECOVERY_PASSPHRASE,
            active_data_dir=SOURCE_DIR, confirm=True)
    except backup_mod.BackupError as exc:
        if exc.code != "restore.verification_failed":
            raise DrillError(f"wrong refusal for a corrupted archive: "
                             f"{exc.code}") from None
    else:
        raise DrillError("a corrupted archive was CONFIRMED for restore")
    if target.exists() and any(target.iterdir()):
        raise DrillError("the refused restore wrote data anyway")
    findings.append("corrupted archive refused at confirmation, nothing written")

    # --- truncated: not a readable archive at all ----------------------
    truncated = BACKUP_DIR / "truncated.scanerbak"
    raw = ARCHIVE.read_bytes()
    truncated.write_bytes(raw[:len(raw) // 2])
    try:
        backup_mod.verify_backup(truncated, passphrase=RECOVERY_PASSPHRASE)
    except backup_mod.BackupError as exc:
        findings.append(f"truncated archive rejected ({exc.code})")
    else:
        raise DrillError("a truncated archive verified")

    # --- incomplete: intact, but an object is absent -------------------
    incomplete = BACKUP_DIR / "incomplete.scanerbak"
    with _zip.ZipFile(ARCHIVE) as src, _zip.ZipFile(incomplete, "w") as dst:
        dropped = None
        for info in src.infolist():
            if info.filename.startswith("vault/") and dropped is None:
                dropped = info.filename
                continue
            dst.writestr(info.filename, src.read(info.filename))
    report = backup_mod.verify_backup(incomplete,
                                      passphrase=RECOVERY_PASSPHRASE)
    if report["verified"]:
        raise DrillError("an archive missing an object it lists verified")
    findings.append(f"archive missing a listed object rejected "
                    f"({report['problems'][0]['kind']})")

    _shutil.rmtree(target, ignore_errors=True)
    return "; ".join(findings)


if __name__ == "__main__":
    raise SystemExit(main())
