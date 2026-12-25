"""Shared safety rails for the REC-04 verification scripts.

Two REC-03 scripts had defects the architect review named, and both are the
kind that only bite when something else has already gone wrong -- which is
exactly when a verification script must not make things worse.

Unsafe recursive cleanup
    ``recovery_drill.py`` took its working directory from the configurable
    ``SCANER_DRILL_ROOT`` and then ran ``shutil.rmtree`` over it, twice,
    unconditionally. Pointing that variable at a directory that already held
    something -- a typo, an inherited value, a drive root -- would remove it.
    Here a run gets a directory it *created*, under a unique name, carrying an
    ownership marker; cleanup validates all of that first, and will not touch
    a directory it did not create.

Non-loopback targets
    ``verify_core_workflow.py`` accepted any ``--base`` URL. A verification run
    that can be pointed at a non-local host can send synthetic identity data
    off the machine, and can report PASS against something that is not the
    build under test. Only loopback is accepted.
"""
from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import tempfile
from pathlib import Path
from urllib.parse import urlparse

#: Written inside every directory these helpers create.
OWNERSHIP_MARKER = ".scaner-rec04-scratch"

_MARKER_TEXT = (
    "Created by a SCANER REC-04 verification script as a disposable synthetic\n"
    "workspace. Its presence is what authorises automatic deletion. Do not\n"
    "copy this file into a directory you want to keep.\n"
)


class UnsafePath(RuntimeError):
    """A path was refused because deleting or using it would be unsafe."""


def make_scratch(label: str, *, base: str | os.PathLike | None = None) -> Path:
    """Create and return a uniquely named directory this run owns.

    ``base`` only chooses *where*; the directory itself is always created here
    with a unique name, so an existing directory is never adopted.
    """
    parent = Path(base) if base else Path(
        os.environ.get("SCANER_SCRATCH_ROOT") or tempfile.gettempdir())
    parent.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=f"scaner-rec04-{label}-",
                                 dir=str(parent)))
    (path / OWNERSHIP_MARKER).write_text(_MARKER_TEXT, encoding="utf-8")
    return path


def is_owned(path: Path, *, created: Path | None = None) -> bool:
    """True only for a directory these helpers created and still own."""
    try:
        resolved = Path(path).resolve(strict=True)
    except OSError:
        return False
    if not resolved.is_dir() or resolved.is_symlink():
        return False
    if not (resolved / OWNERSHIP_MARKER).is_file():
        return False
    if created is not None and resolved != Path(created).resolve():
        return False
    # A root or a drive letter can never be a scratch directory, whatever
    # markers it happens to carry.
    if resolved.parent == resolved or len(resolved.parts) <= 2:
        return False
    return True


def cleanup_scratch(path: Path | None, *, keep: bool = False) -> str:
    """Remove a directory, but only after proving this run created it."""
    if path is None:
        return "nothing to clean up"
    path = Path(path)
    if keep:
        return f"kept at {path}"
    if not path.exists():
        return "already gone"
    if not is_owned(path, created=path):
        raise UnsafePath(
            f"refusing to remove {path}: it does not carry this run's "
            f"{OWNERSHIP_MARKER} marker, so this script did not create it")
    shutil.rmtree(path, ignore_errors=True)
    return f"removed {path}"


def contained(child: Path, parent: Path) -> Path:
    """Return ``child`` resolved, having proved it is inside ``parent``."""
    parent_resolved = Path(parent).resolve()
    candidate = Path(child)
    resolved = candidate.resolve() if candidate.exists() else \
        (Path(candidate).parent.resolve() / candidate.name
         if Path(candidate).parent.exists() else candidate)
    if resolved != parent_resolved and parent_resolved not in resolved.parents:
        raise UnsafePath(f"{resolved} is outside {parent_resolved}")
    return resolved


def require_loopback(url: str) -> str:
    """Return ``url`` if it addresses this machine's loopback, else refuse."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafePath(f"unsupported scheme in {url!r}")
    host = parsed.hostname or ""
    if not host:
        raise UnsafePath(f"no host in {url!r}")
    if host == "localhost":
        return url
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # A name, not an address. Resolve it and require every answer to be
        # loopback, so a name that merely looks local cannot slip through.
        try:
            answers = socket.getaddrinfo(host, None)
        except socket.gaierror as exc:
            raise UnsafePath(f"cannot resolve {host!r}: {exc}") from None
        addresses = {info[4][0] for info in answers}
        if not addresses or not all(
                ipaddress.ip_address(a).is_loopback for a in addresses):
            raise UnsafePath(
                f"{host!r} resolves to {sorted(addresses)}, which is not "
                "loopback. A verification run must target only this machine.")
        return url
    if not address.is_loopback:
        raise UnsafePath(
            f"{host} is not a loopback address. A verification run must "
            "target only this machine: pointing it elsewhere can send "
            "synthetic identity data off the machine and can report PASS "
            "against a build that is not the one under test.")
    return url
