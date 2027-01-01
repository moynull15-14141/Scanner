"""Workspace settings: one schema, one reader, one writer (REC-08 F-UX-001).

What was here before REC-08 was a ``PUT`` that accepted ``body: dict`` and
wrote ``json.dumps(body)`` straight into the row. Three things followed from
that, and all three were observed rather than assumed:

* ``retention_days: "soon"`` was stored happily and then silently replaced
  with the default by ``run_retention``, so the interface could report a
  retention period the engine would never apply.
* Any key at all could be stored, so a typo became a permanent,
  never-read setting.
* Two of the four documented settings -- ``ocr_language`` and ``language``
  -- were written by the endpoint and read by nothing at all.

This module is the single definition of what a workspace setting is, what
values it may take, and what reads it. ``SettingsBody`` rejects unknown keys
and out-of-range values at the boundary; ``read_settings`` is what every
enforcement site calls, so a stored value that no longer parses falls back
to the documented default in exactly one place.
"""
from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from scaner.db.models import WorkspaceSettings

#: The documented defaults. A workspace with no row behaves as if it held
#: exactly these, which is what ``GET /admin/settings`` has always returned.
DEFAULTS: dict[str, object] = {
    "language": "en",
    "retention_days": 365,
    "ocr_language": "ben+eng",
    "session_minutes": 480,
}

LANGUAGES = ("en", "bn")
OCR_LANGUAGES = ("eng", "ben", "ben+eng")

#: Settings the server enforces, and where. Reported to the interface so it
#: can say which controls take effect without a restart and which do not,
#: instead of implying that every control is live.
ENFORCED_BY = {
    "retention_days": "admin.retention.run_retention",
    "session_minutes": "identity_access.service._session_minutes",
    "ocr_language": "ocr.router.create_ocr_job",
    "language": "frontend.App (initial interface language)",
}


class SettingsBody(BaseModel):
    """Validated settings. Unknown keys are refused, not silently stored."""

    model_config = ConfigDict(extra="forbid")

    language: str = Field(default="en")
    retention_days: int = Field(default=365, ge=1, le=36_500)
    ocr_language: str = Field(default="ben+eng")
    session_minutes: int = Field(default=480, ge=5, le=10_080)

    def validated(self) -> dict[str, object]:
        if self.language not in LANGUAGES:
            raise ValueError("language")
        if self.ocr_language not in OCR_LANGUAGES:
            raise ValueError("ocr_language")
        return self.model_dump()


def read_settings(db, workspace_id: str,
                  defaults: dict[str, object] | None = None
                  ) -> dict[str, object]:
    """The effective settings: stored values over documented defaults.

    A stored value that no longer parses -- written before this schema
    existed, or edited in the database by hand -- is replaced by its default
    here rather than at each call site, so enforcement cannot disagree with
    what the interface shows.

    ``defaults`` lets a caller keep its own configured fallback for a
    setting the workspace has never stored. ``_session_minutes`` uses it so
    that introducing this reader did not quietly shorten the session length
    of every workspace without a settings row from ``session_hours`` to the
    interface default.
    """
    effective = dict(DEFAULTS)
    if defaults:
        effective.update({k: v for k, v in defaults.items()
                          if k in DEFAULTS})
    row = db.scalar(select(WorkspaceSettings).where(
        WorkspaceSettings.workspace_id == workspace_id))
    if row is None:
        return effective
    try:
        stored = json.loads(row.settings_json)
    except (TypeError, ValueError):
        return effective
    if not isinstance(stored, dict):
        return effective
    for key, default in effective.items():
        value = stored.get(key, default)
        if isinstance(default, int) and not isinstance(default, bool):
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = default
        elif not isinstance(value, str):
            value = default
        effective[key] = value
    if effective["language"] not in LANGUAGES:
        effective["language"] = DEFAULTS["language"]
    if effective["ocr_language"] not in OCR_LANGUAGES:
        effective["ocr_language"] = DEFAULTS["ocr_language"]
    if not (1 <= int(effective["retention_days"]) <= 36_500):
        effective["retention_days"] = DEFAULTS["retention_days"]
    if not (5 <= int(effective["session_minutes"]) <= 10_080):
        effective["session_minutes"] = DEFAULTS["session_minutes"]
    return effective
