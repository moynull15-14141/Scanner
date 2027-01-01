# -*- coding: utf-8 -*-
"""Generate every surface's field tables from the canonical registry.

Resolves F-DOC-001. Before REC-06 the browser matcher, the extraction
vocabulary and the desktop adapter each carried their own alias table. Three
copies meant three answers to "what is this field called", and nothing made
them agree.

Python reads ``field-registry.json`` directly. The browser cannot: the matcher
runs inside the page and needs its table synchronously, with no fetch and no
module loader. So this script writes that table out as a generated file, and a
parity test asserts that regenerating produces no diff -- which is what makes
the generated copy a copy rather than a second source.

    python src/shared/generate_field_artifacts.py          # write
    python src/shared/generate_field_artifacts.py --check  # verify, exit 1

Run with --check in the test suite. Never hand-edit a generated file.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "src" / "shared" / "field-registry.json"
BROWSER_JS = ROOT / "src" / "app" / "extension" / "field-registry.generated.js"
BROWSER_JSON = ROOT / "src" / "app" / "extension" / "aliases.json"
COMPANION_JSON = ROOT / "src" / "app" / "companion" / "aliases.json"

BANNER = ("GENERATED from src/shared/field-registry.json by "
          "src/shared/generate_field_artifacts.py. Do not edit: edit the "
          "registry and regenerate. A parity test fails if this file drifts.")


def registry() -> dict:
    return json.loads(REGISTRY.read_text("utf-8"))


def digest(data: dict) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]


def browser_module(reg: dict) -> str:
    """The matcher's tables, in the shape fields.js already expects."""
    aliases, autocomplete, disqualifiers, levels, types, document_types = (
        {}, {}, {}, {}, {}, {})
    for key, entry in reg["fields"].items():
        aliases[key] = list(entry["aliases"]["en"]) + list(entry["aliases"]["bn"])
        for token in entry.get("autocomplete", []):
            autocomplete[token] = key
        if entry.get("disqualifiers"):
            disqualifiers[key] = list(entry["disqualifiers"])
        levels[key] = entry["level"]
        types[key] = entry["type"]
        if entry["level"] == "document":
            document_types[key] = list(entry.get("document_types", []))

    payload = {
        "registryVersion": reg["registry_version"],
        "aliases": aliases,
        "autocomplete": autocomplete,
        "disqualifiers": disqualifiers,
        "genericAliases": list(reg["generic_aliases"]),
        "levels": levels,
        "types": types,
        "documentTypes": document_types,
        "confidence": reg["confidence"],
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    return (
        f"// {BANNER}\n"
        f"// registry {reg['registry_version']}, digest {digest(payload)}\n"
        "(function (root) {\n"
        "  \"use strict\";\n"
        f"  root.ScanerFieldRegistry = {body};\n"
        "  if (typeof module !== \"undefined\" && module.exports) {\n"
        "    module.exports = root.ScanerFieldRegistry;\n"
        "  }\n"
        "})(typeof self !== \"undefined\" ? self : this);\n"
    )


def flat_aliases(reg: dict) -> str:
    """The plain key → aliases map, for anything that only needs that."""
    payload = {
        "_generated": BANNER,
        "_registry_version": reg["registry_version"],
        **{key: list(entry["aliases"]["en"]) + list(entry["aliases"]["bn"])
           for key, entry in reg["fields"].items()},
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


ARTIFACTS = [
    (BROWSER_JS, browser_module),
    (BROWSER_JSON, flat_aliases),
    (COMPANION_JSON, flat_aliases),
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true",
                        help="verify the generated files are current")
    args = parser.parse_args(argv)

    reg = registry()
    stale = []
    for path, render in ARTIFACTS:
        content = render(reg)
        current = path.read_text("utf-8") if path.exists() else None
        if current == content:
            continue
        if args.check:
            stale.append(path.relative_to(ROOT).as_posix())
            continue
        io.open(path, "w", encoding="utf-8", newline="\n").write(content)
        print(f"wrote {path.relative_to(ROOT).as_posix()}")

    if stale:
        print("stale generated artifacts:", file=sys.stderr)
        for name in stale:
            print(f"  {name}", file=sys.stderr)
        print("run: python src/shared/generate_field_artifacts.py",
              file=sys.stderr)
        return 1
    if args.check:
        print(f"generated artifacts current (registry "
              f"{reg['registry_version']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
