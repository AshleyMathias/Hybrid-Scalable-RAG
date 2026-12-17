from app.workers.celery_app import celery_app
from app.workers.tasks import ping


def test_health_ping_task_runs_without_a_broker() -> None:
    result = ping.apply()
    assert result.successful()
    assert result.result == {"status": "ok"}


def test_health_ping_is_registered() -> None:
    assert "health.ping" in celery_app.tasks
