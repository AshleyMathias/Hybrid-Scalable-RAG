import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from tests.support import make_settings


def test_settings_require_asyncpg_driver() -> None:
    with pytest.raises(ValidationError):
        make_settings(database_url="postgresql://rag:local-dev-only-change-me@localhost:5432/rag")


def test_settings_reject_missing_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    get_settings.cache_clear()
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            environment="test",
            redis_url="redis://localhost:6379/0",
            celery_broker_url="redis://localhost:6379/1",
            celery_result_backend="redis://localhost:6379/2",
        )


def test_production_rejects_placeholder_database_url() -> None:
    with pytest.raises(ValidationError):
        make_settings(
            environment="production",
            database_url="postgresql+asyncpg://rag:local-dev-only-change-me@db:5432/rag",
            redis_url="redis://:real-secret@redis:6379/0",
            celery_broker_url="redis://:real-secret@redis:6379/1",
            celery_result_backend="redis://:real-secret@redis:6379/2",
        )


def test_production_accepts_non_placeholder_urls() -> None:
    settings = make_settings(
        environment="production",
        database_url="postgresql+asyncpg://rag_app:real-secret@db.internal:5432/rag",
        migration_database_url="postgresql+asyncpg://rag:real-secret@db.internal:5432/rag",
        redis_url="redis://:real-secret@redis.internal:6379/0",
        celery_broker_url="redis://:real-secret@redis.internal:6379/1",
        celery_result_backend="redis://:real-secret@redis.internal:6379/2",
    )
    assert settings.environment == "production"


def test_runtime_settings_do_not_require_migration_credentials() -> None:
    settings = make_settings(
        environment="production",
        migration_database_url=None,
        database_url="postgresql+asyncpg://rag_app:real-secret@db.internal:5432/rag",
        redis_url="redis://:real-secret@redis.internal:6379/0",
        celery_broker_url="redis://:real-secret@redis.internal:6379/1",
        celery_result_backend="redis://:real-secret@redis.internal:6379/2",
    )
    assert settings.migration_database_url is None
    with pytest.raises(RuntimeError, match="MIGRATION_DATABASE_URL"):
        from app.database.session import create_engine

        create_engine(settings, migration=True)


def test_settings_repr_omits_credentials() -> None:
    settings = make_settings()
    rendered = repr(settings)
    assert "local-dev-only-change-me" not in rendered
    assert "localhost" not in rendered
