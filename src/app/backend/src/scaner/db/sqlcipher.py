"""SQLCipher keying, assertion and key-disclosure containment.

Resolves F-SEC-005 and F-SEC-006.

F-SEC-005 -- ``make_engine`` set ``PRAGMA key`` and never checked that the
database actually opened encrypted. A misconfiguration (SQLCipher silently
absent, a plaintext file opened with a key, a wrong key on an empty file)
could pass unnoticed. :func:`assert_encrypted` now confirms ``cipher_version``
is reported and that the database is readable under the supplied key, and runs
an integrity check on first connect, failing closed.

F-SEC-006 -- the key was interpolated into SQL text with an f-string. Quotes
were escaped, so injection was mitigated, but the key could still surface in
statement logs, SQLAlchemy echo output and tracebacks.

``PRAGMA key`` **cannot** take a bound parameter: SQLCipher's parser rejects
``PRAGMA key = ?`` with a syntax error (verified against sqlcipher3 on this
machine), and the ``x'...'`` raw-key form would change key derivation and so
could not open an existing passphrase-keyed database. The key therefore has to
appear in statement text. What this module does instead is contain it:

* the keying statement is executed inside :func:`guard`, which replaces any
  exception with one that cannot carry the statement text;
* :func:`scrub` removes the key from arbitrary text before it is logged;
* the keyed connection is created with echo suppressed.
"""
from __future__ import annotations

import contextlib
import re

#: Replacement used wherever a key would otherwise appear.
REDACTION = "[REDACTED-DB-KEY]"


class SqlCipherError(RuntimeError):
    """A keying or assertion failure, carrying no key material."""


def escape(key: str) -> str:
    """Escape a key for single-quoted SQL text."""
    return key.replace("'", "''")


def scrub(text: object, key: str | None) -> str:
    """Remove ``key`` (and its escaped spelling) from ``text``."""
    rendered = str(text)
    if not key:
        return rendered
    for variant in (key, escape(key)):
        if variant:
            rendered = rendered.replace(variant, REDACTION)
    # Belt and braces: drop anything that still looks like a keying statement.
    return re.sub(r"(?i)pragma\s+(?:\w+\s+)?key\s*=\s*'[^']*'",
                  f"PRAGMA key = '{REDACTION}'", rendered)


@contextlib.contextmanager
def guard(key: str | None, what: str):
    """Run a keyed operation, converting failures into key-free errors.

    A SQLCipher driver exception normally includes the offending SQL. Allowing
    that to propagate would put the key into logs and tracebacks, which is
    precisely F-SEC-006.
    """
    try:
        yield
    except Exception as exc:
        raise SqlCipherError(
            f"{what} failed: {type(exc).__name__}: {scrub(exc, key)}"
        ) from None


def apply_key(conn, key: str) -> None:
    """Key a SQLCipher connection without leaking the key on failure."""
    with guard(key, "Applying the database key"):
        conn.execute(f"PRAGMA key = '{escape(key)}'")


def connect(db_path: str, key: str | None, *, integrity_check: bool = True):
    """Open a keyed SQLCipher connection, or a plain one when no key is set.

    Centralised so that every caller keys a connection the same way and no
    caller has to write ``PRAGMA key`` itself (F-SEC-006). The caller owns the
    returned connection and must close it.
    """
    import sqlcipher3

    conn = sqlcipher3.connect(db_path, check_same_thread=False)
    try:
        if key:
            apply_key(conn, key)
            assert_encrypted(conn, key, integrity_check=integrity_check)
        else:
            # No key configured: prove the file is readable as plain SQLite
            # rather than assuming it.
            with guard(None, "Reading the database schema"):
                conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except Exception:
        conn.close()
        raise
    return conn


def assert_encrypted(conn, key: str, *, integrity_check: bool = True) -> dict:
    """Confirm the connection really opened an encrypted database.

    Fails closed. Returns a measured report for diagnostics.
    """
    report: dict = {"cipher_version": None, "keyed": False,
                    "integrity_check": None}

    with guard(key, "Reading cipher_version"):
        row = conn.execute("PRAGMA cipher_version").fetchone()
    version = (row[0] if row else "") or ""
    if not str(version).strip():
        raise SqlCipherError(
            "The database driver reported no cipher_version, so this build "
            "has no SQLCipher support. Refusing to continue: data would be "
            "written unencrypted while appearing to be protected.")
    report["cipher_version"] = str(version).strip()

    # Readability under the key proves the key is correct: SQLCipher cannot
    # decrypt the schema page with a wrong key.
    with guard(key, "Verifying the database key"):
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    report["keyed"] = True

    if integrity_check:
        with guard(key, "Running the SQLCipher integrity check"):
            result = conn.execute("PRAGMA cipher_integrity_check").fetchall()
        problems = [str(r[0]) for r in (result or [])]
        if problems:
            raise SqlCipherError(
                "SQLCipher integrity check reported "
                f"{len(problems)} problem(s); refusing to continue.")
        report["integrity_check"] = "ok"

    return report
