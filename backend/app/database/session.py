"""Async engine and request-scoped sessions."""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings, *, migration: bool = False) -> AsyncEngine:
    """Open the application pool, or the migration owner when `migration` is set."""

    if migration:
        if settings.migration_database_url is None:
            raise RuntimeError("MIGRATION_DATABASE_URL is required for migrations.")
        url = settings.migration_database_url
    else:
        url = settings.database_url
    return create_async_engine(
        str(url),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Yield one session for the current unit of work and always release it."""

    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
