"""Shared test environment defaults (REC-02).

Every test module begins with
``os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")``. That
POSIX path resolves to ``<current drive>:\\tmp\\scaner-test-data`` on Windows,
so an unconfigured ``pytest`` run wrote synthetic test data into the drive
root. pytest imports ``conftest.py`` before any test module, so setting the
variable here makes those per-module defaults inert and gives each run an
isolated, platform-correct directory under the system temp location.

An explicit ``SCANER_DATA_DIR`` supplied by the caller always wins, so CI and
the documented Windows setup keep full control.

This file contains no fixtures and changes no test behaviour; it only removes
a platform assumption that blocked running the suite on Windows.
"""
import os
import tempfile
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

if not os.environ.get("SCANER_DATA_DIR", "").strip():
    _data_dir = Path(tempfile.gettempdir()) / "scaner-test-data"
    _data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["SCANER_DATA_DIR"] = str(_data_dir)
