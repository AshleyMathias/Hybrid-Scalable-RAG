"""Test defaults. Environment variables are set before application imports."""

import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://rag_app:local-dev-only-change-me@localhost:5436/rag",
)
os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql+asyncpg://rag:local-dev-only-change-me@localhost:5436/rag",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6380/0")
os.environ.setdefault("CELERY_BROKER_URL", "redis://localhost:6380/1")
os.environ.setdefault("CELERY_RESULT_BACKEND", "redis://localhost:6380/2")
os.environ.setdefault("LOG_LEVEL", "INFO")
os.environ.setdefault("DEPENDENCY_CHECK_TIMEOUT_SECONDS", "2")
