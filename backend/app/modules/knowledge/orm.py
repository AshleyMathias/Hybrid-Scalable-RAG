"""Knowledge-base rows. There is no knowledge-base API in this phase."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class KnowledgeBaseRow(Base):
    __tablename__ = "knowledge_bases"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_knowledge_bases_org_id"),
        UniqueConstraint("organization_id", "name", name="uq_knowledge_bases_org_name"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_model: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    reranker_model: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_strategy: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_overlap: Mapped[int] = mapped_column(Integer, nullable=False)
    dense_top_n: Mapped[int] = mapped_column(Integer, nullable=False)
    bm25_top_n: Mapped[int] = mapped_column(Integer, nullable=False)
    final_top_k: Mapped[int] = mapped_column(Integer, nullable=False)
    rrf_k: Mapped[int] = mapped_column(Integer, nullable=False)
    context_token_budget: Mapped[int] = mapped_column(Integer, nullable=False)
    generation_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    published_index_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
