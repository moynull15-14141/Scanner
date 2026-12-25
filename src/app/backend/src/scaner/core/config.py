import os
from dataclasses import dataclass, field
from pathlib import Path

from scaner.core import paths


def _env_str(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _resolve_db_key() -> str | None:
    """SCANER_DB_KEY, else the DPAPI-protected database key store.

    Precedence mirrors the master key's (see ``crypto.PROVIDER_ORDER``): an
    explicit environment value always wins, so an operator can override the
    machine store deliberately; otherwise the key comes from the DPAPI store,
    which is how a production Windows install keeps it off the environment.

    This NEVER creates a key. Minting a database key over a database already
    encrypted under another one would make it permanently unreadable, so key
    creation is always an explicit, separate act.
    """
    explicit = os.environ.get("SCANER_DB_KEY")
    if explicit:
        return explicit
    try:
        from scaner.core.crypto import OSKeystoreProvider
        provider = OSKeystoreProvider()
        if provider.available() and provider.has_stored_db_key():
            return provider.db_key(create=False)
    except Exception:
        # A keystore that cannot be read must not crash configuration; the
        # absence of a key is then handled by validate(), which fails closed.
        return None
    return None


@dataclass
class Settings:
    """Runtime configuration.

    Every field resolves its environment variable through ``default_factory``,
    so values are read when a ``Settings`` instance is constructed rather than
    when this module is first imported. Resolves F-ARCH-001 (dataclass field
    defaults captured the environment at import time, so variables set
    afterwards were silently ignored and tooling observed stale configuration).

    The data directory comes from ``scaner.core.paths``, the single resolver
    shared with the Alembic environment and the launcher (F-PKG-003).
    """

    env: str = field(
        default_factory=lambda: _env_str("SCANER_ENV", "development"))
    data_dir: Path = field(default_factory=paths.resolve_data_dir)
    db_key: str | None = field(default_factory=_resolve_db_key)
    allow_plaintext_synthetic: bool = field(
        default_factory=lambda:
        os.environ.get("SCANER_ALLOW_PLAINTEXT_SYNTHETIC") == "1")
    host: str = field(
        default_factory=lambda: _env_str("SCANER_HOST", "127.0.0.1"))
    port: int = field(
        default_factory=lambda: int(_env_str("SCANER_PORT", "8765")))
    session_hours: int = 12

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scaner.db"

    @property
    def encryption_mode(self) -> str:
        if self.db_key:
            return "sqlcipher"
        return "plaintext_synthetic_development_only"

    def reload(self) -> "Settings":
        """Re-read the environment into this instance, in place.

        Mutates rather than rebinds so that modules which did
        ``from scaner.core.config import settings`` observe the new values.
        """
        fresh = Settings()
        self.__dict__.update(fresh.__dict__)
        return self

    @property
    def db_key_source(self) -> str:
        """Where the database key came from. Reported, never guessed."""
        if not self.db_key:
            return "none"
        if os.environ.get("SCANER_DB_KEY"):
            return "environment"
        return "os_keystore"

    def validate(self) -> None:
        if not self.db_key:
            if self.env == "production":
                raise RuntimeError(
                    "No database key is available. Set SCANER_DB_KEY, or "
                    "install one in the DPAPI key store. Production has no "
                    "plaintext fallback."
                )
            if not self.allow_plaintext_synthetic:
                raise RuntimeError(
                    "No database key configured (neither SCANER_DB_KEY nor a "
                    "DPAPI-protected db-key.dpapi). For synthetic development "
                    "only, set SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1."
                )


settings = Settings()
