"""Vendor-neutral retrieval ports.

These are the Phase 2 names for the roadmap's VectorIndex, LexicalIndex,
Embedder, and Reranker ports. Qdrant and OpenSearch adapters are later phases.
"""

from collections.abc import Sequence
from typing import Protocol

from app.modules.retrieval.models import (
    RankedResult,
    RetrievalCandidate,
    RetrievalQuery,
)


class QueryEmbedder(Protocol):
    """Embed a query string once per search."""

    async def embed_query(self, text: str) -> Sequence[float]:
        """Return the query vector for the configured embedding model."""


class VectorRetriever(Protocol):
    """Dense candidate retrieval. The query vector is supplied by the caller."""

    async def search(
        self,
        query: RetrievalQuery,
        embedding: Sequence[float],
        top_n: int,
    ) -> Sequence[RetrievalCandidate]:
        """Return at most ``top_n`` vector hits for this tenant and index version."""


class KeywordRetriever(Protocol):
    """Lexical candidate retrieval. Implementations own BM25 or its equivalent."""

    async def search(
        self,
        query: RetrievalQuery,
        top_n: int,
    ) -> Sequence[RetrievalCandidate]:
        """Return at most ``top_n`` keyword hits for this tenant and index version."""


class Reranker(Protocol):
    """Score an already retrieved candidate list. Never the whole corpus."""

    async def rerank(
        self,
        query: RetrievalQuery,
        candidates: Sequence[RankedResult],
        top_k: int,
    ) -> Sequence[RankedResult]:
        """Return at most ``top_k`` candidates with ``rerank_score`` populated."""
