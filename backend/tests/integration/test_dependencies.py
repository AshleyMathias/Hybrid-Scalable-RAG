"""Checks that need the Compose PostgreSQL and Redis services."""

import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.bootstrap import create_app
from app.core.config import get_settings
from app.database.session import create_engine, create_session_factory, get_db_session
from app.database.tenant import bind_organization, current_organization_id

BACKEND_ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


def test_alembic_upgrade_is_repeatable(services_ready: None) -> None:
    for _ in range(2):
        completed = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr


@pytest.mark.asyncio
async def test_database_session_can_query(services_ready: None) -> None:
    engine = create_engine(get_settings())
    factory = create_session_factory(engine)
    try:
        generator = get_db_session(factory)
        session = await anext(generator)
        value = (await session.execute(text("SELECT 1"))).scalar_one()
        assert value == 1
        await generator.aclose()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_organization_context_is_transaction_local(services_ready: None) -> None:
    engine = create_engine(get_settings())
    factory = create_session_factory(engine)
    organization_id = uuid4()
    try:
        async with factory() as session:
            async with session.begin():
                await bind_organization(session, organization_id)
                assert await current_organization_id(session) == organization_id
        async with factory() as session:
            async with session.begin():
                assert await current_organization_id(session) is None
    finally:
        await engine.dispose()


def test_readiness_endpoint_reports_live_dependencies(services_ready: None) -> None:
    app = create_app(get_settings().model_copy(update={"dependency_check_timeout_seconds": 2}))
    with TestClient(app) as client:
        response = client.get("/api/v1/health/ready")
    body = response.json()
    assert response.status_code == 200
    assert body == {"status": "ok", "checks": {"postgres": "ok", "redis": "ok"}}
    assert "local-dev-only-change-me" not in response.text
