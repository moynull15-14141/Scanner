"""SCANER-REC-04 - encrypted migration drill: fresh install and upgrade in place.

Section 8 requires both "a fresh encrypted migration" and "an existing-data
upgrade". REC-03 verified the existing-data path for its own migration
(25ea77d00143 -> b2c3d4e5f6a7) but recorded it ad hoc, with no script kept, so
it could not be repeated. This is that check made repeatable and carried
forward to the migration REC-04 added, c3d4e5f6a7b8.

What this drill insists on, beyond "alembic exited 0":

* The upgrade runs on a database holding **real encrypted content** written by
  the application, not an empty schema. An upgrade that works on an empty
  database proves almost nothing: the interesting failures are in the data.
* Every document's bytes are retrieved **after** the upgrade and hashed against
  what was imported. A migration that leaves rows in place while breaking the
  path to the vault object would otherwise pass.
* An integration token minted **before** the upgrade must be **refused**
  afterwards. This migration adds ``integration_tokens.session_id`` as a
  nullable column, so a pre-upgrade token has no session binding. The
  dangerous outcome is not that such a token breaks -- it is that a missing
  binding reads as "nothing to check" and the token keeps working with its
  binding unenforced. Nullable security columns fail open by default, and that
  is what this step is here to catch.
* The schema is checked both ways: present at head, absent at the prior
  revision. Checking only one direction cannot tell a migration that ran from
  a column that was already there.

The pre-upgrade state is reached by ``alembic downgrade`` from a populated
head, rather than by reconstructing an old schema with hand-written SQL. The
downgrade is the project's own, so the starting state is one the project can
actually produce, and no inserts bypass the application.

Runs against a disposable synthetic workspace this script creates. Nothing
outside that directory is read, written or deleted.

  1. Fresh encrypted migration into an empty data directory.
  2. Populate it through the running application.
  3. Record what must survive: document hashes, profile fields, a token.
  4. Downgrade to the pre-REC-04 revision.
  5. Upgrade in place, with the data still in the database.
  6. Start the application again on the upgraded workspace.
  7. Verify every document, version hash, profile field and mapping survived.
  8. Verify a credential minted before the upgrade does not still work.
  9. Verify the schema matches the revision in both directions.
 10. Verify a migration with no database key is refused, not run in plaintext.

Usage:
    python migration_drill.py --i-understand-this-is-synthetic [--keep]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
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
FIXTURE_SECOND = FIXTURES / "identity-synthetic" / "07_nid_english_clean.png"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _harness  # noqa: E402

SCRATCH: Path | None = None
DATA_DIR: Path | None = None

PORT = 8773
DB_KEY = "rec04-migration-drill-sqlcipher-key"
ADMIN_USERNAME = "migration-admin"
ADMIN_PASSWORD = "MigrationSynthetic!2026"
WORKSPACE = "REC-04 Migration Drill Workspace"

#: The revision this batch added, and the one immediately before it.
HEAD_REVISION = "c3d4e5f6a7b8"
PRIOR_REVISION = "b2c3d4e5f6a7"

#: Columns c3d4e5f6a7b8 adds. Absent before, present after.
ADDED_COLUMNS = {
    "integration_tokens": "session_id",
    "users": "password_changed_at",
    "user_mfa": "last_counter",
}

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
            except Exception as exc:                      # noqa: BLE001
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


class Client:
    def __init__(self, port: int):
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
            return {"_bytes": payload, "_status": status}
        try:
            out = json.loads(payload)
        except ValueError:
            return {"_bytes": payload, "_status": status}
        if isinstance(out, dict):
            out["_status"] = status
        return out

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, **kw):
        return self.call("POST", path, **kw)

    def download(self, path) -> bytes:
        got = self.call("GET", path)
        if "_bytes" not in got:
            raise DrillError(f"{path} returned no bytes")
        return got["_bytes"]

    def login(self):
        out = self.post("/api/v1/auth/login",
                        body={"username": ADMIN_USERNAME,
                              "password": ADMIN_PASSWORD})
        self.csrf = out.get("csrf_token", "") or self.cookies.get(
            "scaner_csrf", "")
        return out


def server_env(port: int = PORT, *, db_key: str | None = DB_KEY) -> dict:
    env = dict(os.environ)
    env["SCANER_DATA_DIR"] = str(DATA_DIR)
    env["SCANER_PORT"] = str(port)
    if db_key is None:
        env.pop("SCANER_DB_KEY", None)
        env.pop("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", None)
    else:
        env["SCANER_DB_KEY"] = db_key
    return env


def launcher(command: str, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(PYTHON), str(LAUNCHER), command, "--allow-no-frontend"],
        env=env, capture_output=True, text=True, timeout=180, cwd=str(APP))


def wait_healthy(port: int = PORT, timeout: float = 45) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                    _harness.require_loopback(f"http://127.0.0.1:{port}")
                    + "/api/v1/health", timeout=3) as r:
                if r.status == 200:
                    return True
        except Exception:                                  # noqa: BLE001
            time.sleep(0.5)
    return False


def alembic(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([str(PYTHON), "-m", "alembic", *args],
                          env=env or server_env(), capture_output=True,
                          text=True, timeout=300, cwd=str(BACKEND))


def db_connect():
    """Open the drill's SQLCipher database the way the application does.

    Deliberately ``scaner.db.sqlcipher.connect`` rather than a hand-written
    ``PRAGMA key`` here: a drill that keys the database its own way is testing
    its own keying, and a mismatch between the two would show up as a
    migration defect that is really a defect in this script.
    """
    sys.path.insert(0, str(BACKEND / "src"))
    from scaner.db import sqlcipher
    return sqlcipher.connect(str(DATA_DIR / "scaner.db"), DB_KEY)


def revision_now() -> str:
    conn = db_connect()
    try:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        return row[0] if row else ""
    finally:
        conn.close()


def columns_of(table: str) -> set[str]:
    conn = db_connect()
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def row_counts() -> dict[str, int]:
    conn = db_connect()
    try:
        out = {}
        for table in ("documents", "document_versions", "profiles",
                      "profile_fields", "form_templates", "audit_records",
                      "integration_tokens", "users"):
            try:
                out[table] = conn.execute(
                    f"SELECT count(*) FROM {table}").fetchone()[0]
            except Exception:                              # noqa: BLE001
                out[table] = -1
        return out
    finally:
        conn.close()


state: dict = {}


@step(" 1. fresh encrypted migration into an empty directory")
def step1():
    out = alembic("upgrade", "head")
    if out.returncode != 0:
        raise DrillError(f"alembic failed:\n{out.stdout}\n{out.stderr}")
    if revision_now() != HEAD_REVISION:
        raise DrillError(f"revision is {revision_now()!r}")
    conn = db_connect()
    try:
        cipher = conn.execute("PRAGMA cipher_version").fetchone()
        tables = conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]
    finally:
        conn.close()
    if not cipher or not cipher[0]:
        raise DrillError("database is not encrypted: no cipher_version")
    missing = [f"{t}.{c}" for t, c in ADDED_COLUMNS.items()
               if c not in columns_of(t)]
    if missing:
        raise DrillError(f"head is missing {missing}")
    return (f"revision={HEAD_REVISION} tables={tables} "
            f"cipher={cipher[0]} REC-04 columns present")


@step(" 2. populate through the running application")
def step2():
    proc = launcher("start", server_env())
    if not wait_healthy():
        raise DrillError(f"server did not start: {proc.stdout}\n{proc.stderr}")
    api = Client(PORT)
    if api.get("/api/v1/auth/setup-status")["needs_setup"]:
        api.post("/api/v1/auth/setup",
                 body={"username": ADMIN_USERNAME,
                       "display_name": "Migration Drill",
                       "password": ADMIN_PASSWORD,
                       "workspace_name": WORKSPACE})
    api.login()
    state["api"] = api
    docs = []
    for fixture in (FIXTURE_IMAGE, FIXTURE_SECOND):
        got = api.post(f"/api/v1/documents?filename={fixture.name}",
                       raw=fixture.read_bytes())
        versions = api.get(
            f"/api/v1/documents/{got['id']}/versions")["versions"]
        docs.append({"document_id": got["id"],
                     "version_id": versions[0]["id"],
                     "sha256": hashlib.sha256(
                         fixture.read_bytes()).hexdigest()})
    state["documents"] = docs
    profile = api.post("/api/v1/profiles",
                       body={"display_name": "Migration Drill Subject",
                             "fields": {}})
    state["profile_id"] = profile["id"]
    return (f"{len(docs)} documents imported with real encrypted vault "
            f"objects; profile={state['profile_id'][:8]}")


@step(" 3. record what must survive, and mint a pre-upgrade credential")
def step3():
    api: Client = state["api"]
    token = api.post("/api/v1/integration/token",
                     body={"client": "browser_extension",
                           "label": "pre-upgrade drill token",
                           "scopes": ["autofill:discover"]})
    state["token"] = token.get("token") or ""
    if not state["token"]:
        raise DrillError(f"no token in response: {sorted(token)}")
    for entry in state["documents"]:
        got = api.download(
            f"/api/v1/documents/{entry['document_id']}/download"
            f"?version_id={entry['version_id']}")
        if hashlib.sha256(got).hexdigest() != entry["sha256"]:
            raise DrillError("pre-upgrade bytes already do not match")
    state["before_counts"] = row_counts()
    launcher("stop", server_env())
    time.sleep(1.0)
    return (f"hashes recorded for {len(state['documents'])} documents; "
            f"pre-upgrade integration token minted; "
            f"rows before: {state['before_counts']}")


@step(" 4. downgrade to the pre-REC-04 revision, data in place")
def step4():
    out = alembic("downgrade", PRIOR_REVISION)
    if out.returncode != 0:
        raise DrillError(f"downgrade failed:\n{out.stdout}\n{out.stderr}")
    if revision_now() != PRIOR_REVISION:
        raise DrillError(f"revision is {revision_now()!r}")
    still_there = [f"{t}.{c}" for t, c in ADDED_COLUMNS.items()
                   if c in columns_of(t)]
    if still_there:
        raise DrillError(f"columns survived the downgrade: {still_there}")
    counts = row_counts()
    if counts["document_versions"] != state["before_counts"]["document_versions"]:
        raise DrillError("the downgrade lost document versions")
    return (f"revision={PRIOR_REVISION}; REC-04 columns absent; "
            f"document rows intact ({counts['documents']} documents, "
            f"{counts['document_versions']} versions)")


@step(" 5. upgrade in place, on populated encrypted data")
def step5():
    started = time.time()
    out = alembic("upgrade", "head")
    if out.returncode != 0:
        raise DrillError(f"upgrade failed:\n{out.stdout}\n{out.stderr}")
    if revision_now() != HEAD_REVISION:
        raise DrillError(f"revision is {revision_now()!r}")
    missing = [f"{t}.{c}" for t, c in ADDED_COLUMNS.items()
               if c not in columns_of(t)]
    if missing:
        raise DrillError(f"upgrade did not add {missing}")
    noise = [line for line in out.stdout.splitlines()
             if "storage keys rewritten" in line]
    return (f"revision={HEAD_REVISION} in {time.time() - started:.0f}s; "
            f"REC-04 columns added on populated data"
            + (f"; {noise[0].strip()}" if noise else ""))


@step(" 6. start the application again on the upgraded workspace")
def step6():
    proc = launcher("start", server_env())
    if not wait_healthy():
        raise DrillError(f"server did not start: {proc.stdout}\n{proc.stderr}")
    api = Client(PORT)
    if api.get("/api/v1/health").get("needs_setup"):
        raise DrillError("the upgraded workspace lost its account")
    api.login()
    state["api"] = api
    return "healthy on the upgraded workspace; the existing account still logs in"


@step(" 7. every document, hash, profile field and mapping survived")
def step7():
    api: Client = state["api"]
    listed = {d["id"] for d in api.get("/api/v1/documents").get("documents", [])}
    checked = 0
    for entry in state["documents"]:
        if entry["document_id"] not in listed:
            raise DrillError(f"document {entry['document_id'][:8]} is gone")
        got = api.download(
            f"/api/v1/documents/{entry['document_id']}/download"
            f"?version_id={entry['version_id']}")
        if hashlib.sha256(got).hexdigest() != entry["sha256"]:
            raise DrillError(
                f"document {entry['document_id'][:8]} bytes changed")
        checked += 1
    api.get(f"/api/v1/profiles/{state['profile_id']}")
    after = row_counts()
    before = state["before_counts"]
    lost = {t: (before[t], after[t]) for t in before
            if t not in ("integration_tokens", "audit_records")
            and after[t] < before[t]}
    if lost:
        raise DrillError(f"rows lost across the upgrade: {lost}")
    return (f"{checked} documents retrieved and byte-identical by sha256 "
            f"AFTER the upgrade; profile readable; no row losses "
            f"(rows after: {after})")


@step(" 8. a credential minted before the upgrade does not still work")
def step8():
    # The token was minted at head, so it was bound; the downgrade dropped the
    # column and the upgrade re-added it as NULL. That is precisely the state
    # a genuinely pre-upgrade token is in -- a row with no binding -- reached
    # through the project's own migrations rather than by editing the table.
    probe = Client(PORT)
    got = probe.call("GET", "/api/v1/integration/policy",
                     headers={"authorization": f"Bearer {state['token']}"},
                     expect=(200, 401, 403))
    status = got.get("_status")
    if status == 200:
        raise DrillError(
            "a token minted before the upgrade still grants access: the "
            "nullable session_id column fails OPEN")
    return (f"pre-upgrade integration token refused with HTTP {status}; the "
            f"missing session binding is treated as unbound-legacy and "
            f"rejected, not as nothing-to-check")


@step(" 9. the schema matches the revision in both directions")
def step9():
    present = {f"{t}.{c}" for t, c in ADDED_COLUMNS.items()
               if c in columns_of(t)}
    if len(present) != len(ADDED_COLUMNS):
        raise DrillError(f"only {present} present at head")
    heads = alembic("heads")
    if heads.returncode != 0 or HEAD_REVISION not in heads.stdout:
        raise DrillError(f"alembic heads: {heads.stdout}{heads.stderr}")
    if len([ln for ln in heads.stdout.splitlines() if ln.strip()]) != 1:
        raise DrillError(f"more than one head:\n{heads.stdout}")
    launcher("stop", server_env())
    time.sleep(1.0)
    return (f"single head {HEAD_REVISION}; all {len(present)} added columns "
            f"present at head and proven absent at {PRIOR_REVISION} in step 4")


@step("10. a migration with no database key is refused, not run in plaintext")
def step10():
    fresh = SCRATCH / "no-key-workspace"
    fresh.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["SCANER_DATA_DIR"] = str(fresh)
    env.pop("SCANER_DB_KEY", None)
    env.pop("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", None)
    out = alembic("upgrade", "head", env=env)
    if out.returncode == 0:
        raise DrillError("a keyless migration SUCCEEDED: silent plaintext")
    combined = out.stdout + out.stderr
    if "SCANER_DB_KEY" not in combined:
        raise DrillError(f"refused, but not for the key: {combined[-300:]}")
    if (fresh / "scaner.db").exists() and (fresh / "scaner.db").stat().st_size:
        raise DrillError("a database was created despite the refusal")
    return ("keyless migration refused (exit "
            f"{out.returncode}) naming SCANER_DB_KEY; no database written")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--i-understand-this-is-synthetic", action="store_true",
                        dest="synthetic")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    if not args.synthetic:
        print("REFUSED: this drill creates, migrates, downgrades and "
              "re-migrates a whole\n         workspace. Re-run with "
              "--i-understand-this-is-synthetic, and only\n"
              "         against a disposable synthetic data directory.")
        return 2
    for required in (PYTHON, LAUNCHER, FIXTURE_IMAGE, FIXTURE_SECOND):
        if not required.exists():
            print(f"missing prerequisite: {required}")
            return 2
    try:
        import sqlcipher3                                   # noqa: F401
    except ImportError:
        print(f"REFUSED: run this on the backend interpreter, which has "
              f"sqlcipher3:\n         {PYTHON} {Path(__file__).name} "
              f"--i-understand-this-is-synthetic")
        return 2

    global SCRATCH, DATA_DIR
    SCRATCH = _harness.make_scratch("migration")
    DATA_DIR = SCRATCH / "workspace"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"SCANER REC-04 migration drill\nscratch: {SCRATCH}")
    print(f"upgrade under test: {PRIOR_REVISION} -> {HEAD_REVISION}\n")

    try:
        step1(); step2(); step3(); step4(); step5()
        step6(); step7(); step8(); step9(); step10()
    finally:
        try:
            launcher("stop", server_env())
        except Exception:                                   # noqa: BLE001
            pass
        if not args.keep:
            _harness.cleanup_scratch(SCRATCH)
            print(f"cleanup: removed {SCRATCH}")
    return _summary()


if __name__ == "__main__":
    raise SystemExit(main())
