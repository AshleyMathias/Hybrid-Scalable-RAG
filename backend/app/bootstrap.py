"""Compose the FastAPI process. This is the only wiring point for infrastructure."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api.exception_handlers import install_exception_handlers
from app.api.middleware import RequestContextMiddleware
from app.api.router import router as api_router
from app.core.config import Settings, get_settings
from app.core.health import HealthService, ping_postgres, ping_redis
from app.core.logging import configure_logging
from app.core.redis import create_redis_client
from app.database.session import create_engine, create_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    configure_logging(resolved)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(resolved)
        redis = create_redis_client(resolved)
        timeout = resolved.dependency_check_timeout_seconds
        app.state.settings = resolved
        app.state.engine = engine
        app.state.redis = redis
        app.state.session_factory = create_session_factory(engine)
        app.state.health_service = HealthService(
            {
                "postgres": lambda: ping_postgres(engine, timeout),
                "redis": lambda: ping_redis(redis, timeout),
            }
        )
        try:
            yield
        finally:
            await redis.aclose()
            await engine.dispose()

    app = FastAPI(
        title="Hybrid Scalable RAG Engine",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if resolved.environment == "production" else "/docs",
        redoc_url=None,
        openapi_url=None if resolved.environment == "production" else "/openapi.json",
    )
    app.state.settings = resolved
    app.add_middleware(RequestContextMiddleware)
    install_exception_handlers(app)
    app.include_router(api_router)
    return app
