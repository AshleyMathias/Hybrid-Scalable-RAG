"""PostgreSQL checks for documents, chunks, jobs, RLS, and the outbox."""

import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.database.session import create_engine, create_session_factory
from app.modules.documents.errors import DocumentError
from app.modules.documents.lifecycle import DocumentStatus
from app.modules.documents.limits import CHUNK_TEXT_MAX_CHARS
from app.modules.documents.orm import ChunkRow, DocumentRow
from app.modules.documents.repository import DocumentRepository
from app.modules.documents.service import DocumentLifecycleService
from app.modules.identity.orm import OrganizationRow, UserRow
from app.modules.ingestion.orm import OutboxEventRow
from app.modules.ingestion.status import JobStatus
from app.modules.knowledge.orm import KnowledgeBaseRow

BACKEND_ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration
_CHECKSUM = "ab" * 32


class Tenant:
    def __init__(self, organization_id: UUID, user_id: UUID, knowledge_base_id: UUID) -> None:
        self.organization_id = organization_id
        self.user_id = user_id
        self.knowledge_base_id = knowledge_base_id


@pytest.fixture
async def sessions(services_ready: None) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    del services_ready
    engine = create_engine(get_settings())
    factory = create_session_factory(engine)
    try:
        yield factory
    finally:
        await engine.dispose()


async def _seed(factory: async_sessionmaker[AsyncSession], name: str) -> Tenant:
    del factory
    now = datetime.now(UTC)
    organization_id = uuid4()
    user_id = uuid4()
    knowledge_base_id = uuid4()
    owner = create_engine(get_settings(), migration=True)
    owner_sessions = create_session_factory(owner)
    try:
        async with owner_sessions() as session, session.begin():
            session.add(OrganizationRow(id=organization_id, name=name, created_at=now))
            session.add(
                UserRow(
                    id=user_id,
                    email=f"{user_id}@example.com",
                    password_hash="test-hash",
                    display_name=name,
                    created_at=now,
                )
            )
            session.add(
                KnowledgeBaseRow(
                    id=knowledge_base_id,
                    organization_id=organization_id,
                    name=name,
                    description="",
                    status="active",
                    embedding_model="sentence-transformers/all-MiniLM-L6-v2",
                    embedding_dimension=384,
                    reranker_model="cross-encoder/ms-marco-MiniLM-L-6-v2",
                    chunk_strategy="structure_window",
                    chunk_tokens=400,
                    chunk_overlap=50,
                    dense_top_n=100,
                    bm25_top_n=100,
                    final_top_k=5,
                    rrf_k=60,
                    context_token_budget=2000,
                    generation_enabled=False,
                    published_index_version=0,
                    created_at=now,
                    updated_at=now,
                )
            )
    finally:
        await owner.dispose()
    return Tenant(organization_id, user_id, knowledge_base_id)


async def _create(factory: async_sessionmaker[AsyncSession], tenant: Tenant) -> DocumentRow:
    async with factory() as session, session.begin():
        document = await DocumentLifecycleService().create_document(
            session,
            organization_id=tenant.organization_id,
            knowledge_base_id=tenant.knowledge_base_id,
            created_by=tenant.user_id,
            filename="notes.txt",
            content_type="text/plain",
            byte_size=12,
            checksum_sha256=_CHECKSUM,
        )
        session.expunge(document)
        return document


async def _to_chunking(
    factory: async_sessionmaker[AsyncSession], tenant: Tenant, document_id: UUID
) -> None:
    async with factory() as session, session.begin():
        service = DocumentLifecycleService()
        for target in (
            DocumentStatus.UPLOADED,
            DocumentStatus.PARSING,
            DocumentStatus.CHUNKING,
        ):
            await service.transition(
                session,
                organization_id=tenant.organization_id,
                document_id=document_id,
                target=target,
            )


