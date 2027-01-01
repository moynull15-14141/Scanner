"""Acquisition provenance for documents entering through the HTTP intake.

REC-08 section 9 requires a clipboard import to "record acquisition
provenance". The upload endpoint already accepted a ``metadata_json``
query parameter and wrote it into the row unchanged, which meant two
things at once:

* The desktop's own importer sent no provenance at all. A document that
  arrived from a file picker, a drag-and-drop, or the clipboard was
  indistinguishable afterwards -- the only record was a filename, and the
  clipboard does not supply one.
* Anything that could reach the endpoint could write any metadata it
  liked, including ``"source": "scanner"`` on something never scanned, or
  ``"review_status": "verified"`` on something nobody had reviewed. The
  eligibility engine does not read those keys, so this was never an
  autofill bypass, but a provenance record a client can author is not a
  provenance record.

So intake metadata is normalised here: the source must be one the product
actually has, and the facts the server knows -- when it arrived, who sent
it, and that nothing has reviewed it yet -- are stamped by the server and
cannot be supplied by the caller.

Internal callers (the scanner handler, mobile transfer acceptance, PDF
operations) build their metadata themselves and do not pass through this
function; their metadata is the server's own statement about work the
server performed.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

from scaner.core.errors import ApiError

#: Ways a document can enter through the HTTP intake. "scanner",
#: "mobile_capture" and "browser" are deliberately absent: those paths do
#: not use this endpoint, so a caller claiming one of them here is either
#: mistaken or lying.
INTAKE_SOURCES = ("file_picker", "drag_drop", "clipboard", "vault_copy",
                  "api")

#: Keys the server owns. A caller that sends one is refused rather than
#: silently overruled, so a client cannot believe it set something it did
#: not.
RESERVED = ("review_status", "acquired_at", "acquired_by", "hardware",
            "verified")

MAX_KEYS = 20
MAX_VALUE_CHARS = 500


def normalise_intake_metadata(raw: str, *, user_id: str | None,
                              default_source: str = "api") -> str:
    """Validate caller metadata and stamp the server's own facts onto it."""
    try:
        supplied = json.loads(raw or "{}")
    except ValueError as exc:
        raise ApiError(422, "document.invalid_metadata",
                       "metadata_json is not valid JSON") from exc
    if not isinstance(supplied, dict):
        raise ApiError(422, "document.invalid_metadata",
                       "metadata_json must be a JSON object")
    if len(supplied) > MAX_KEYS:
        raise ApiError(422, "document.invalid_metadata",
                       f"metadata_json carries more than {MAX_KEYS} keys")

    for key in RESERVED:
        if key in supplied:
            raise ApiError(422, "document.reserved_metadata_key",
                           f"{key} is recorded by the server, not the caller")

    source = supplied.get("source", default_source)
    if source not in INTAKE_SOURCES:
        raise ApiError(422, "document.invalid_acquisition_source",
                       "Unknown acquisition source: "
                       f"{', '.join(INTAKE_SOURCES)}")

    for key, value in supplied.items():
        if not isinstance(key, str) or len(key) > 60:
            raise ApiError(422, "document.invalid_metadata",
                           "metadata_json keys must be short strings")
        if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
            raise ApiError(422, "document.invalid_metadata",
                           f"metadata_json value for {key} is too long")

    return json.dumps({
        **supplied,
        "source": source,
        "acquired_at": datetime.now(UTC).isoformat(),
        "acquired_by": user_id,
        # An import is a capture. Section 10 forbids treating a successful
        # acquisition as verification, and this is where that starts.
        "review_status": "pending",
    })
