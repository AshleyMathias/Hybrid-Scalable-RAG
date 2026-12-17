"""Read and write document, chunk, job, and outbox rows in one transaction."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.tenant import assume_application_role, bind_organization
from app.modules.documents.errors import DocumentError
from app.modules.documents.lifecycle import DocumentState, DocumentStatus
from app.modules.documents.orm import ChunkRow, DocumentRow
from app.modules.ingestion.orm import IngestionJobRow, OutboxEventRow


class DocumentRepository:
    """Database access for the document module. Callers own the transaction."""

    async def create_document(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        knowledge_base_id: UUID,
        created_by: UUID,
        filename: str,
        content_type: str,
        byte_size: int,
        checksum_sha256: str,
        object_key: str,
        created_at: datetime,
    ) -> DocumentRow:
        await self.scope(session, organization_id)
        row = DocumentRow(
            id=document_id,
            organization_id=organization_id,
            knowledge_base_id=knowledge_base_id,
            filename=filename,
            content_type=content_type,
            byte_size=byte_size,
            checksum_sha256=checksum_sha256,
            object_key=object_key,
            status=DocumentStatus.PENDING_UPLOAD.value,
            error_stage=None,
            error_message=None,
            attempt_count=0,
            index_version=None,
            chunk_count=0,
            created_by=created_by,
            created_at=created_at,
            ready_at=None,
        )
        session.add(row)
        self._add_outbox(
            session,
            organization_id=organization_id,
            document_id=document_id,
            knowledge_base_id=knowledge_base_id,
            event_type="document.created",
            from_status=None,
            state=DocumentState(status=DocumentStatus.PENDING_UPLOAD),
            created_at=created_at,
        )
        await self._flush(session)
        return row

    async def lock_document(
        self,
        session: AsyncSession,
        organization_id: UUID,
        document_id: UUID,
    ) -> DocumentRow:
        await self.scope(session, organization_id)
        statement = select(DocumentRow).where(DocumentRow.id == document_id).with_for_update()
        row = (await session.execute(statement)).scalar_one_or_none()
        if row is None or row.organization_id != organization_id:
            raise DocumentError("not_found", "Document was not found.")
        return row

    async def apply_state(
        self,
        session: AsyncSession,
        row: DocumentRow,
        state: DocumentState,
        *,
        previous: DocumentStatus,
        changed_at: datetime,
    ) -> None:
        await self.scope(session, row.organization_id)
        row.status = state.status.value
        row.error_stage = None if state.error_stage is None else state.error_stage.value
        row.error_message = state.error_message
        row.attempt_count = state.attempt_count
        row.ready_at = state.ready_at
        self._add_outbox(
            session,
            organization_id=row.organization_id,
            document_id=row.id,
            knowledge_base_id=row.knowledge_base_id,
            event_type="document.transitioned",
            from_status=previous,
            state=state,
            created_at=changed_at,
        )
        await self._flush(session)

    async def clear_chunks(self, session: AsyncSession, row: DocumentRow) -> None:
        """Remove chunk rows left by a failed chunking attempt.

        Parent links use ON DELETE RESTRICT, so leaves are deleted before
        the chunks they reference. The document's inventory is reset with them.
        """

        await self.scope(session, row.organization_id)
        for _ in range(1000):
            referenced = select(ChunkRow.parent_chunk_id).where(
                ChunkRow.document_id == row.id,
                ChunkRow.parent_chunk_id.is_not(None),
            )
            result = await session.execute(
                delete(ChunkRow).where(
                    ChunkRow.document_id == row.id,
                    ChunkRow.id.not_in(referenced),
                )
            )
            if result.rowcount == 0:
                break
        else:
            raise DocumentError(
                "constraint_violation",
                "Chunk parent links could not be cleared.",
            )
        row.chunk_count = 0
        row.index_version = None

    async def add_chunk(
        self,
        session: AsyncSession,
        row: DocumentRow,
        *,
        chunk_id: UUID,
        index_version: int,
        chunk_index: int,
        text: str,
        token_count: int,
        heading_path: str | None,
        page_start: int | None,
        page_end: int | None,
        char_start: int | None,
        char_end: int | None,
        parent_chunk_id: UUID | None,
        created_at: datetime,
    ) -> ChunkRow:
        await self.scope(session, row.organization_id)
        if row.index_version is None:
            row.index_version = index_version
        chunk = ChunkRow(
            id=chunk_id,
            organization_id=row.organization_id,
            knowledge_base_id=row.knowledge_base_id,
            document_id=row.id,
            index_version=index_version,
            chunk_index=chunk_index,
            parent_chunk_id=parent_chunk_id,
            text=text,
            token_count=token_count,
            heading_path=heading_path,
            page_start=page_start,
            page_end=page_end,
            char_start=char_start,
            char_end=char_end,
            vector_indexed=False,
            lexical_indexed=False,
            created_at=created_at,
        )
        session.add(chunk)
        row.chunk_count += 1
        await self._flush(session)
        return chunk

    async def add_job(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        job_id: UUID,
        document_id: UUID,
        stage: str,
        status: str,
        attempt: int,
        celery_task_id: str | None,
        started_at: datetime | None,
        finished_at: datetime | None,
        error_message: str | None,
    ) -> IngestionJobRow:
        await self.scope(session, organization_id)
        document = (
            await session.execute(select(DocumentRow).where(DocumentRow.id == document_id))
        ).scalar_one_or_none()
        if document is None or document.organization_id != organization_id:
            raise DocumentError("not_found", "Document was not found.")
        job = IngestionJobRow(
            id=job_id,
            organization_id=organization_id,
            document_id=document_id,
            stage=stage,
            status=status,
            celery_task_id=celery_task_id,
            attempt=attempt,
            started_at=started_at,
            finished_at=finished_at,
            error_message=error_message,
        )
        session.add(job)
        await self._flush(session)
        return job

    async def list_documents(
        self, session: AsyncSession, organization_id: UUID
    ) -> list[DocumentRow]:
        await self.scope(session, organization_id)
        result = await session.execute(select(DocumentRow).order_by(DocumentRow.created_at))
        return list(result.scalars())

    async def list_outbox(
        self, session: AsyncSession, organization_id: UUID
    ) -> list[OutboxEventRow]:
        await self.scope(session, organization_id)
        result = await session.execute(select(OutboxEventRow).order_by(OutboxEventRow.created_at))
        return list(result.scalars())

    async def scope(self, session: AsyncSession, organization_id: UUID) -> None:
        if not isinstance(organization_id, UUID):
            raise DocumentError("tenant_scope", "organization_id must be a server-side UUID.")
        await assume_application_role(session)
        await bind_organization(session, organization_id)

    def _add_outbox(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        document_id: UUID,
        knowledge_base_id: UUID,
        event_type: str,
        from_status: DocumentStatus | None,
        state: DocumentState,
        created_at: datetime,
    ) -> None:
        session.add(
            OutboxEventRow(
                id=uuid4(),
                organization_id=organization_id,
                aggregate_type="document",
                aggregate_id=document_id,
                event_type=event_type,
                payload={
                    "document_id": str(document_id),
                    "knowledge_base_id": str(knowledge_base_id),
                    "from_status": None if from_status is None else from_status.value,
                    "to_status": state.status.value,
                    "error_stage": None if state.error_stage is None else state.error_stage.value,
                    "attempt_count": state.attempt_count,
                },
                created_at=created_at,
                published_at=None,
            )
        )

    async def _flush(self, session: AsyncSession) -> None:
        try:
            await session.flush()
        except IntegrityError as exc:
            raise _translate(exc) from exc


def _translate(exc: IntegrityError) -> DocumentError:
    orig = exc.orig
    cause = getattr(orig, "__cause__", None)
    constraint = str(getattr(cause, "constraint_name", "") or "")
    sqlstate = str(getattr(orig, "sqlstate", "") or "")
    if constraint == "uq_chunks_identity" or "uq_chunks_identity" in str(orig):
        return DocumentError("duplicate_chunk", "A chunk with this identity already exists.")
    if sqlstate == "23503":
        return DocumentError(
            "invalid_relationship",
            "The row references a missing or cross-tenant parent.",
        )
    if sqlstate == "23505":
        return DocumentError("constraint_violation", "The row duplicates an existing key.")
    return DocumentError("constraint_violation", "The row was rejected by the database.")
