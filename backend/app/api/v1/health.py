"""Process liveness and dependency readiness."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.dependencies import get_health_service
from app.core.health import HealthService

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(
    health_service: Annotated[HealthService, Depends(get_health_service)],
) -> JSONResponse:
    report = await health_service.readiness()
    return JSONResponse(status_code=report.http_status, content=report.as_dict())