@pytest.mark.asyncio
async def test_document_chunk_and_job_persist(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"persist-{uuid4()}")
    document = await _create(sessions, tenant)
    assert document.status == DocumentStatus.PENDING_UPLOAD.value
    expected_key = (
        f"org/{tenant.organization_id}/kb/{tenant.knowledge_base_id}/doc/{document.id}/original"
    )
    assert document.object_key == expected_key
    await _to_chunking(sessions, tenant, document.id)
    started = datetime(2026, 12, 17, 1, tzinfo=UTC)
    finished = datetime(2026, 12, 17, 2, tzinfo=UTC)
    async with sessions() as session, session.begin():
        chunk = await DocumentLifecycleService().add_chunk(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            index_version=1,
            chunk_index=0,
            text="alpha",
            token_count=1,
            heading_path="Notes",
            page_start=1,
            page_end=1,
        )
        job = await DocumentLifecycleService().record_job(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            stage=DocumentStatus.CHUNKING,
            status=JobStatus.FAILED,
            attempt=1,
            started_at=started,
            finished_at=finished,
            error_message="stopped",
        )
        assert chunk.vector_indexed is False
        assert chunk.lexical_indexed is False
        assert job.celery_task_id is None
        stored = await session.get(DocumentRow, document.id)
    assert stored is not None
    assert stored.chunk_count == 1
    assert stored.index_version == 1
    assert stored.status == DocumentStatus.CHUNKING.value


@pytest.mark.asyncio
async def test_invalid_transition_does_not_append_an_outbox_event(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"state-{uuid4()}")
    document = await _create(sessions, tenant)
    with pytest.raises(DocumentError) as caught:
        async with sessions() as session, session.begin():
            await DocumentLifecycleService().transition(
                session,
                organization_id=tenant.organization_id,
                document_id=document.id,
                target=DocumentStatus.READY,
                ready_at=datetime.now(UTC),
            )
    assert caught.value.code == "invalid_transition"
    async with sessions() as session, session.begin():
        await DocumentRepository().scope(session, tenant.organization_id)
        stored = await session.get(DocumentRow, document.id)
        events = (await session.execute(select(OutboxEventRow))).scalars().all()
    assert stored is not None
    assert stored.status == DocumentStatus.PENDING_UPLOAD.value
    assert [event.event_type for event in events if event.aggregate_id == document.id] == [
        "document.created"
    ]


@pytest.mark.asyncio
async def test_failed_processing_retries_only_the_recorded_stage(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"retry-{uuid4()}")
    document = await _create(sessions, tenant)
    await _to_chunking(sessions, tenant, document.id)
    async with sessions() as session, session.begin():
        failed = await DocumentLifecycleService().transition(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            target=DocumentStatus.FAILED,
            error_message="bad window",
        )
        failed_stage = failed.error_stage
        with pytest.raises(DocumentError) as caught:
            await DocumentLifecycleService().transition(
                session,
                organization_id=tenant.organization_id,
                document_id=document.id,
                target=DocumentStatus.EMBEDDING,
            )
        assert caught.value.code == "invalid_transition"
        retried = await DocumentLifecycleService().transition(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            target=DocumentStatus.CHUNKING,
        )
        assert failed_stage == DocumentStatus.CHUNKING.value
        assert retried.status == DocumentStatus.CHUNKING.value
        assert retried.error_stage is None
        assert retried.attempt_count == 2


@pytest.mark.asyncio
async def test_duplicate_chunk_and_cross_knowledge_base_are_rejected(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"chunk-{uuid4()}")
    other = await _seed(sessions, f"other-{uuid4()}")
    document = await _create(sessions, tenant)
    await _to_chunking(sessions, tenant, document.id)
    async with sessions() as session, session.begin():
        await DocumentLifecycleService().add_chunk(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            index_version=1,
            chunk_index=0,
            text="alpha",
            token_count=1,
        )
    with pytest.raises(DocumentError) as duplicate:
        async with sessions() as session, session.begin():
            await DocumentLifecycleService().add_chunk(
                session,
                organization_id=tenant.organization_id,
                document_id=document.id,
                index_version=1,
                chunk_index=0,
                text="beta",
                token_count=1,
            )
    assert duplicate.value.code == "duplicate_chunk"
    with pytest.raises(DocumentError) as relationship:
        async with sessions() as session, session.begin():
            await DocumentLifecycleService().create_document(
                session,
                organization_id=tenant.organization_id,
                knowledge_base_id=other.knowledge_base_id,
                created_by=tenant.user_id,
                filename="cross.txt",
                content_type="text/plain",
                byte_size=1,
                checksum_sha256=_CHECKSUM,
            )
    assert relationship.value.code == "invalid_relationship"


