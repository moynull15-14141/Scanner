"""Find user-facing text that is not routed through the dictionaries.

REC-08 section 18 asks for "a missing-translation-key check". Half of that
is enforced by the compiler: ``i18n.ts`` declares Bangla as
``Record<keyof typeof en, string>``, so a Bangla key that is missing fails
``npm run typecheck`` rather than appearing as a silently English label at
runtime. A script cannot be forgotten if it is a type.

The other half is what a type cannot see: a string typed straight into a
component, which has no key at all and therefore cannot be missing one.
This script finds those. It is deliberately noisy rather than clever -- it
reports candidates, and the report says which ones are genuinely
user-facing -- because a checker that silently decides something is fine is
the thing REC-08 exists to stop.

Run:
    python audit/SCANER-REC-08/scripts/check_localization.py [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Bangla in the report must survive the console it is printed to.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src/app/frontend/src"

#: Text in JSX: >Some words<
JSX_TEXT = re.compile(r">\s*([A-Z][A-Za-z][^<>{}]{2,}?)\s*<")
#: A quoted English-looking sentence or phrase anywhere in a component.
#: Two or more words, at least one of them four letters or longer: enough
#: to exclude a class list ("primary btn-sm"), a MIME type or a status
#: value, and to include "Start scan" and "not real hardware", which the
#: JSX-text pattern cannot see because they sit inside an expression.
PHRASE = re.compile(r'"((?=[^"]*[A-Za-z]{4})[A-Z…a-z][^"\n]*?\s'
                    r'[^"\n]*?)"')

#: A quoted string assigned to a user-facing attribute or passed to a
#: status setter.
ATTR = re.compile(
    r'(?:aria-label|title|placeholder|alt)\s*=\s*"([^"]{3,})"')
SETTER = re.compile(
    r'set(?:Status|Error|Notice)\(\s*"([^"]{3,})"')

#: Not user-facing: identifiers, keys, class names, MIME types, paths.
IGNORE = re.compile(
    r"^(?:[a-z0-9_]+|[A-Z0-9_]+|[a-z]+(?:[A-Z][a-z]+)+"
    r"|[\w.+-]+/[\w.+-]+|/[\w/.-]*|https?://.*)$")

#: Class attributes and other machine strings that happen to look like two
#: words. Matched against the whole literal, not a substring of it.
CSS_LIKE = re.compile(
    r"^(?:[a-z0-9-]+\s+)+[a-z0-9-]+$|^[a-z_]+(?:\s+[a-z_]+)+$")

FILES = sorted(SRC.glob("*.tsx"))

#: Literals reviewed and found not to be translatable, with the reason.
#: An allow-list that hides things is worse than no list, so these are
#: still reported -- as "reviewed", separately from the worklist -- and
#: anything new still shows up as a candidate.
REVIEWED: dict[tuple[str, str], str] = {
    ("ActivityWorkspaces.tsx", "document.create"):
        "an example audit action key; section 18 forbids translating keys",
    ("Documents.tsx", "SHA-256"):
        "the name of an algorithm",
    ("SettingsWorkspace.tsx", "English"):
        "a language's own name, in a language chooser",
    ("App.tsx", "Professional Workspace"):
        "a pre-filled value the operator types over, not a label",
}


def literals(path: Path) -> list[dict]:
    """Candidate user-facing literals, comments excluded.

    Block comments are tracked rather than guessed at: a continuation line
    inside /* ... */ need not begin with an asterisk, and the first version
    of this script reported a sentence quoted inside a comment explaining
    the very string it had replaced.
    """
    found: list[dict] = []
    in_block = False
    for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if in_block:
            if "*/" in stripped:
                in_block = False
            continue
        if stripped.startswith(("/*", "/**")) and "*/" not in stripped:
            in_block = True
            continue
        if stripped.startswith(("//", "*", "/*")):
            continue
        if re.match(r'(?:import|export)\b', stripped):
            continue
        for kind, pattern in (("jsx", JSX_TEXT), ("attribute", ATTR),
                              ("status", SETTER), ("phrase", PHRASE)):
            for match in pattern.finditer(line):
                text = match.group(1).strip()
                if not text or IGNORE.match(text):
                    continue
                if not re.search(r"[A-Za-z]{3}", text):
                    continue
                if kind == "phrase" and CSS_LIKE.match(text):
                    continue
                found.append({"file": path.name, "line": lineno,
                              "kind": kind, "text": text})
    return found


def key_parity() -> dict:
    """Report the parity the type system already enforces, for the record."""
    source = (SRC / "i18n.ts").read_text(encoding="utf-8")
    english = source[source.index("const en ="):source.index("const bn")]
    bangla = source[source.index("const bn"):]
    # Anchored to a line start or to the comma that ends the previous
    # entry. An unanchored pattern matched words inside the English
    # sentences themselves -- "values have:" reported a key called "have"
    # -- which is exactly the kind of checker that reports a problem
    # nobody has.
    keys = re.compile(r"^(?:\s*|.*,\s*)([a-zA-Z][a-zA-Z0-9_]*)\s*:",
                      re.MULTILINE)

    def key_set(block: str) -> set[str]:
        found = set()
        for line in block.splitlines():
            for part in line.split(","):
                match = re.match(r"\s*([a-zA-Z][a-zA-Z0-9_]*)\s*:", part)
                if match:
                    found.add(match.group(1))
        return found

    en_keys = key_set(english)
    bn_keys = key_set(bangla)
    return {"en": len(en_keys), "bn": len(bn_keys),
            "missing_in_bn": sorted(en_keys - bn_keys),
            "extra_in_bn": sorted(bn_keys - en_keys),
            "type_enforced": "const bn: Strings" in source}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    everything = [row for path in FILES for row in literals(path)]
    rows, reviewed = [], []
    for row in everything:
        reason = REVIEWED.get((row["file"], row["text"]))
        if reason:
            reviewed.append({**row, "reason": reason})
        else:
            rows.append(row)
    per_file: dict[str, int] = {}
    for row in rows:
        per_file[row["file"]] = per_file.get(row["file"], 0) + 1

    report = {"parity": key_parity(), "per_file": per_file,
              "total": len(rows), "literals": rows,
              "reviewed_not_translatable": reviewed}

    if args.json:
        print(json.dumps(report, indent=1, ensure_ascii=False))
        return 0

    parity = report["parity"]
    print(f"key parity: en={parity['en']} bn={parity['bn']} "
          f"missing_in_bn={parity['missing_in_bn'] or 'none'} "
          f"type_enforced={parity['type_enforced']}")
    print(f"untranslated string candidates: {len(rows)}")
    for name in sorted(per_file, key=lambda n: -per_file[n]):
        print(f"  {name}: {per_file[name]}")
    for row in rows:
        print(f"    {row['file']}:{row['line']} [{row['kind']}] {row['text']}")
    print(f"reviewed, not translatable: {len(reviewed)}")
    for row in reviewed:
        print(f"    {row['file']}:{row['line']} {row['text']} "
              f"-- {row['reason']}")
    # Parity is the failure condition; the candidate list is a worklist.
    return 1 if parity["missing_in_bn"] or parity["extra_in_bn"] else 0


if __name__ == "__main__":
    sys.exit(main())
