"""Liveness is process-local. Readiness probes PostgreSQL and Redis."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

CheckStatus = Literal["ok", "unavailable"]
Checker = Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class ReadinessReport:
    status: CheckStatus
    checks: dict[str, CheckStatus]

    @property
    def http_status(self) -> int:
        return 200 if self.status == "ok" else 503

    def as_dict(self) -> dict[str, object]:
        return {"status": self.status, "checks": self.checks}


class HealthService:
    """Dependency checks injected so tests can substitute failing collaborators."""

    def __init__(self, checkers: dict[str, Checker]) -> None:
        self._checkers = checkers

    async def readiness(self) -> ReadinessReport:
        names = list(self._checkers)
        results = await asyncio.gather(*(self._run(name, self._checkers[name]) for name in names))
        checks = dict(zip(names, results, strict=True))
        status: CheckStatus = (
            "ok" if all(value == "ok" for value in checks.values()) else "unavailable"
        )
        return ReadinessReport(status=status, checks=checks)

    async def _run(self, name: str, checker: Checker) -> CheckStatus:
        try:
            await checker()
        except Exception as exc:
            logger.warning(
                "Dependency check failed",
                extra={"stage": name, "error_type": type(exc).__name__},
            )
            return "unavailable"
        return "ok"


async def ping_postgres(engine: AsyncEngine, timeout_seconds: float) -> None:
    async def _ping() -> None:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    await asyncio.wait_for(_ping(), timeout=timeout_seconds)


async def ping_redis(client: Redis, timeout_seconds: float) -> None:
    async def _ping() -> None:
        if not await client.ping():
            raise ConnectionError("Redis ping was not acknowledged")

    await asyncio.wait_for(_ping(), timeout=timeout_seconds)
