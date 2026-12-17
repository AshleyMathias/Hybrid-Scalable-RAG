"""Document lifecycle. This service does not upload, parse, or enqueue work."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.documents.errors import DocumentError
from app.modules.documents.lifecycle import DocumentState, DocumentStatus, transition
from app.modules.documents.orm import ChunkRow, DocumentRow
from app.modules.documents.repository import DocumentRepository
from app.modules.documents.validation import (
    object_key_for,
    validate_byte_size,
    validate_checksum,
    validate_chunk_text,
    validate_content_type,
    validate_filename,
    validate_non_negative,
    validate_optional_range,
)
from app.modules.ingestion.orm import IngestionJobRow
from app.modules.ingestion.status import JobStatus, validate_job, validate_job_for_document


class DocumentLifecycleService:
    """Apply document rules and persist the result with an outbox row."""

    def __init__(self, repository: DocumentRepository | None = None) -> None:
        self._repository = repository or DocumentRepository()

    async def create_document(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        knowledge_base_id: UUID,
        created_by: UUID,
        filename: str,
        content_type: str,
        byte_size: int,
        checksum_sha256: str,
        created_at: datetime | None = None,
    ) -> DocumentRow:
        document_id = uuid4()
        return await self._repository.create_document(
            session,
            organization_id=organization_id,
            document_id=document_id,
            knowledge_base_id=knowledge_base_id,
            created_by=created_by,
            filename=validate_filename(filename),
            content_type=validate_content_type(content_type),
            byte_size=validate_byte_size(byte_size),
            checksum_sha256=validate_checksum(checksum_sha256),
            object_key=object_key_for(organization_id, knowledge_base_id, document_id),
            created_at=created_at or datetime.now(UTC),
        )

    async def transition(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        target: DocumentStatus,
        error_message: str | None = None,
        ready_at: datetime | None = None,
        changed_at: datetime | None = None,
    ) -> DocumentRow:
        row = await self._repository.lock_document(session, organization_id, document_id)
        previous = DocumentStatus(row.status)
        state = transition(
            _state_of(row),
            target,
            error_message=error_message,
            ready_at=ready_at,
        )
        if previous is DocumentStatus.FAILED and state.status is DocumentStatus.CHUNKING:
            await self._repository.clear_chunks(session, row)
        await self._repository.apply_state(
            session,
            row,
            state,
            previous=previous,
            changed_at=changed_at or datetime.now(UTC),
        )
        return row

    async def add_chunk(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        index_version: int,
        chunk_index: int,
        text: str,
        token_count: int,
        heading_path: str | None = None,
        page_start: int | None = None,
        page_end: int | None = None,
        char_start: int | None = None,
        char_end: int | None = None,
        parent_chunk_id: UUID | None = None,
        created_at: datetime | None = None,
    ) -> ChunkRow:
        row = await self._repository.lock_document(session, organization_id, document_id)
        if row.status != DocumentStatus.CHUNKING.value:
            raise DocumentError(
                "invalid_chunk",
                "Chunks can be stored only while the document is chunking.",
            )
        version = validate_non_negative(index_version, "index_version")
        if row.index_version is not None and row.index_version != version:
            raise DocumentError(
                "invalid_chunk",
                "Chunk index_version does not match the document.",
            )
        validate_optional_range(page_start, page_end, field_name="page", minimum=1)
        validate_optional_range(char_start, char_end, field_name="character offset", minimum=0)
        return await self._repository.add_chunk(
            session,
            row,
            chunk_id=uuid4(),
            index_version=version,
            chunk_index=validate_non_negative(chunk_index, "chunk_index"),
            text=validate_chunk_text(text),
            token_count=validate_non_negative(token_count, "token_count"),
            heading_path=heading_path,
            page_start=page_start,
            page_end=page_end,
            char_start=char_start,
            char_end=char_end,
            parent_chunk_id=parent_chunk_id,
            created_at=created_at or datetime.now(UTC),
        )

    async def record_job(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        stage: DocumentStatus,
        status: JobStatus,
        attempt: int,
        celery_task_id: str | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        error_message: str | None = None,
    ) -> IngestionJobRow:
        cleaned_error = validate_job(
            stage=stage,
            status=status,
            attempt=attempt,
            error_message=error_message,
        )
        document = await self._repository.lock_document(session, organization_id, document_id)
        validate_job_for_document(_state_of(document), stage=stage, attempt=attempt)
        started, finished = _job_times(status, started_at, finished_at)
        if celery_task_id is not None and (
            not isinstance(celery_task_id, str) or not celery_task_id.strip()
        ):
            raise DocumentError("invalid_job", "celery_task_id must be empty or text.")
        return await self._repository.add_job(
            session,
            organization_id=organization_id,
            job_id=uuid4(),
            document_id=document_id,
            stage=stage.value,
            status=status.value,
            attempt=attempt,
            celery_task_id=None if celery_task_id is None else celery_task_id.strip(),
            started_at=started,
            finished_at=finished,
            error_message=cleaned_error,
        )


def _state_of(row: DocumentRow) -> DocumentState:
    return DocumentState(
        status=DocumentStatus(row.status),
        error_stage=None if row.error_stage is None else DocumentStatus(row.error_stage),
        error_message=row.error_message,
        attempt_count=row.attempt_count,
        ready_at=row.ready_at,
    )


def _job_times(
    status: JobStatus,
    started_at: datetime | None,
    finished_at: datetime | None,
) -> tuple[datetime | None, datetime | None]:
    if status is JobStatus.QUEUED:
        if started_at is not None or finished_at is not None:
            raise DocumentError("invalid_job", "A queued job has no start or finish time.")
        return None, None
    if started_at is None or started_at.tzinfo is None:
        raise DocumentError("invalid_job", "A started job requires a timezone-aware started_at.")
    if status is JobStatus.RUNNING:
        if finished_at is not None:
            raise DocumentError("invalid_job", "A running job has no finish time.")
        return started_at, None
    if finished_at is None or finished_at.tzinfo is None or finished_at < started_at:
        raise DocumentError(
            "invalid_job", "A finished job requires a finish time at or after start."
        )
    return started_at, finished_at
