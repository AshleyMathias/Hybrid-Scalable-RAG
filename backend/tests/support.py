"""Shared settings builder for tests."""

from app.core.config import Settings


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "log_level": "INFO",
        "database_url": "postgresql+asyncpg://rag_app:local-dev-only-change-me@localhost:5436/rag",
        "migration_database_url": (
            "postgresql+asyncpg://rag:local-dev-only-change-me@localhost:5436/rag"
        ),
        "redis_url": "redis://localhost:6380/0",
        "celery_broker_url": "redis://localhost:6380/1",
        "celery_result_backend": "redis://localhost:6380/2",
        "dependency_check_timeout_seconds": 0.5,
    }
    values.update(overrides)
    return Settings(**values)
