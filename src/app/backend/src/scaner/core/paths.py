"""Canonical application and data directory resolution (REC-02).

One resolver, used by the application, the Alembic migration environment and
the unified launcher, so migrations and the running service can never open
different databases.

Resolution order, highest priority first:

1. ``SCANER_DATA_DIR`` environment variable - explicit, per-process override.
2. ``scaner.config.json`` beside the application root, key ``data_dir`` -
   written once by the installer and read by every component afterwards.
3. Platform default - ``%LOCALAPPDATA%\\SCANER\\data`` on Windows,
   ``$XDG_DATA_HOME/scaner`` (or ``~/.local/share/scaner``) elsewhere.

Resolves F-PKG-003 (installer and launcher defaulted to different data
directories, so the service opened an unmigrated database after install).

This module deliberately imports only the standard library and nothing from
the ``scaner`` package, so the launcher can use it before the application is
importable.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ENV_VAR = "SCANER_DATA_DIR"
CONFIG_FILENAME = "scaner.config.json"


def app_root() -> Path:
    """The ``app/`` directory that contains backend/, frontend/, packaging/."""
    # .../app/backend/src/scaner/core/paths.py -> parents[4] == .../app
    return Path(__file__).resolve().parents[4]


def config_file() -> Path:
    """Location of the shared configuration file."""
    return app_root() / CONFIG_FILENAME


def default_data_dir() -> Path:
    """Platform default, used when nothing else specifies a directory."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "SCANER" / "data"
    xdg = os.environ.get("XDG_DATA_HOME")
    root = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return root / "scaner"


def _from_config_file() -> Path | None:
    path = config_file()
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("data_dir", "")
    except (OSError, ValueError, AttributeError):
        return None
    return Path(value).expanduser() if value else None


def resolve_data_dir() -> Path:
    """The one data directory every component must use."""
    env = os.environ.get(ENV_VAR, "").strip()
    if env:
        return Path(env).expanduser()
    from_file = _from_config_file()
    if from_file is not None:
        return from_file
    return default_data_dir()


def resolved_source() -> str:
    """Which rule supplied the data directory; for honest diagnostics."""
    if os.environ.get(ENV_VAR, "").strip():
        return "environment"
    if _from_config_file() is not None:
        return "config_file"
    return "platform_default"


def write_config(data_dir: Path | str) -> Path:
    """Record the chosen data directory so every component agrees.

    Called by the installer. Merges into any existing file rather than
    replacing it, and never stores secrets - only paths.
    """
    path = config_file()
    existing: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, ValueError):
            existing = {}
    existing["data_dir"] = str(Path(data_dir).expanduser().resolve())
    path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    return path


def describe() -> dict:
    """Diagnostic summary. Contains paths only, never keys or secrets."""
    data_dir = resolve_data_dir()
    return {
        "app_root": str(app_root()),
        "data_dir": str(data_dir),
        "data_dir_source": resolved_source(),
        "data_dir_exists": data_dir.exists(),
        "config_file": str(config_file()),
        "config_file_exists": config_file().exists(),
    }
