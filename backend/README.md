# Backend

Phase 1 foundation for the Hybrid Scalable RAG Engine. The process serves versioned HTTP, checks PostgreSQL and Redis, and can start a Celery worker. Authentication, ingestion, retrieval, and generation are not implemented.

Local Compose uses HTTP and the placeholder password in `.env.example`. That password is for a workstation database only.

## Requirements

- Python 3.12
- Docker Compose, for the full stack

## Configure

From the repository root:

```powershell
Copy-Item .env.example .env
```

`.env` is gitignored. Variable names are listed in `.env.example`. The application reads `APP_ENV`, `LOG_LEVEL`, `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, and `DEPENDENCY_CHECK_TIMEOUT_SECONDS`. `MIGRATION_DATABASE_URL` is optional at runtime and required by Alembic. Both database URLs must use the `postgresql+asyncpg` scheme when they are set. `DATABASE_URL` logs in as `rag_app`, which is not a superuser. `MIGRATION_DATABASE_URL` is the table owner. `APP_ENV=production` refuses URLs that still contain `change-me`, `local-dev-only`, or `example`.

The running API does not read `X-Organization-Id`. Tenant scope will come from an authenticated session. Migration `0001_rls_foundation` adds `current_organization_id()` for later row-level security policies.

## Run with Docker Compose

From the repository root, after creating `.env`:

```powershell
docker compose up --build
```

Services:

| Service | Address |
|---|---|
| API | http://localhost:8000 |
| PostgreSQL | localhost:5436 |
| Redis | localhost:6380 |

The published host ports are 5436 and 6380 so this stack does not bind the default PostgreSQL and Redis ports, which are often already in use. Inside Compose, the API and worker still connect to `postgres:5432` and `redis:6379`.

The `migrate` service runs `alembic upgrade head` with the owner login and exits. The API and worker start only after that container exits successfully. Their environment contains `DATABASE_URL` and does not contain `MIGRATION_DATABASE_URL`. The worker runs Celery against Redis databases 1 (broker) and 2 (results). Redis database 0 is reserved for the API client.

Liveness:

```powershell
Invoke-RestMethod http://localhost:8000/api/v1/health/live
```

Readiness (PostgreSQL and Redis):

```powershell
Invoke-RestMethod http://localhost:8000/api/v1/health/ready
```

A failed dependency returns HTTP 503 and `status: unavailable`. Response bodies do not include connection strings.

Interactive API docs are at http://localhost:8000/docs when `APP_ENV` is `local` or `test`. They are disabled when `APP_ENV` is `production`.

## Run the API on the host

Start only the data services:

```powershell
docker compose up postgres redis
```

Then, from `backend/`:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

Worker, from `backend/` with the same environment:

```powershell
celery -A app.workers.celery_app:celery_app worker --loglevel=info --pool=solo
```

`--pool=solo` is for Windows hosts. The Linux container uses Celery's default pool.

Call the health task once the worker is running:

```powershell
celery -A app.workers.celery_app:celery_app call health.ping
```

## Tests and lint

From `backend/` with the dev extra installed:

```powershell
ruff check app tests migrations
ruff format --check app tests migrations
pytest
```

Unit tests do not need Docker. Integration tests are marked `integration` and skip when PostgreSQL or Redis is down. To run only unit tests:

```powershell
pytest -m "not integration"
```

## Layout

```text
backend/
  app/
    api/            HTTP routes, middleware, exception handlers
    core/           settings, logging, health checks, Redis client
    database/       async sessions and tenant context helper
    modules/        empty bounded modules for later phases
    workers/        Celery application and health.ping
    bootstrap.py    process composition
    main.py         ASGI entry
  migrations/       Alembic
  tests/
    unit/
    integration/
```

Routes under `/api/v1` call services. `bootstrap.py` constructs the engine, Redis client, session factory, and health checks.
