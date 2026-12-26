"""Application settings, read from FINSIGHT_* environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FINSIGHT_", extra="ignore")

    db_path: str = "finsight.db"
    db_driver: Literal["sqlite", "sqlcipher"] = "sqlite"
    db_key: SecretStr | None = None
    cloud_ai_enabled: bool = False
    # Local-only AI assistant (Ollama). The host must be loopback; anything else is refused.
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "finsight-sft:2b"
    ai_timeout_seconds: int = Field(default=120, gt=0, le=600)
    # Signs access tokens; must be at least 32 bytes. Required to start the API.
    jwt_secret: SecretStr | None = None
    # One-time secret that must accompany POST /auth/setup (first-run owner creation).
    setup_token: SecretStr | None = None
    # Hex-encoded 32-byte key for AES-256-GCM (PDF password rules, stored statement files).
    master_key: SecretStr | None = None
    docs_dir: str = "docs_store"
    # Browser origins allowed to call the API (e.g. the Vite dev server). Empty = same-origin only.
    allowed_origins: list[str] = []
    # Requests per client address in a 60-second window, counted separately per bucket.
    rate_limit_reads_per_minute: int = Field(default=600, gt=0)
    rate_limit_writes_per_minute: int = Field(default=120, gt=0)
    rate_limit_ai_per_minute: int = Field(default=20, gt=0)
    # Encrypted backups. backup_copy_dir is an optional second folder (for example another disk).
    backup_dir: str | None = None
    backup_copy_dir: str | None = None
    # age public key ("age1...") that backups are encrypted to; the private identity never lives here.
    backup_recipient: str | None = None
    backup_keep: int = Field(default=14, ge=1)
    # Local hour after which the nightly backup is due.
    backup_hour: int = Field(default=2, ge=0, le=23)


@lru_cache
def get_settings() -> Settings:
    return Settings()
