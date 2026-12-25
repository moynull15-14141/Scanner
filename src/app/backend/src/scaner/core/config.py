import os
from dataclasses import dataclass, field
from pathlib import Path

from scaner.core import paths


def _env_str(name: str, default: str) -> str:
    return os.environ.get(name, default)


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
    db_key: str | None = field(
        default_factory=lambda: os.environ.get("SCANER_DB_KEY"))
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

    def validate(self) -> None:
        if not self.db_key:
            if self.env == "production":
                raise RuntimeError(
                    "SCANER_DB_KEY is required in production; "
                    "plaintext fallback is not available."
                )
            if not self.allow_plaintext_synthetic:
                raise RuntimeError(
                    "No SCANER_DB_KEY configured. For synthetic development "
                    "only, set SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1."
                )


settings = Settings()
