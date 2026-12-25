import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Settings:
    env: str = os.environ.get("SCANER_ENV", "development")
    data_dir: Path = Path(os.environ.get("SCANER_DATA_DIR", "data"))
    db_key: str | None = os.environ.get("SCANER_DB_KEY")
    allow_plaintext_synthetic: bool = (
        os.environ.get("SCANER_ALLOW_PLAINTEXT_SYNTHETIC") == "1"
    )
    host: str = os.environ.get("SCANER_HOST", "127.0.0.1")
    port: int = int(os.environ.get("SCANER_PORT", "8765"))
    session_hours: int = 12

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scaner.db"

    @property
    def encryption_mode(self) -> str:
        if self.db_key:
            return "sqlcipher"
        return "plaintext_synthetic_development_only"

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