@pytest.mark.asyncio
async def test_database_rejects_orphan_and_oversized_chunks(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"constraint-{uuid4()}")
    document = await _create(sessions, tenant)
    insert = text(
        """
        INSERT INTO chunks (
          id, organization_id, knowledge_base_id, document_id, index_version,
          chunk_index, text, token_count, vector_indexed, lexical_indexed, created_at
        ) VALUES (
          :id, :organization_id, :knowledge_base_id, :document_id, 1,
          0, :text, 1, false, false, now()
        )
        """
    )
    repository = DocumentRepository()
    with pytest.raises(DBAPIError) as missing:
        async with sessions() as session, session.begin():
            await repository.scope(session, tenant.organization_id)
            await session.execute(
                insert,
                {
                    "id": uuid4(),
                    "organization_id": tenant.organization_id,
                    "knowledge_base_id": tenant.knowledge_base_id,
                    "document_id": uuid4(),
                    "text": "orphan",
                },
            )
    assert getattr(missing.value.orig, "sqlstate", None) == "23503"
    with pytest.raises(DBAPIError) as oversized:
        async with sessions() as session, session.begin():
            await repository.scope(session, tenant.organization_id)
            await session.execute(
                insert,
                {
                    "id": uuid4(),
                    "organization_id": tenant.organization_id,
                    "knowledge_base_id": tenant.knowledge_base_id,
                    "document_id": document.id,
                    "text": "a" * (CHUNK_TEXT_MAX_CHARS + 1),
                },
            )
    assert getattr(oversized.value.orig, "sqlstate", None) == "23514"


@pytest.mark.asyncio
async def test_application_role_cannot_cross_tenants(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    first = await _seed(sessions, f"tenant-a-{uuid4()}")
    second = await _seed(sessions, f"tenant-b-{uuid4()}")
    document = await _create(sessions, first)
    repository = DocumentRepository()
    async with sessions() as session, session.begin():
        visible = await repository.list_documents(session, second.organization_id)
        assert visible == []
    with pytest.raises(DocumentError) as missing:
        async with sessions() as session, session.begin():
            await DocumentLifecycleService().add_chunk(
                session,
                organization_id=second.organization_id,
                document_id=document.id,
                index_version=1,
                chunk_index=0,
                text="stolen",
                token_count=1,
            )
    assert missing.value.code == "not_found"
    with pytest.raises(DBAPIError) as denied:
        async with sessions() as session, session.begin():
            await repository.scope(session, second.organization_id)
            role = (await session.execute(text("SELECT current_user"))).scalar_one()
            assert role == "rag_app"
            foreign_id = uuid4()
            await session.execute(
                text(
                    """
                    INSERT INTO documents (
                      id, organization_id, knowledge_base_id, filename, content_type,
                      byte_size, checksum_sha256, object_key, status, attempt_count,
                      chunk_count, created_by, created_at
                    ) VALUES (
                      :id, :organization_id, :knowledge_base_id, 'x.txt', 'text/plain',
                      1, :checksum, :object_key, 'pending_upload', 0,
                      0, :created_by, now()
                    )
                    """
                ),
                {
                    "id": foreign_id,
                    "organization_id": first.organization_id,
                    "knowledge_base_id": first.knowledge_base_id,
                    "checksum": _CHECKSUM,
                    "object_key": (
                        f"org/{first.organization_id}/kb/{first.knowledge_base_id}"
                        f"/doc/{foreign_id}/original"
                    ),
                    "created_by": first.user_id,
                },
            )
    assert getattr(denied.value.orig, "sqlstate", None) == "42501"
    async with sessions() as session, session.begin():
        attributes = (
            await session.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'rag_app'")
            )
        ).one()
    assert attributes == (False, False)


@pytest.mark.asyncio
async def test_document_and_outbox_roll_back_together(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"rollback-{uuid4()}")
    with pytest.raises(RuntimeError, match="rollback"):
        async with sessions() as session, session.begin():
            await DocumentLifecycleService().create_document(
                session,
                organization_id=tenant.organization_id,
                knowledge_base_id=tenant.knowledge_base_id,
                created_by=tenant.user_id,
                filename="gone.txt",
                content_type="text/plain",
                byte_size=1,
                checksum_sha256=_CHECKSUM,
            )
            raise RuntimeError("rollback")
    async with sessions() as session, session.begin():
        await DocumentRepository().scope(session, tenant.organization_id)
        documents = await session.scalar(
            select(func.count())
            .select_from(DocumentRow)
            .where(DocumentRow.organization_id == tenant.organization_id)
        )
        events = await session.scalar(
            select(func.count())
            .select_from(OutboxEventRow)
            .where(OutboxEventRow.organization_id == tenant.organization_id)
        )
    assert documents == 0
    assert events == 0


