"""Retrieval contracts.

Chunk text lives on ``RetrievedChunk`` only. Candidates and ranked results
point at that same object.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from app.modules.retrieval.errors import RetrievalError

RetrieverName = str
_RETRIEVERS = frozenset({"vector", "keyword"})
_DENSE_CAP = 250
_KEYWORD_CAP = 250
_FINAL_CAP = 20
_RERANK_CAP = 500


def _require_text(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RetrievalError("invalid_configuration", f"{field_name} must not be empty.")
    return value


def _require_identifier(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RetrievalError("invalid_configuration", f"{field_name} must not be empty.")
    return value


def _require_positive(value: int, field_name: str, cap: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise RetrievalError("invalid_configuration", f"{field_name} must be at least 1.")
    if cap is not None and value > cap:
        raise RetrievalError(
            "invalid_configuration",
            f"{field_name} exceeds the configured cap of {cap}.",
        )
    return value


@dataclass(frozen=True, slots=True)
class SourceLocation:
    """Where a chunk came from inside its source document."""

    document_title: str | None = None
    heading_path: str | None = None
    page_start: int | None = None
    page_end: int | None = None


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """One searchable passage. This is the only place passage text is stored."""

    chunk_id: str
    document_id: str
    knowledge_base_id: str
    organization_id: str
    index_version: int
    content: str
    source: SourceLocation = field(default_factory=SourceLocation)
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "chunk_id", _require_identifier(self.chunk_id, "chunk_id"))
        object.__setattr__(
            self, "document_id", _require_identifier(self.document_id, "document_id")
        )
        object.__setattr__(
            self,
            "knowledge_base_id",
            _require_identifier(self.knowledge_base_id, "knowledge_base_id"),
        )
        object.__setattr__(
            self,
            "organization_id",
            _require_identifier(self.organization_id, "organization_id"),
        )
        if isinstance(self.index_version, bool) or not isinstance(self.index_version, int):
            raise RetrievalError("invalid_configuration", "index_version must be an integer.")
        if self.index_version < 0:
            raise RetrievalError("invalid_configuration", "index_version must be at least 0.")
        object.__setattr__(self, "content", _require_text(self.content, "content"))
        if not isinstance(self.source, SourceLocation):
            raise RetrievalError("invalid_configuration", "source must be a SourceLocation.")
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))


@dataclass(frozen=True, slots=True)
class RetrievalQuery:
    """A query scoped to one published knowledge-base index."""

    text: str
    organization_id: str
    knowledge_base_id: str
    index_version: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", _require_text(self.text, "query"))
        object.__setattr__(
            self,
            "organization_id",
            _require_identifier(self.organization_id, "organization_id"),
        )
        object.__setattr__(
            self,
            "knowledge_base_id",
            _require_identifier(self.knowledge_base_id, "knowledge_base_id"),
        )
        if isinstance(self.index_version, bool) or not isinstance(self.index_version, int):
            raise RetrievalError("invalid_configuration", "index_version must be an integer.")
        if self.index_version < 0:
            raise RetrievalError("invalid_configuration", "index_version must be at least 0.")


@dataclass(frozen=True, slots=True)
class RetrievalConfiguration:
    """Candidate depths and the reference model names.

    Upper bounds match the approved operating caps. Values above a cap are
    rejected rather than silently reduced.
    """

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    dense_top_n: int = 100
    bm25_top_n: int = 100
    final_top_k: int = 5
    rrf_k: int = 60
    max_rerank_candidates: int = 500

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "embedding_model",
            _require_text(self.embedding_model, "embedding_model"),
        )
        object.__setattr__(
            self,
            "reranker_model",
            _require_text(self.reranker_model, "reranker_model"),
        )
        object.__setattr__(
            self, "dense_top_n", _require_positive(self.dense_top_n, "dense_top_n", _DENSE_CAP)
        )
        object.__setattr__(
            self, "bm25_top_n", _require_positive(self.bm25_top_n, "bm25_top_n", _KEYWORD_CAP)
        )
        object.__setattr__(
            self, "final_top_k", _require_positive(self.final_top_k, "final_top_k", _FINAL_CAP)
        )
        object.__setattr__(self, "rrf_k", _require_positive(self.rrf_k, "rrf_k"))
        object.__setattr__(
            self,
            "max_rerank_candidates",
            _require_positive(self.max_rerank_candidates, "max_rerank_candidates", _RERANK_CAP),
        )
        if self.final_top_k > self.max_rerank_candidates:
            raise RetrievalError(
                "invalid_configuration",
                "final_top_k cannot exceed max_rerank_candidates.",
            )


@dataclass(frozen=True, slots=True)
class RetrievalCandidate:
    """One hit from one retriever. ``score`` is that retriever's own score."""

    chunk: RetrievedChunk
    retriever: RetrieverName
    rank: int
    score: float

    def __post_init__(self) -> None:
        if not isinstance(self.chunk, RetrievedChunk):
            raise RetrievalError("invalid_configuration", "chunk must be a RetrievedChunk.")
        if self.retriever not in _RETRIEVERS:
            raise RetrievalError("invalid_configuration", "retriever must be vector or keyword.")
        if isinstance(self.rank, bool) or not isinstance(self.rank, int) or self.rank < 1:
            raise RetrievalError("invalid_configuration", "rank must be at least 1.")
        if isinstance(self.score, bool) or not isinstance(self.score, (int, float)):
            raise RetrievalError("invalid_configuration", "score must be numeric.")
        if not math.isfinite(self.score):
            raise RetrievalError("invalid_configuration", "score must be finite.")


@dataclass(frozen=True, slots=True)
class RankContribution:
    """A chunk's position in one retriever list. Raw scores stay on this object."""

    retriever: RetrieverName
    rank: int
    score: float


@dataclass(frozen=True, slots=True)
class RankedResult:
    """A fused, and possibly reranked, chunk. Text is still ``chunk.content``."""

    chunk: RetrievedChunk
    contributions: tuple[RankContribution, ...]
    fused_score: float | None = None
    rerank_score: float | None = None
    final_rank: int | None = None


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """The orchestrator's return value. Counts describe the candidate stages."""

    results: tuple[RankedResult, ...]
    vector_candidate_count: int
    keyword_candidate_count: int
    fused_candidate_count: int
