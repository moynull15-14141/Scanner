"""Test environment and per-module state isolation.

Resolves F-TEST-005 (carried from REC-03 into REC-04).

What was wrong
--------------
REC-02 pointed every module at one fixed directory under the system temp
location, and each module then called ``Base.metadata.create_all(engine)``
against whatever database it found there. Three consequences, all observed:

* **Across runs.** The directory survived, so a later run inherited an earlier
  run's rows -- and ``create_all`` does not alter existing tables, so after a
  schema change the suite failed wholesale against a stale database instead of
  building a current one.
* **Across modules.** ``test_foundation`` calls ``drop_all`` then
  ``create_all`` midway through the session, wiping data other modules had
  already written. Whether a module passed depended on where it ran.
* **Between tests.** ``test_admin_sharing`` picked ``queue[0]`` out of a list
  that another module had also written to.

What happens now
----------------
* A unique directory per pytest run, removed afterwards. Repeated runs cannot
  inherit anything, and a schema change simply builds the new schema.
* The schema is rebuilt before each test module, so no module can depend on
  rows another module left, in any order.
* A caller-supplied ``SCANER_DATA_DIR`` (or ``SCANER_TEST_ROOT``) still
  decides *where* the tests work, so the documented Windows setup and any CI
  keep control -- but it is treated as the parent to create a unique run
  directory inside, never as a directory to take over, fill and then delete.
  Nothing outside the directory this file creates is ever removed.
"""
import os
import shutil
import tempfile
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

#: Marker written into a directory this file created. Cleanup refuses to
#: remove any directory that does not carry it, so a mistaken or inherited
#: SCANER_DATA_DIR can never cause a recursive delete of something else.
_OWNED_MARKER = ".scaner-test-workspace"

_base = Path(os.environ.get("SCANER_TEST_ROOT", "").strip()
             or os.environ.get("SCANER_DATA_DIR", "").strip()
             or tempfile.gettempdir())
_base.mkdir(parents=True, exist_ok=True)
#: mkdtemp, not a fixed name: unique, created by us, and never pre-existing.
RUN_DIR = Path(tempfile.mkdtemp(prefix="scaner-tests-", dir=str(_base)))
(RUN_DIR / _OWNED_MARKER).write_text("created by tests/conftest.py\n")
os.environ["SCANER_DATA_DIR"] = str(RUN_DIR)

import pytest  # noqa: E402


def _is_ours(path: Path) -> bool:
    """True only for a directory this run created and still owns."""
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return False
    return (resolved == RUN_DIR.resolve()
            and resolved.is_dir()
            and not resolved.is_symlink()
            and (resolved / _OWNED_MARKER).is_file())


@pytest.fixture(scope="module", autouse=True)
def _isolated_workspace():
    """Give every test module a freshly built schema.

    Autouse and module-scoped, so it runs before each module's own ``client``
    fixture. Tables are dropped and recreated rather than the directory being
    replaced, because the engine is bound at import time across 25 modules and
    rebinding it per module would be far more fragile than resetting its
    contents.
    """
    from scaner.db.models import Base
    from scaner.db.session import engine

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    # Stored ciphertext from a previous module is orphaned by the reset above;
    # clear it so disk state matches database state. Only inside RUN_DIR.
    for area in ("vault", "quick-tools", "ocr", "scan-pending", "outputs"):
        target = RUN_DIR / area
        if target.is_dir() and not target.is_symlink() and _is_ours(RUN_DIR):
            shutil.rmtree(target, ignore_errors=True)
    yield


def pytest_sessionfinish(session, exitstatus):
    """Remove the run directory -- and only if we still own it."""
    if os.environ.get("SCANER_KEEP_TEST_DATA") == "1":
        print(f"\ntest workspace kept at {RUN_DIR}")
        return
    if _is_ours(RUN_DIR):
        shutil.rmtree(RUN_DIR, ignore_errors=True)
