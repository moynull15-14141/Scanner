"""REC-06: one field registry, proven to be one.

F-DOC-001 was three alias tables -- the browser matcher's, the extraction
vocabulary's and the desktop adapter's -- that nothing kept in step. Merging
them into ``src/shared/field-registry.json`` only helps if the copies that
remain are provably copies, so these tests compare what each surface actually
uses against the registry itself.

The browser's copy is generated rather than read at runtime, because the
matcher runs inside the page and needs its table synchronously. That is the
one place a second source could creep back in, so the check that regenerating
produces no diff is the load-bearing test in this file.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402

from scaner.core import field_registry  # noqa: E402
from scaner.modules.extraction import engine  # noqa: E402

ROOT = Path(__file__).resolve().parents[4]
SHARED = ROOT / "src" / "shared"
GENERATOR = SHARED / "generate_field_artifacts.py"
BROWSER_JS = ROOT / "src" / "app" / "extension" / "field-registry.generated.js"
COMPANION_JSON = ROOT / "src" / "app" / "companion" / "aliases.json"


def browser_tables() -> dict:
    """The object the generated module assigns, read back out of the file."""
    text = BROWSER_JS.read_text("utf-8")
    match = re.search(r"root\.ScanerFieldRegistry = (\{.*?\});\n",
                      text, re.S)
    assert match, "the generated module does not assign ScanerFieldRegistry"
    return json.loads(match.group(1))


def test_the_generated_artifacts_are_current():
    """The only thing standing between one source and two.

    If this fails, somebody edited a generated file or the registry without
    regenerating, and the surfaces have started to disagree again.
    """
    result = subprocess.run(
        [sys.executable, str(GENERATOR), "--check"],
        capture_output=True, text=True)
    assert result.returncode == 0, (
        f"generated field artifacts are stale:\n{result.stdout}\n"
        f"{result.stderr}")


def test_the_browser_and_python_see_the_same_aliases():
    tables = browser_tables()
    assert tables["aliases"] == field_registry.all_aliases()


def test_the_browser_and_python_see_the_same_levels():
    tables = browser_tables()
    for key in field_registry.fields():
        assert tables["levels"][key] == field_registry.level(key), key


def test_the_browser_and_python_see_the_same_document_types():
    tables = browser_tables()
    for key, permitted in tables["documentTypes"].items():
        assert permitted == field_registry.permitted_document_types(key), key
    # And nothing person-level leaked into the document table.
    for key in tables["documentTypes"]:
        assert field_registry.is_document_field(key), key


def test_the_companion_reads_the_registry_rather_than_a_table():
    """The desktop adapter must not carry its own alias list.

    Reading the registry file is what makes desktop and browser agree; a
    literal table here is how they stopped agreeing last time.
    """
    sys.path.insert(0, str(ROOT / "src" / "app"))
    from companion import adapter

    assert adapter.registry_version() == field_registry.version()
    assert adapter.aliases("full_name") == field_registry.aliases("full_name")
    source = (ROOT / "src" / "app" / "companion" / "adapter.py").read_text(
        "utf-8")
    assert "ALIASES = {" not in source, \
        "the companion has grown its own alias table again"


def test_the_companion_alias_file_matches_the_registry():
    data = json.loads(COMPANION_JSON.read_text("utf-8"))
    assert data["_registry_version"] == field_registry.version()
    for key, aliases in data.items():
        if key.startswith("_"):
            continue
        assert aliases == field_registry.aliases(key), key


def test_the_extraction_vocabulary_knows_every_registry_alias():
    """The backend's third copy, now derived.

    Each schema keeps its own field set and its document-type-specific labels;
    what it may not do is know a *narrower* set of aliases than the registry
    for a key it declares, because then the same label would be understood by
    the browser and missed by extraction.
    """
    for schema in engine.BUILTIN_SCHEMAS.values():
        for entry in schema["fields"]:
            expected = field_registry.aliases(entry["id"])
            if not expected:
                continue
            missing = [a for a in expected if a not in entry["aliases"]]
            assert not missing, (
                f"{schema['id']}.{entry['id']} is missing {missing}")


def test_document_level_keys_agree_across_every_surface():
    """The classification the addendum turns on, checked everywhere it lives."""
    document_keys = {key for key in field_registry.fields()
                     if field_registry.is_document_field(key)}
    assert document_keys == {"document_number", "issue_date", "expiry_date",
                             "issuing_authority", "place_of_issue"}

    tables = browser_tables()
    assert {k for k, v in tables["levels"].items() if v == "document"} == \
        document_keys

    for schema in engine.BUILTIN_SCHEMAS.values():
        for entry in schema["fields"]:
            if entry["id"] in document_keys:
                assert entry.get("registry_level") == "document", \
                    f"{schema['id']}.{entry['id']}"


@pytest.mark.parametrize("key,document_type,permitted", [
    ("expiry_date", "nid_like", False),
    ("expiry_date", "passport_like", True),
    ("issue_date", "nid_like", False),
    ("document_number", "nid_like", True),
    ("document_number", "passport_like", True),
    ("place_of_issue", "nid_like", False),
])
def test_document_type_rules_are_data_not_code(key, document_type, permitted):
    assert field_registry.accepts_document_type(key, document_type) is permitted
