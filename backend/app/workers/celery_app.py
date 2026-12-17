"""Celery process. Tasks stay out of the API process."""

from celery import Celery

from app.core.config import Settings, get_settings


def create_celery(settings: Settings | None = None) -> Celery:
    resolved = settings or get_settings()
    app = Celery(
        "hybrid_rag",
        broker=str(resolved.celery_broker_url),
        backend=str(resolved.celery_result_backend),
    )
    app.conf.update(
        broker_connection_retry_on_startup=True,
        enable_utc=True,
        timezone="UTC",
        imports=["app.workers.tasks"],
    )
    return app


celery_app = create_celery()
