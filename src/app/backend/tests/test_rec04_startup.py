"""The default application startup path must fail closed without a key.

Section 8 asks for fail-closed verification "through the default application
startup path", which turned out to be a different question from the one the
existing tests answered. The application's own guard is correct and was already
covered: a keyless migration is refused and the refusal names SCANER_DB_KEY.
Nothing ever reached that guard from the launcher, because the launcher
answered the question first --

    env.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

-- granting the application permission to store data unencrypted, on the
operator's behalf, without saying so. Starting SCANER with no key produced a
running server, HTTP 200 on /health, and a database whose first sixteen bytes
read ``SQLite format 3``: plaintext, holding whatever was put into it
(F-SEC-010).

These tests drive the launcher as a subprocess rather than importing it,
because the defect was in what the launcher passes to the child process, and a
test that imports the module and inspects a dict would not see a regression in
how the child is actually started. They are slower for that reason, and the
reason is the point.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2]
LAUNCHER = APP / "packaging" / "launcher.py"
PYTHON = APP / "backend" / ".venv" / "Scripts" / "python.exe"

pytestmark = pytest.mark.skipif(
    not (LAUNCHER.exists() and PYTHON.exists()),
    reason="launcher or the backend interpreter is not present")


def _run(data_dir: Path, port: int, **env_overrides):
    env = dict(os.environ)
    for key in ("SCANER_DB_KEY", "SCANER_ALLOW_PLAINTEXT_SYNTHETIC",
                "SCANER_MASTER_KEY_B64", "SCANER_ENV"):
        env.pop(key, None)
    env["SCANER_DATA_DIR"] = str(data_dir)
    env["SCANER_PORT"] = str(port)
    for key, value in env_overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return subprocess.run(
        [str(PYTHON), str(LAUNCHER), "start", "--allow-no-frontend"],
        env=env, capture_output=True, text=True, timeout=180, cwd=str(APP))


def _stop(data_dir: Path, **env_overrides):
    env = dict(os.environ)
    env["SCANER_DATA_DIR"] = str(data_dir)
    for key, value in env_overrides.items():
        env[key] = value
    subprocess.run([str(PYTHON), str(LAUNCHER), "stop", "--allow-no-frontend"],
                   env=env, capture_output=True, text=True, timeout=180,
                   cwd=str(APP))


def test_starting_without_a_key_is_refused(tmp_path):
    data_dir = tmp_path / "no-key"
    data_dir.mkdir()
    out = _run(data_dir, 8781)
    try:
        assert out.returncode == 2, (
            "the launcher started without a database key:\n"
            f"{out.stdout}\n{out.stderr}")
        combined = out.stdout + out.stderr
        assert "SCANER_DB_KEY" in combined
        # The refusal must say what the consequence would have been, not just
        # name a missing variable: an operator who reads "set SCANER_DB_KEY"
        # has no way to know that ignoring it means unencrypted identity
        # documents on disk.
        assert "UNENCRYPTED" in combined.upper()
    finally:
        _stop(data_dir)


def test_no_database_is_written_when_startup_is_refused(tmp_path):
    """A refusal that still leaves a plaintext database behind is not a
    refusal. The file would be there for the next run to adopt."""
    data_dir = tmp_path / "no-key-clean"
    data_dir.mkdir()
    out = _run(data_dir, 8782)
    try:
        assert out.returncode == 2
        db = data_dir / "scaner.db"
        assert not db.exists() or db.stat().st_size == 0, \
            "a database was created despite refusing to start"
    finally:
        _stop(data_dir)


def test_the_launcher_does_not_grant_plaintext_permission_itself():
    """The specific regression: the launcher must not put the plaintext
    permission into the child's environment on the operator's behalf.

    Checked against the source because the value is passed to a detached
    process whose environment a test cannot read back. A plain substring
    search would match the refusal message and the warning text, so this
    looks for the assignment itself.
    """
    source = LAUNCHER.read_text("utf-8")
    # Comments are stripped first. The launcher's comment quotes the removed
    # line verbatim so the next reader knows what was wrong and why, and a
    # raw substring search cannot tell that explanation apart from the thing
    # it explains -- it failed on the comment when this test was first run.
    code = "\n".join(line.split("#", 1)[0] for line in source.splitlines())
    for quote in ('"', "'"):
        assert f"setdefault({quote}SCANER_ALLOW_PLAINTEXT_SYNTHETIC{quote}" \
            not in code, \
            "the launcher grants itself permission to store data unencrypted"
    # It must still be *honoured* when the operator sets it, or the only way
    # to run synthetic development data would be to edit the launcher.
    assert "SCANER_ALLOW_PLAINTEXT_SYNTHETIC" in code


def test_a_database_key_starts_an_encrypted_workspace(tmp_path):
    data_dir = tmp_path / "keyed"
    data_dir.mkdir()
    out = _run(data_dir, 8783, SCANER_DB_KEY="rec04-startup-test-key")
    try:
        assert out.returncode == 0, f"{out.stdout}\n{out.stderr}"
        db = data_dir / "scaner.db"
        assert db.exists() and db.stat().st_size > 0
        # A SQLCipher database does not begin with the SQLite magic string.
        # This is the assertion the plaintext fallback would have failed.
        assert not db.read_bytes()[:16].startswith(b"SQLite format 3")
    finally:
        _stop(data_dir, SCANER_DB_KEY="rec04-startup-test-key")


def test_explicit_plaintext_permission_is_honoured_but_announced(tmp_path):
    """Synthetic development must still work -- but loudly. A warning nobody
    prints is the state this finding was about."""
    data_dir = tmp_path / "explicit-plaintext"
    data_dir.mkdir()
    out = _run(data_dir, 8784, SCANER_ALLOW_PLAINTEXT_SYNTHETIC="1")
    try:
        assert out.returncode == 0, f"{out.stdout}\n{out.stderr}"
        combined = (out.stdout + out.stderr).upper()
        assert "WARNING" in combined
        assert "NO DATABASE ENCRYPTION" in combined or "PLAINTEXT" in combined
    finally:
        _stop(data_dir, SCANER_ALLOW_PLAINTEXT_SYNTHETIC="1")


def test_production_still_requires_both_keys():
    """The production gate predates this batch and must not have been
    loosened by the change next to it."""
    source = LAUNCHER.read_text("utf-8")
    assert 'env["SCANER_ENV"] = "production"' in source
    assert "SCANER_MASTER_KEY_B64" in source
    start = source.index("if production:")
    end = source.index("resolved.mkdir(", start)
    gate = source[start:end]
    assert "SCANER_DB_KEY" in gate and "SCANER_MASTER_KEY_B64" in gate, \
        "the production branch no longer requires both keys"
