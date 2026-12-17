"""Builders for retrieval unit tests."""

from app.modules.retrieval.models import (
    RetrievalCandidate,
    RetrievalQuery,
    RetrievedChunk,
    SourceLocation,
)


def chunk(
    chunk_id: str,
    content: str = "passage",
    *,
    organization_id: str = "org-1",
    knowledge_base_id: str = "kb-1",
    index_version: int = 1,
    document_id: str | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=document_id or f"doc-{chunk_id}",
        knowledge_base_id=knowledge_base_id,
        organization_id=organization_id,
        index_version=index_version,
        content=content,
        source=SourceLocation(document_title=f"Title {chunk_id}", page_start=1, page_end=1),
        metadata={"origin": chunk_id},
    )


def candidate(
    chunk_id: str,
    retriever: str,
    rank: int,
    score: float,
    content: str | None = None,
    chunk_obj: RetrievedChunk | None = None,
) -> RetrievalCandidate:
    return RetrievalCandidate(
        chunk=chunk_obj or chunk(chunk_id, content or f"passage {chunk_id}"),
        retriever=retriever,
        rank=rank,
        score=score,
    )


def query() -> RetrievalQuery:
    return RetrievalQuery(
        text="How does rank fusion work?",
        organization_id="org-1",
        knowledge_base_id="kb-1",
        index_version=1,
    )
