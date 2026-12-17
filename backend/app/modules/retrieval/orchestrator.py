"""Hybrid retrieval orchestration.

Flow: embed the query once, retrieve vector and keyword candidates together,
fuse by rank, then rerank only that candidate pool.
"""

import asyncio
from collections.abc import Sequence

from app.modules.retrieval.errors import RetrievalError
from app.modules.retrieval.models import (
    RankedResult,
    RetrievalCandidate,
    RetrievalConfiguration,
    RetrievalQuery,
    RetrievalResult,
)
from app.modules.retrieval.protocols import (
    KeywordRetriever,
    QueryEmbedder,
    Reranker,
    VectorRetriever,
)
from app.modules.retrieval.rrf import reciprocal_rank_fusion


class RetrievalOrchestrator:
    """Run one hybrid search with injected ports."""

    def __init__(
        self,
        embedder: QueryEmbedder,
        vector_retriever: VectorRetriever,
        keyword_retriever: KeywordRetriever,
        reranker: Reranker,
    ) -> None:
        self._embedder = embedder
        self._vector_retriever = vector_retriever
        self._keyword_retriever = keyword_retriever
        self._reranker = reranker

    async def search(
        self,
        query: RetrievalQuery,
        configuration: RetrievalConfiguration | None = None,
    ) -> RetrievalResult:
        settings = configuration or RetrievalConfiguration()
        embedding = await self._embedder.embed_query(query.text)
        vector_hits, keyword_hits = await asyncio.gather(
            self._vector_retriever.search(query, embedding, settings.dense_top_n),
            self._keyword_retriever.search(query, settings.bm25_top_n),
        )
        vector_candidates = self._limit(vector_hits, settings.dense_top_n, query)
        keyword_candidates = self._limit(keyword_hits, settings.bm25_top_n, query)
        fused = reciprocal_rank_fusion(
            [vector_candidates, keyword_candidates],
            rrf_k=settings.rrf_k,
        )
        rerank_input = fused[: settings.max_rerank_candidates]
        reranked = await self._reranker.rerank(query, rerank_input, settings.final_top_k)
        results = self._validated_rerank(rerank_input, reranked, settings.final_top_k)
        return RetrievalResult(
            results=tuple(results),
            vector_candidate_count=len(vector_candidates),
            keyword_candidate_count=len(keyword_candidates),
            fused_candidate_count=len(fused),
        )

    def _limit(
        self,
        hits: Sequence[RetrievalCandidate],
        top_n: int,
        query: RetrievalQuery,
    ) -> list[RetrievalCandidate]:
        limited = list(hits)[:top_n]
        for candidate in limited:
            self._require_scope(candidate, query)
        return limited

    def _require_scope(self, candidate: RetrievalCandidate, query: RetrievalQuery) -> None:
        chunk = candidate.chunk
        in_scope = (
            chunk.organization_id == query.organization_id
            and chunk.knowledge_base_id == query.knowledge_base_id
            and chunk.index_version == query.index_version
        )
        if not in_scope:
            raise RetrievalError(
                "tenant_scope_mismatch",
                f"Retriever returned chunk {chunk.chunk_id} outside the query scope.",
            )

    def _validated_rerank(
        self,
        candidates: Sequence[RankedResult],
        reranked: Sequence[RankedResult],
        top_k: int,
    ) -> list[RankedResult]:
        allowed = {item.chunk.chunk_id: item.chunk for item in candidates}
        output: list[RankedResult] = []
        for item in list(reranked)[:top_k]:
            original = allowed.get(item.chunk.chunk_id)
            if original is None:
                raise RetrievalError(
                    "reranker_scope",
                    f"Reranker returned chunk {item.chunk.chunk_id}, which was not a candidate.",
                )
            if item.chunk.content != original.content:
                raise RetrievalError(
                    "reranker_scope",
                    f"Reranker altered the content of chunk {item.chunk.chunk_id}.",
                )
            output.append(item)
        return output
