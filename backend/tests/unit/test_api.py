from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.bootstrap import create_app
from app.core.exceptions import AppError
from tests.support import make_settings


def _client(app: FastAPI) -> TestClient:
    return TestClient(app)


def test_liveness_does_not_require_dependencies() -> None:
    app = create_app(
        make_settings(
            database_url="postgresql+asyncpg://rag:local-dev-only-change-me@127.0.0.1:1/rag",
            redis_url="redis://127.0.0.1:1/0",
        )
    )
    with _client(app) as client:
        response = client.get(
            "/api/v1/health/live",
            headers={"X-Request-Id": "req-live-01", "X-Organization-Id": "client-supplied-org"},
        )
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"] == "req-live-01"
    assert "client-supplied-org" not in response.text


def test_invalid_request_id_is_replaced() -> None:
    app = create_app(make_settings())
    with _client(app) as client:
        response = client.get("/api/v1/health/live", headers={"X-Request-Id": "bad id"})
    assert response.status_code == 200
    assert response.headers["x-request-id"] != "bad id"
    assert len(response.headers["x-request-id"]) >= 8


def test_readiness_reports_closed_ports_without_leaking_the_url() -> None:
    app = create_app(
        make_settings(
            database_url="postgresql+asyncpg://rag:super-secret@127.0.0.1:1/rag",
            redis_url="redis://:super-secret@127.0.0.1:1/0",
            celery_broker_url="redis://:super-secret@127.0.0.1:1/1",
            celery_result_backend="redis://:super-secret@127.0.0.1:1/2",
            dependency_check_timeout_seconds=0.3,
        )
    )
    with _client(app) as client:
        response = client.get("/api/v1/health/ready")
    body = response.json()
    assert response.status_code == 503
    assert body["status"] == "unavailable"
    assert body["checks"] == {"postgres": "unavailable", "redis": "unavailable"}
    assert "super-secret" not in response.text
    assert "127.0.0.1" not in response.text


def test_validation_errors_do_not_echo_submitted_values() -> None:
    app = create_app(make_settings())

    class Payload(BaseModel):
        name: str

    @app.post("/api/v1/_validation_probe")
    async def validation_probe(payload: Payload) -> dict[str, str]:
        return {"name": payload.name}

    with _client(app) as client:
        response = client.post(
            "/api/v1/_validation_probe",
            json={"name": 15, "token": "super-secret"},
        )
    body = response.json()
    assert response.status_code == 400
    assert body["error"]["code"] == "validation_error"
    assert "super-secret" not in response.text
    assert body["error"]["details"]


def test_unhandled_exceptions_are_hidden() -> None:
    app = create_app(make_settings())

    @app.get("/api/v1/_boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("postgres password=super-secret")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/_boom")
    body = response.json()
    assert response.status_code == 500
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["message"] == "The request could not be completed."
    assert "super-secret" not in response.text
    assert "traceback" not in response.text.lower()


def test_app_error_uses_public_message_only() -> None:
    app = create_app(make_settings())

    @app.get("/api/v1/_controlled")
    async def controlled() -> dict[str, str]:
        raise AppError("This action is not available.")

    with _client(app) as client:
        response = client.get("/api/v1/_controlled")
    assert response.status_code == 500
    assert response.json()["error"]["message"] == "This action is not available."


def test_authentication_routes_are_not_implemented() -> None:
    app = create_app(make_settings())
    with _client(app) as client:
        response = client.post("/api/v1/auth/login", json={"email": "a@example.com"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
