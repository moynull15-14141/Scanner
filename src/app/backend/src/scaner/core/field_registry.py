"""The canonical field registry: one description of SCANER's reusable fields.

Resolves F-DOC-001. Until REC-06 the browser matcher, the extraction
vocabulary and the desktop adapter each carried their own alias table, so a
field could be understood differently depending on which surface the operator
happened to use. They now all derive from ``src/shared/field-registry.json``:
Python reads it directly through this module, and the browser's table is
generated from it by ``src/shared/generate_field_artifacts.py``.

The registry also carries the thing REC-06's addendum is about: whether a
field belongs to the **person** or to one **document instance**. That
classification lives here rather than in a ``scope`` column the caller fills
in, because the caller was the problem -- a value stored as person-scoped
under a document key skipped every document check and became reusable on
verification alone.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

#: Walk up from ``…/src/app/backend/src/scaner/core`` to the repository's
#: ``src``, where the shared registry lives beside the other cross-surface
#: material. Resolved at import time so a missing registry fails loudly at
#: startup rather than at the first autofill.
_REGISTRY = (Path(__file__).resolve().parents[5] / "shared"
             / "field-registry.json")

#: A key the registry does not know is treated as an approved custom verified
#: field: person-level, matched on its own label only. It is NOT treated as
#: document-level, because inventing a document requirement for a field nobody
#: declared would refuse custom fields the operator legitimately holds.
UNKNOWN_LEVEL = "person"


@functools.lru_cache(maxsize=1)
def registry() -> dict:
    if not _REGISTRY.exists():                                # pragma: no cover
        raise RuntimeError(
            f"Canonical field registry not found at {_REGISTRY}. Every "
            "autofill surface reads its field definitions from it.")
    return json.loads(_REGISTRY.read_text("utf-8"))


def version() -> str:
    return str(registry().get("registry_version", "0"))


def fields() -> dict:
    return registry()["fields"]


def definition(field_key: str) -> dict | None:
    return fields().get(field_key)


def level(field_key: str) -> str:
    """``person`` or ``document``; unknown keys are person-level."""
    entry = definition(field_key)
    return entry["level"] if entry else UNKNOWN_LEVEL


def is_document_field(field_key: str) -> bool:
    return level(field_key) == "document"


def permitted_document_types(field_key: str) -> list[str]:
    """Document types this field may come from; empty means no restriction."""
    entry = definition(field_key)
    if not entry or entry["level"] != "document":
        return []
    return list(entry.get("document_types", []))


def accepts_document_type(field_key: str, document_type: str) -> bool:
    """Whether a document of this type can carry this field at all.

    A Bangladeshi NID has no expiry date, so ``expiry_date`` on an
    ``nid_like`` instance is not a weakly-verified value -- it is a value that
    cannot have come from that document, and is refused as a mismatch.
    """
    permitted = permitted_document_types(field_key)
    if not permitted:
        return True
    return (document_type or "generic") in permitted


def aliases(field_key: str) -> list[str]:
    entry = definition(field_key)
    if not entry:
        return []
    return list(entry["aliases"]["en"]) + list(entry["aliases"]["bn"])


def all_aliases() -> dict[str, list[str]]:
    return {key: aliases(key) for key in fields()}


def label(field_key: str, language: str = "en") -> str:
    entry = definition(field_key)
    if not entry:
        return field_key.replace("_", " ")
    return entry["label"].get(language) or entry["label"]["en"]
