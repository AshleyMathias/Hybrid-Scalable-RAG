"""Shared PostgreSQL and Redis gate for integration tests."""

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.database.session import create_engine

BACKEND_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def services_ready() -> None:
    async def probe() -> None:
        # The application login does not exist until migrations run.
        engine = create_engine(get_settings(), migration=True)
        client = Redis.from_url(str(get_settings().redis_url), socket_connect_timeout=1)
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            if not await client.ping():
                raise ConnectionError("Redis ping was not acknowledged")
        finally:
            await client.aclose()
            await engine.dispose()

    try:
        asyncio.run(probe())
    except Exception as exc:
        pytest.skip(f"PostgreSQL or Redis is not reachable ({type(exc).__name__})")

    for _ in range(2):
        completed = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr
