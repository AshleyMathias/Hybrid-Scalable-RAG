"""Compose credential boundary and the runtime database login."""

import json
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.database.session import create_engine

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"


def _compose_config() -> dict[str, object]:
    if not COMPOSE_FILE.is_file():
        pytest.skip("Docker Compose file is not available in this environment.")
    completed = subprocess.run(
        ["docker", "compose", "--project-directory", str(REPO_ROOT), "config", "--format", "json"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        pytest.fail(completed.stderr.strip() or "docker compose config failed")
    payload = json.loads(completed.stdout)
    if not isinstance(payload, dict):
        pytest.fail("docker compose config did not return an object")
    return payload


def _environment(service: dict[str, object]) -> dict[str, str]:
    raw = service.get("environment")
    if isinstance(raw, dict):
        return {str(key): str(value) for key, value in raw.items()}
    if isinstance(raw, list):
        values: dict[str, str] = {}
        for item in raw:
            key, separator, value = str(item).partition("=")
            if separator != "=":
                pytest.fail(f"Compose environment entry is not KEY=VALUE: {item}")
            values[key] = value
        return values
    pytest.fail("Compose service has no environment")
    return {}


def _services() -> dict[str, dict[str, object]]:
    config = _compose_config()
    services = config.get("services")
    if not isinstance(services, dict):
        pytest.fail("docker compose config has no services")
    return services


def _username(url: str) -> str:
    username = make_url(url).username
    if not isinstance(username, str) or username == "":
        pytest.fail("Database URL has no username")
    return username


def test_api_and_worker_do_not_receive_migration_credentials() -> None:
    services = _services()
    for name in ("backend", "worker"):
        service = services[name]
        assert service.get("env_file") in (None, [])
        environment = _environment(service)
        assert "MIGRATION_DATABASE_URL" not in environment
        assert _username(environment["DATABASE_URL"]) == "rag_app"
        command = " ".join(str(part) for part in service.get("command", []))
        assert "alembic" not in command
        depends_on = service["depends_on"]
        assert isinstance(depends_on, dict)
        assert depends_on["migrate"]["condition"] == "service_completed_successfully"


def test_migration_service_receives_the_owner_login() -> None:
    services = _services()
    migrate = services["migrate"]
    owner = _environment(services["postgres"])["POSTGRES_USER"]
    environment = _environment(migrate)
    assert _username(environment["MIGRATION_DATABASE_URL"]) == owner
    assert _username(environment["DATABASE_URL"]) == "rag_app"
    assert migrate.get("restart") == "no"
    assert migrate.get("command") == ["alembic", "upgrade", "head"]
    depends_on = migrate["depends_on"]
    assert isinstance(depends_on, dict)
    assert depends_on["postgres"]["condition"] == "service_healthy"


@pytest.mark.asyncio
async def test_runtime_login_is_not_a_superuser(services_ready: None) -> None:
    del services_ready
    settings = get_settings()
    assert settings.migration_database_url is not None
    engine = create_engine(settings)
    try:
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        """
                        SELECT current_user, rolsuper, rolbypassrls
                        FROM pg_roles
                        WHERE rolname = current_user
                        """
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    assert row == ("rag_app", False, False)
