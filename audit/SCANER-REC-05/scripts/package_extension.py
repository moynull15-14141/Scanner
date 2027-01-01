"""Build and validate the loadable extension package.

The source tree keeps the synthetic pages, the native host and the test suite
next to the extension, none of which belong in what a browser loads. This
copies only the extension's own files, then checks the manifest against what
the browser will require of it -- so a packaging mistake is caught here rather
than as a silent load failure in the middle of a verification run.
"""
import hashlib
import json
import os
import pathlib
import shutil
import sys

SOURCE = pathlib.Path(__file__).resolve().parents[3] / "src" / "app" / "extension"
FILES = ["manifest.json", "background.js", "content.js", "fields.js",
         "field-registry.generated.js",
         "popup.html", "popup.js", "popup.css", "aliases.json"]


def extension_id(path):
    """The id a browser will give an unpacked extension at this path.

    Chromium derives it deterministically: SHA-256 over the absolute path --
    as UTF-16LE on Windows -- with each of the first 32 hex digits mapped onto
    a..p. Computing it rather than hardcoding it matters because the native
    host's manifest names exactly one origin: build the package somewhere else
    and the host will correctly refuse the extension that loads.
    """
    path = str(pathlib.Path(path).resolve())
    encoding = "utf-16-le" if os.name == "nt" else "utf-8"
    digest = hashlib.sha256(path.encode(encoding)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


def build(target):
    target = pathlib.Path(target)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    copied = []
    for name in FILES:
        source = SOURCE / name
        if not source.exists():
            raise SystemExit(f"missing extension file: {source}")
        shutil.copy2(source, target / name)
        copied.append((name, source.stat().st_size))
    return target, copied


def validate(target):
    """Checks that correspond to how a browser actually loads this."""
    problems = []
    target = pathlib.Path(target)
    manifest = json.loads((target / "manifest.json").read_text())

    if manifest.get("manifest_version") != 3:
        problems.append("manifest_version must be 3")

    worker = manifest.get("background", {}).get("service_worker")
    if not worker:
        problems.append("no background service worker declared")
    elif not (target / worker).exists():
        problems.append(f"service worker {worker} is not in the package")

    popup = manifest.get("action", {}).get("default_popup")
    if popup and not (target / popup).exists():
        problems.append(f"popup {popup} is not in the package")

    # Every local script the popup pulls in must be present, or the panel
    # loads with pieces of itself missing and no error the operator can see.
    if popup:
        html = (target / popup).read_text()
        import re
        for src in re.findall(r'<script[^>]+src="([^"]+)"', html):
            if src.startswith(("http:", "https:", "//")):
                problems.append(f"popup loads remote code: {src}")
            elif not (target / src).exists():
                problems.append(f"popup script {src} is not in the package")
        for href in re.findall(r'<link[^>]+href="([^"]+)"', html):
            if not (target / href).exists():
                problems.append(f"popup stylesheet {href} is missing")

    # Least privilege, section 5. Each of these would widen what a compromised
    # page or extension could reach.
    if manifest.get("host_permissions"):
        problems.append(
            f"host_permissions must be empty: {manifest['host_permissions']}")
    # Optional permissions are not granted at install, so declaring the two web
    # schemes keeps the extension with no site access until a person grants one
    # origin. What must not appear is a pattern that asks for everything in one
    # grant, or one that reaches local files.
    optional = manifest.get("optional_host_permissions", [])
    for pattern in optional:
        if pattern in ("<all_urls>", "*://*/*"):
            problems.append(
                f"optional_host_permissions must not offer {pattern} as a "
                "single grant covering every site")
        if pattern.startswith("file:"):
            problems.append(
                f"optional_host_permissions must not reach local files: "
                f"{pattern}")
    if not optional:
        problems.append(
            "optional_host_permissions is empty, so the panel cannot ask for "
            "access to a site and can only ever work for one toolbar click")
    for forbidden in ("<all_urls>", "webRequest", "cookies", "history",
                      "downloads", "debugger", "management", "proxy"):
        if forbidden in manifest.get("permissions", []):
            problems.append(f"permission {forbidden} is not least-privilege")
    if "nativeMessaging" not in manifest.get("permissions", []):
        problems.append("nativeMessaging permission is required by the design")

    csp = manifest.get("content_security_policy", {}).get("extension_pages", "")
    if "script-src 'self'" not in csp:
        problems.append("CSP must restrict script-src to 'self'")
    if "connect-src 'none'" not in csp:
        problems.append(
            "CSP must set connect-src 'none': the extension reaches SCANER "
            "through the native host, never the network")
    if "unsafe-eval" in csp or "unsafe-inline" in csp:
        problems.append("CSP allows unsafe script execution")

    # No remote code anywhere in the package (section 5).
    import re
    for path in sorted(target.rglob("*")):
        if path.suffix in (".js", ".html"):
            text = path.read_text(errors="replace")
            for url in re.findall(r'https?://[^\s"\'<>)]+', text):
                if "localhost" in url or "127.0.0.1" in url:
                    continue
                problems.append(f"{path.name} references a remote URL: {url}")
    return manifest, problems


def build_verification(target, origin):
    """Build a package identical to the shipped one but for a pre-granted host.

    Why this exists, stated plainly so the evidence can be read correctly.

    The shipped extension declares no host access. It asks for one origin at a
    time, at the moment the operator presses detect, through
    ``chrome.permissions.request``. That is the right design -- nothing is
    granted at install, the grant is per site, and the browser's own extensions
    page shows and revokes it -- and it is what the operator gets.

    It is also undriveable. The grant arrives through a native permission
    bubble drawn by the browser chrome, which the DevTools protocol cannot see
    or click, and the record of a grant lives in an HMAC-protected preferences
    file that cannot be seeded. ``chrome.action.openPopup`` does not count as a
    user invocation, so it does not confer ``activeTab`` either.

    So the runtime verification loads this variant, whose ONLY difference from
    the shipped package is that the one synthetic test origin has moved from
    ``optional_host_permissions`` to ``host_permissions``. Every file of code
    is byte-identical; the content security policy, the API permissions and the
    absence of remote code are unchanged. What differs is the moment the grant
    happens, not what the extension may do with it -- and the grant here is
    narrower than anything a person could approve in the dialog, being a single
    loopback origin with a port.

    The shipped request path is verified separately, by observing that it does
    block pending the operator's decision.
    """
    target = pathlib.Path(target)
    build(target)
    manifest_path = target / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["host_permissions"] = [origin]
    manifest["optional_host_permissions"] = [
        p for p in manifest.get("optional_host_permissions", [])]
    manifest["name"] = manifest["name"] + " (verification build)"
    manifest["description"] = (
        "Verification build: identical to the shipped package except that the "
        "synthetic test origin " + origin + " is granted at load instead of "
        "being requested from the operator. Not for distribution.")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return target, manifest


#: Manifest keys the verification build is allowed to differ in. Anything else
#: differing means the two packages are not the same extension, and the runtime
#: evidence would not be about the shipped one.
ALLOWED_MANIFEST_DELTA = {"host_permissions", "name", "description"}


def differences(shipped, verification):
    """Exactly how the two packages differ, for the evidence record.

    Code is compared byte for byte; the manifest is compared key by key,
    because it is meant to differ and the question is only *where*.
    """
    shipped, verification = pathlib.Path(shipped), pathlib.Path(verification)
    changed_files, identical = [], []
    for name in FILES:
        if name == "manifest.json":
            continue
        a, b = (shipped / name), (verification / name)
        if not a.exists() or not b.exists():
            changed_files.append({"file": name, "difference": "missing"})
        elif a.read_bytes() == b.read_bytes():
            identical.append(name)
        else:
            changed_files.append({"file": name, "difference": "content"})

    left = json.loads((shipped / "manifest.json").read_text())
    right = json.loads((verification / "manifest.json").read_text())
    manifest_delta = sorted(
        key for key in set(left) | set(right)
        if left.get(key) != right.get(key))
    unexpected = [k for k in manifest_delta if k not in ALLOWED_MANIFEST_DELTA]
    return {
        "identical_files": identical,
        "changed_files": changed_files,
        "manifest_keys_that_differ": manifest_delta,
        "unexpected_manifest_differences": unexpected,
        "shipped_host_permissions": left.get("host_permissions"),
        "verification_host_permissions": right.get("host_permissions"),
        "identical": not changed_files and not unexpected,
    }


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else str(
        pathlib.Path(__file__).resolve().parents[1] / "package")
    built, copied = build(target)
    manifest, problems = validate(built)
    print(f"package: {built}")
    for name, size in copied:
        print(f"  {name:16} {size:>7} bytes")
    print(f"name:    {manifest['name']} {manifest['version']}")
    print(f"permissions: {', '.join(manifest.get('permissions', []))}")
    print(f"host_permissions: {manifest.get('host_permissions')}")
    if problems:
        print("\nPACKAGE INVALID")
        for problem in problems:
            print(f"  - {problem}")
        raise SystemExit(1)
    print("\nPACKAGE VALID")
