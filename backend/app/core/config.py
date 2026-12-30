"""Application settings, read from FINSIGHT_* environment variables."""

import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The model name goes into a request URL.
_CLOUD_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FINSIGHT_", extra="ignore")

    db_path: str = "finsight.db"
    db_driver: Literal["sqlite", "sqlcipher"] = "sqlite"
    db_key: SecretStr | None = None
    # Optional cloud AI monthly review. Off unless enabled here, and each send needs the owner's approval.
    cloud_ai_enabled: bool = False
    cloud_ai_provider: Literal["gemini", "openai"] = "gemini"
    cloud_ai_model: str | None = None
    cloud_ai_key: SecretStr | None = None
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
    # Folder with the all-MiniLM-L6-v2 files for merchant suggestions. Empty = off.
    embedding_model_dir: str = ""

    @field_validator("cloud_ai_model")
    @classmethod
    def _model_is_safe_in_a_url(cls, value: str | None) -> str | None:
        if not value:
            return None
        if not _CLOUD_MODEL.fullmatch(value):
            raise ValueError("must be 1 to 100 letters, digits, dots, dashes or underscores")
        return value

    @field_validator("cloud_ai_key")
    @classmethod
    def _blank_key_is_no_key(cls, value: SecretStr | None) -> SecretStr | None:
        key = value.get_secret_value().strip() if value else ""
        return SecretStr(key) if key else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
