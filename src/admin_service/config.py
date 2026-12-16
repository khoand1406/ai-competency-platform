"""Application configuration."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings loaded from ``ADMIN_*`` environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="ADMIN_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "0.0.0.0"
    port: int = Field(default=8080, ge=1, le=65535)
    log_level: Literal["critical", "error", "warning", "info", "debug", "trace"] = "info"
    environment: Literal["development", "staging", "production", "test"] = "development"
    docs_path: str = Field(default="/docs", pattern=r"^/")


@lru_cache
def get_settings() -> Settings:
    """Return one validated settings instance per process."""

    return Settings()
