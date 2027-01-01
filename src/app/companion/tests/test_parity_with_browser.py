"""The browser and the desktop must reach the same verdict on the same label.

The registry parity test in the backend suite proves the two clients read one
table. This one proves they *use* it the same way: the labels below are put
through the real browser matcher (``fields.js``, under Node) and the real
desktop matcher (``companion.adapter``), and the two answers are compared.

If Node is not on the machine the test is skipped rather than passed — a
skipped parity test is honest, a passing one that checked nothing is not.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from companion import adapter

ROOT = Path(__file__).resolve().parents[2]
EXTENSION = ROOT / "extension"

#: Labels chosen to cover each confidence tier, both languages, the generic
#: discount, every disqualifier and the prohibited categories.
LABELS = [
    "Full name", "পুরো নাম", "Given name", "Surname", "Name",
    "Company name", "username", "Father's name", "Mother's name",
    "Date of birth", "জন্ম তারিখ", "Date", "Passport number",
    "Passport No.", "পাসপোর্ট নম্বর", "National ID number", "NID",
    "Date of issue", "Date of expiry", "Issuing authority", "Place of issue",
    "Nationality", "Email address", "Mobile number", "Phone",
    "Present address", "Permanent address", "Postcode", "Gender",
    "Marital status", "Occupation", "Password", "Confirm password",
    "OTP", "CAPTCHA", "Signature", "I agree to the terms",
    "Something nobody mapped", "",
]


def _browser_matches() -> dict:
    node = shutil.which("node")
    if not node:                                           # pragma: no cover
        pytest.skip("Node is not installed; browser parity not measured")
    script = """
const fs = require('fs');
const vm = require('vm');
const root = process.argv[1];
const labels = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const sandbox = {module: {exports: {}}, console};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
for (const file of ['field-registry.generated.js', 'fields.js']) {
  vm.runInContext(fs.readFileSync(root + '/' + file, 'utf8'), sandbox,
                  {filename: file});
}
const fields = sandbox.module.exports;
if (!fields.REGISTRY_LOADED) {
  throw new Error('the browser did not load the shared field registry');
}
const out = {registryVersion: fields.REGISTRY_VERSION, labels: {}};
for (const label of labels) {
  const signals = label ? [{kind: 'label', text: fields.normalise(label)}] : [];
  const m = fields.matchSignals(signals, '');
  out.labels[label] = {
    sourceKey: m.sourceKey === undefined ? null : m.sourceKey,
    confidence: m.confidence,
    ambiguous: !!m.ambiguous,
  };
}
process.stdout.write(JSON.stringify(out));
"""
    # The labels travel through a UTF-8 file, not argv: the Windows console
    # code page would mangle the Bangla ones, and a parity test that quietly
    # compared mangled labels would prove nothing.
    with tempfile.TemporaryDirectory() as folder:
        labels_file = Path(folder) / "labels.json"
        labels_file.write_text(json.dumps(LABELS), encoding="utf-8")
        result = subprocess.run(
            [node, "-e", script, str(EXTENSION), str(labels_file)],
            capture_output=True, timeout=60)
    if result.returncode != 0:                             # pragma: no cover
        pytest.fail("the browser matcher could not be run:\n"
                    + result.stderr.decode("utf-8", "replace")[-2000:])
    return json.loads(result.stdout.decode("utf-8"))


@pytest.fixture(scope="module")
def browser():
    return _browser_matches()


def test_both_clients_load_the_same_registry_version(browser):
    assert browser["registryVersion"] == adapter.registry_version()


def test_the_same_label_maps_to_the_same_field_on_both_surfaces(browser):
    differences = []
    for label in LABELS:
        theirs = browser["labels"][label]["sourceKey"]
        ours = adapter.match_control(adapter.SyntheticControl(label))[
            "source_key"]
        if (theirs or None) != (ours or None):
            differences.append((label, theirs, ours))
    assert differences == [], (
        "browser and desktop disagree on: "
        + "; ".join(f"{label!r} browser={b!r} desktop={d!r}"
                    for label, b, d in differences))


def test_the_same_label_gets_the_same_confidence_on_both_surfaces(browser):
    differences = []
    for label in LABELS:
        theirs = round(float(browser["labels"][label]["confidence"] or 0), 4)
        ours = round(float(adapter.match_control(
            adapter.SyntheticControl(label))["confidence"] or 0), 4)
        if abs(theirs - ours) > 1e-4:
            differences.append((label, theirs, ours))
    assert differences == [], (
        "confidence differs on: "
        + "; ".join(f"{label!r} browser={b} desktop={d}"
                    for label, b, d in differences))


def test_ambiguity_is_called_the_same_way_on_both_surfaces(browser):
    differences = [
        (label, browser["labels"][label]["ambiguous"],
         adapter.match_control(adapter.SyntheticControl(label))["ambiguous"])
        for label in LABELS
        if bool(browser["labels"][label]["ambiguous"]) != bool(
            adapter.match_control(adapter.SyntheticControl(label))[
                "ambiguous"])]
    assert differences == []
