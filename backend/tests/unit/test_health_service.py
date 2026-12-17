import pytest

from app.core.health import HealthService


@pytest.mark.asyncio
async def test_readiness_is_ok_when_every_check_passes() -> None:
    async def ok() -> None:
        return None

    report = await HealthService({"postgres": ok, "redis": ok}).readiness()
    assert report.status == "ok"
    assert report.http_status == 200
    assert report.as_dict() == {
        "status": "ok",
        "checks": {"postgres": "ok", "redis": "ok"},
    }


@pytest.mark.asyncio
async def test_readiness_hides_checker_exception_text() -> None:
    async def fail() -> None:
        raise ConnectionError("password=super-secret host=10.1.1.1")

    async def ok() -> None:
        return None

    report = await HealthService({"postgres": fail, "redis": ok}).readiness()
    rendered = str(report.as_dict())
    assert report.status == "unavailable"
    assert report.http_status == 503
    assert report.checks["postgres"] == "unavailable"
    assert "super-secret" not in rendered
    assert "10.1.1.1" not in rendered
