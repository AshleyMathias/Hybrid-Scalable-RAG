"""Worker tasks. Phase 1 only proves the worker process can execute a task."""

from app.workers.celery_app import celery_app


@celery_app.task(name="health.ping")
def ping() -> dict[str, str]:
    """Return a static payload so a running worker can be exercised without side effects."""

    return {"status": "ok"}
