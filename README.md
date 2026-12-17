# Hybrid Scalable RAG Engine

Production-oriented retrieval platform. The approved design is in `docs/`.

Phase 1 is the backend foundation only: FastAPI, configuration, structured logs, PostgreSQL, Redis, Alembic, and a Celery worker. Retrieval, ingestion, authentication, and the frontend are later phases.

How to run the service: [backend/README.md](backend/README.md).

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Liveness: `GET /api/v1/health/live`  
Readiness: `GET /api/v1/health/ready`
