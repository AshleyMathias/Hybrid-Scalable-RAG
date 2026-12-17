"""Environment configuration. Secrets stay in the environment, never in code."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

_PLACEHOLDER_MARKERS = ("change-me", "local-dev-only", "example")


class Settings(BaseSettings):
    """Validated process settings loaded from the environment."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    environment: Environment = Field(alias="APP_ENV")
    log_level: LogLevel = Field(default="INFO", alias="LOG_LEVEL")
    database_url: PostgresDsn = Field(alias="DATABASE_URL")
    migration_database_url: PostgresDsn | None = Field(default=None, alias="MIGRATION_DATABASE_URL")
    redis_url: RedisDsn = Field(alias="REDIS_URL")
    celery_broker_url: RedisDsn = Field(alias="CELERY_BROKER_URL")
    celery_result_backend: RedisDsn = Field(alias="CELERY_RESULT_BACKEND")
    dependency_check_timeout_seconds: float = Field(
        default=2.0,
        alias="DEPENDENCY_CHECK_TIMEOUT_SECONDS",
        gt=0,
        le=30,
    )
    service_name: str = "hybrid-scalable-rag"

    @field_validator("database_url", "migration_database_url")
    @classmethod
    def database_url_must_use_asyncpg(cls, value: PostgresDsn | None) -> PostgresDsn | None:
        if value is None:
            return None
        if value.scheme != "postgresql+asyncpg":
            raise ValueError("database URLs must use the postgresql+asyncpg driver")
        return value

    @model_validator(mode="after")
    def reject_placeholder_secrets_in_production(self) -> "Settings":
        if self.environment != "production":
            return self
        urls = [
            str(self.database_url),
            str(self.redis_url),
            str(self.celery_broker_url),
            str(self.celery_result_backend),
        ]
        if self.migration_database_url is not None:
            urls.append(str(self.migration_database_url))
        rendered = " ".join(urls).lower()
        if any(marker in rendered for marker in _PLACEHOLDER_MARKERS):
            raise ValueError("production settings still contain a local placeholder")
        return self

    def __repr__(self) -> str:
        return (
            f"Settings(environment={self.environment!r}, log_level={self.log_level!r}, "
            f"service_name={self.service_name!r})"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
