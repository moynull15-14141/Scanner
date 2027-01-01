"""Where the companion finds the things it must not reimplement.

The canonical field registry and the running SCANER instance. Both are
resolved by looking, not by assuming: the companion can be started from a
shortcut, from a packaged build or from a checkout, and a wrong guess here
shows up as "no fields matched" rather than as an error.
"""
from __future__ import annotations

import functools
import json
import os
from pathlib import Path

#: ``src/app/companion/shared.py`` -> ``src/shared/field-registry.json``.
_CANDIDATES = (
    Path(__file__).resolve().parents[2] / "shared" / "field-registry.json",
    Path(__file__).resolve().parent / "field-registry.json",
)


class RegistryMissing(RuntimeError):
    """Raised rather than falling back to a built-in table.

    F-DOC-001 was three alias tables nothing kept in step. A local fallback
    here would quietly recreate the third one, and the operator would see
    slightly different matching on the desktop than in the browser with
    nothing to explain it.
    """


@functools.lru_cache(maxsize=1)
def registry() -> dict:
    override = os.environ.get("SCANER_FIELD_REGISTRY")
    paths = ([Path(override)] if override else []) + list(_CANDIDATES)
    for path in paths:
        if path.exists():
            return json.loads(path.read_text("utf-8"))
    raise RegistryMissing(
        "The canonical field registry was not found. Looked in: "
        + ", ".join(str(p) for p in paths))


def data_dir() -> Path:
    """The workspace SCANER is using, by the same rules SCANER uses."""
    override = os.environ.get("SCANER_DATA_DIR")
    if override:
        return Path(override)
    return Path.home() / ".scaner"
