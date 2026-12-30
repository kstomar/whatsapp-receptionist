"""Deployment-level settings from environment variables.

Everything about the business itself (prices, hours, credentials, prompts tone...)
lives in the database and is edited from the dashboard.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://receptionist:receptionist@localhost:5432/receptionist"
    redis_url: str = "redis://localhost:6379/0"
    secret_key: str = ""
    encryption_key: str = ""
    owner_email: str = "owner@example.com"
    owner_password: str = ""
    cookie_secure: bool = False
    session_hours: int = 24 * 7
    storage_dir: Path = Path("/data/storage")
    embedding_provider: str = "local"  # local | hash
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embedding_cache_dir: str | None = None
    enable_simulator: bool = True
    max_upload_mb: int = 20
    allow_private_urls: bool = False
    log_level: str = "INFO"

    def validate_secrets(self) -> None:
        if len(self.secret_key) < 32:
            raise RuntimeError("SECRET_KEY must be at least 32 characters. Run scripts/generate-env.sh.")
        if not self.encryption_key:
            raise RuntimeError("ENCRYPTION_KEY is required. Run scripts/generate-env.sh.")


@lru_cache
def get_config() -> Config:
    return Config()