@pytest.mark.asyncio
async def test_committed_create_writes_an_unpublished_outbox_event(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"outbox-{uuid4()}")
    document = await _create(sessions, tenant)
    async with sessions() as session, session.begin():
        events = await DocumentRepository().list_outbox(session, tenant.organization_id)
    matched = [event for event in events if event.aggregate_id == document.id]
    assert len(matched) == 1
    assert matched[0].published_at is None
    assert matched[0].event_type == "document.created"
    assert matched[0].payload["to_status"] == DocumentStatus.PENDING_UPLOAD.value


@pytest.mark.asyncio
async def test_retry_from_chunking_drops_stale_chunks(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"stale-{uuid4()}")
    document = await _create(sessions, tenant)
    await _to_chunking(sessions, tenant, document.id)
    async with sessions() as session, session.begin():
        service = DocumentLifecycleService()
        parent = await service.add_chunk(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            index_version=3,
            chunk_index=0,
            text="parent",
            token_count=1,
        )
        await service.add_chunk(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            index_version=3,
            chunk_index=1,
            text="child",
            token_count=1,
            parent_chunk_id=parent.id,
        )
    async with sessions() as session, session.begin():
        service = DocumentLifecycleService()
        await service.transition(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            target=DocumentStatus.FAILED,
            error_message="chunk window failed",
        )
        await service.transition(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            target=DocumentStatus.CHUNKING,
        )
    async with sessions() as session, session.begin():
        await DocumentRepository().scope(session, tenant.organization_id)
        remaining = await session.scalar(
            select(func.count()).select_from(ChunkRow).where(ChunkRow.document_id == document.id)
        )
        stored = await session.get(DocumentRow, document.id)
    assert remaining == 0
    assert stored is not None
    assert stored.chunk_count == 0
    assert stored.index_version is None
    assert stored.status == DocumentStatus.CHUNKING.value
    async with sessions() as session, session.begin():
        rewritten = await DocumentLifecycleService().add_chunk(
            session,
            organization_id=tenant.organization_id,
            document_id=document.id,
            index_version=4,
            chunk_index=0,
            text="rewritten",
            token_count=1,
        )
    assert rewritten.chunk_index == 0
    assert rewritten.text == "rewritten"


@pytest.mark.asyncio
async def test_job_must_match_document_stage_and_attempt(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _seed(sessions, f"job-{uuid4()}")
    document = await _create(sessions, tenant)
    await _to_chunking(sessions, tenant, document.id)
    with pytest.raises(DocumentError) as wrong_stage:
        async with sessions() as session, session.begin():
            await DocumentLifecycleService().record_job(
                session,
                organization_id=tenant.organization_id,
                document_id=document.id,
                stage=DocumentStatus.PARSING,
                status=JobStatus.QUEUED,
                attempt=1,
            )
    assert wrong_stage.value.code == "invalid_job"
    with pytest.raises(DocumentError) as wrong_attempt:
        async with sessions() as session, session.begin():
            await DocumentLifecycleService().record_job(
                session,
                organization_id=tenant.organization_id,
                document_id=document.id,
                stage=DocumentStatus.CHUNKING,
                status=JobStatus.QUEUED,
                attempt=2,
            )
    assert wrong_attempt.value.code == "invalid_job"


@pytest.mark.asyncio
async def test_application_connection_is_not_a_superuser(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as session, session.begin():
        row = (
            await session.execute(
                text(
                    """
                    SELECT current_user, rolsuper, rolbypassrls
                    FROM pg_roles
                    WHERE rolname = current_user
                    """
                )
            )
        ).one()
    assert row == ("rag_app", False, False)


def test_migration_downgrade_and_upgrade_round_trip(services_ready: None) -> None:
    del services_ready
    commands = (
        ["downgrade", "0001_rls_foundation"],
        ["upgrade", "head"],
    )
    for command in commands:
        completed = subprocess.run(
            [sys.executable, "-m", "alembic", *command],
            cwd=BACKEND_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr
