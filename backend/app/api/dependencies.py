"""Request-scoped dependencies. Routes stay free of connection setup."""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.health import HealthService
from app.database.session import get_db_session


def get_health_service(request: Request) -> HealthService:
    return request.app.state.health_service


async def db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in get_db_session(request.app.state.session_factory):
        yield session
