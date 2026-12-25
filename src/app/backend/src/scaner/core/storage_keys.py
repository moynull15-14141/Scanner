"""Canonical, platform-independent storage keys for vault objects.

Resolves F-DATA-007.

A *storage key* is the identity of a stored ciphertext object, recorded in the
database and in backup manifests. It must mean the same thing on every
platform, because a vault written on Windows has to verify and restore on
POSIX and vice versa.

Before this module, ``documents/service.py`` recorded
``str(path.relative_to(data_dir))``. On Windows that yields backslashes
(``vault\\ws\\doc\\v.enc``) while ``zipfile`` normalises archive names to
forward slashes, so every backup entry mismatched its manifest and
``backup_verify`` returned ``verified=false`` for the whole archive. The same
divergence made a vault non-portable between platforms.

The canonical form is a **relative POSIX path**:

* forward slashes only, on every platform;
* no leading slash, no drive letter, no UNC prefix;
* no ``.`` or ``..`` segment;
* no empty segment, no trailing slash;
* NFC-normalised, so two spellings of the same name cannot denote two objects.

``resolve`` is the only supported way to turn a key back into a filesystem
path. It re-validates the key and confirms the result stays inside the data
directory, so a hostile or corrupted key (absolute path, traversal, archive
entry crafted to escape) cannot reach outside the vault.
"""
from __future__ import annotations

import posixpath
import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

MAX_KEY_LENGTH = 300  # matches the mapped_column(String(300)) width

#: Segments Windows refuses as file names regardless of extension.
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class UnsafeStorageKey(ValueError):
    """A storage key is absolute, escapes the vault, or is otherwise unusable."""


def _segments(raw: str) -> list[str]:
    """Split a key or path-like string into segments, accepting either separator.

    Legacy rows may hold either spelling, so both are accepted on input. Only
    the canonical spelling is ever produced on output.
    """
    text = unicodedata.normalize("NFC", str(raw)).strip()
    if not text:
        raise UnsafeStorageKey("storage key is empty")
    if "\x00" in text:
        raise UnsafeStorageKey("storage key contains a NUL byte")

    # Reject anything anchored: drive letters, UNC prefixes, leading slashes.
    if PureWindowsPath(text).is_absolute() or PurePosixPath(text).is_absolute():
        raise UnsafeStorageKey(f"storage key must be relative: {text!r}")
    if text[:1] in ("/", "\\"):
        raise UnsafeStorageKey(f"storage key must be relative: {text!r}")
    if len(text) > 1 and text[1] == ":":
        raise UnsafeStorageKey(f"storage key must not carry a drive: {text!r}")

    parts = [p for p in text.replace("\\", "/").split("/") if p != ""]
    if not parts:
        raise UnsafeStorageKey(f"storage key has no segments: {text!r}")
    for part in parts:
        if part in (".", ".."):
            raise UnsafeStorageKey(f"storage key contains {part!r}: {text!r}")
        if part.rstrip(" .") == "":
            raise UnsafeStorageKey(f"storage key has a blank segment: {text!r}")
        if part.split(".")[0].upper() in _WINDOWS_RESERVED:
            raise UnsafeStorageKey(
                f"storage key uses a reserved name {part!r}: {text!r}")
    return parts


def normalize(raw: str) -> str:
    """Return the canonical form of a key that may use either separator.

    This is the migration primitive: it converts a legacy Windows-spelled key
    to the canonical spelling without touching the filesystem, and is a no-op
    for keys that are already canonical.
    """
    key = posixpath.join(*_segments(raw))
    if len(key) > MAX_KEY_LENGTH:
        raise UnsafeStorageKey(
            f"storage key exceeds {MAX_KEY_LENGTH} characters: {len(key)}")
    return key


def is_canonical(raw: str) -> bool:
    """True when ``raw`` is already in canonical form."""
    try:
        return normalize(raw) == str(raw)
    except UnsafeStorageKey:
        return False


def from_path(path: Path | str, base: Path | str) -> str:
    """Build a canonical key for ``path`` expressed relative to ``base``.

    Both are resolved first so that symlinks, ``..`` and short/long Windows
    spellings cannot produce a key that escapes ``base``.
    """
    base_resolved = Path(base).resolve()
    target = Path(path)
    if not target.is_absolute():
        target = base_resolved / target
    target = target.resolve()
    try:
        relative = target.relative_to(base_resolved)
    except ValueError as exc:
        raise UnsafeStorageKey(
            f"path is outside the data directory: {target}") from exc
    return normalize(relative.as_posix())


def resolve(key: str, base: Path | str) -> Path:
    """Turn a storage key back into an absolute path inside ``base``.

    Validates the key and confirms containment after resolution, so a crafted
    key cannot escape the vault even if it survived into the database or
    arrived inside an untrusted archive.
    """
    base_resolved = Path(base).resolve()
    candidate = base_resolved.joinpath(*_segments(key))

    # Resolve without requiring existence, then confirm containment. A
    # purely lexical check would miss a symlink pointing out of the vault.
    resolved = Path.resolve(candidate)
    if resolved != base_resolved and base_resolved not in resolved.parents:
        raise UnsafeStorageKey(
            f"storage key escapes the data directory: {key!r}")
    return resolved


def archive_name(key: str, prefix: str = "vault") -> str:
    """The archive member name for a storage key.

    ``zipfile`` normalises separators to ``/`` when writing, so the manifest
    must record exactly this spelling for verification to be meaningful.
    """
    return posixpath.join(prefix, normalize(key))


def key_from_archive_name(name: str, prefix: str = "vault") -> str:
    """Inverse of :func:`archive_name`, validating the member name.

    Archive members are untrusted input: a malicious archive can name an entry
    ``vault/../../escape`` ("zip slip"). ``normalize`` rejects such a name
    before it is ever joined to a directory.
    """
    cleaned = normalize(name)
    marker = prefix + "/"
    if not cleaned.startswith(marker):
        raise UnsafeStorageKey(
            f"archive member is outside {prefix!r}: {name!r}")
    return normalize(cleaned[len(marker):])
