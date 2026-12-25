"""canonical platform-independent storage keys (F-DATA-007)

Converts every recorded storage key to the canonical relative-POSIX form, so a
vault written on Windows verifies and restores on POSIX and vice versa.

Only the *spelling* of the key changes. Ciphertext files are not moved,
re-encrypted or renamed, and document IDs, version numbers, hashes and
provenance are untouched: on disk the path ``vault\\ws\\doc\\v.enc`` and
``vault/ws/doc/v.enc`` already denote the same file on both platforms, because
Windows accepts forward slashes. The migration therefore cannot orphan an
object.

Rows whose key cannot be made canonical (absolute path, traversal, blank) are
deliberately left untouched and reported, rather than rewritten into a
plausible-looking key that might point somewhere else. Leaving them visibly
broken is safer than silently inventing a target.

Revision ID: a1b2c3d4e5f6
Revises: 25ea77d00143
"""
import sys
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "a1b2c3d4e5f6"
down_revision = "25ea77d00143"
branch_labels = None
depends_on = None

# (table, column) pairs holding a storage key.
TARGETS = [
    ("document_versions", "storage_key"),
    ("ocr_results", "raw_storage_key"),
    ("ocr_results", "corrected_storage_key"),
    ("extraction_results", "storage_key"),
    ("extraction_results", "decisions_storage_key"),
    ("identity_results", "storage_key"),
    ("identity_results", "verification_storage_key"),
]


def _normalizer():
    """Load the canonical normaliser, with an equivalent inline fallback.

    Alembic may run with the package not importable (for example a bare
    ``alembic upgrade`` from a checkout). The fallback mirrors
    ``core.storage_keys.normalize`` for exactly the cases this migration can
    encounter, and refuses anything it cannot make safe.
    """
    try:
        from scaner.core.storage_keys import UnsafeStorageKey, normalize
        return normalize, UnsafeStorageKey
    except Exception:  # pragma: no cover - exercised only without the package
        src = Path(__file__).resolve().parents[2] / "src"
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))
        try:
            from scaner.core.storage_keys import UnsafeStorageKey, normalize
            return normalize, UnsafeStorageKey
        except Exception:
            import posixpath
            import unicodedata

            class UnsafeStorageKey(ValueError):
                pass

            def normalize(raw):
                text = unicodedata.normalize("NFC", str(raw)).strip()
                if not text or "\x00" in text:
                    raise UnsafeStorageKey("empty or NUL-bearing key")
                if text[:1] in ("/", "\\") or (len(text) > 1 and text[1] == ":"):
                    raise UnsafeStorageKey("absolute key")
                parts = [p for p in text.replace("\\", "/").split("/") if p]
                if not parts or any(p in (".", "..") for p in parts):
                    raise UnsafeStorageKey("traversal or empty key")
                return posixpath.join(*parts)

            return normalize, UnsafeStorageKey


def _rewrite(forward: bool) -> None:
    normalize, UnsafeStorageKey = _normalizer()
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    changed = skipped = 0

    for table, column in TARGETS:
        if table not in tables:
            continue
        if column not in {c["name"] for c in inspector.get_columns(table)}:
            continue
        rows = bind.execute(sa.text(
            f"SELECT id, {column} AS k FROM {table} "  # noqa: S608 - fixed identifiers
            f"WHERE {column} IS NOT NULL AND {column} != ''")).fetchall()
        for row in rows:
            original = row.k
            try:
                target = normalize(original)
            except UnsafeStorageKey:
                skipped += 1
                print(f"  ! {table}.{column} id={row.id}: left unchanged, "
                      f"key is not safely convertible")
                continue
            if forward:
                new_value = target
            else:
                # Downgrade restores the platform spelling this host would
                # have written, so the older code path finds its files.
                new_value = target.replace("/", "\\") if sys.platform == "win32" \
                    else target
            if new_value != original:
                bind.execute(
                    sa.text(f"UPDATE {table} SET {column} = :v "  # noqa: S608
                            f"WHERE id = :i"),
                    {"v": new_value, "i": row.id})
                changed += 1

    print(f"storage keys rewritten: {changed} changed, {skipped} skipped")


def upgrade() -> None:
    _rewrite(forward=True)


def downgrade() -> None:
    _rewrite(forward=False)
