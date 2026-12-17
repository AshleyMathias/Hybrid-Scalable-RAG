"""Deterministic test doubles. These are not production indexes."""

from collections.abc import Sequence
from dataclasses import replace

from app.modules.retrieval.errors import RetrievalError
from app.modules.retrieval.models import RankedResult, RetrievalCandidate, RetrievalQuery


class FakeEmbedder:
    """Return one fixed vector and record every text it embeds."""

    def __init__(self, vector: tuple[float, ...] = (1.0, 0.0)) -> None:
        self.vector = vector
        self.texts: list[str] = []

    async def embed_query(self, text: str) -> tuple[float, ...]:
        self.texts.append(text)
        return self.vector


class FakeVectorRetriever:
    """Return a scripted vector list and record the embedding it received."""

    def __init__(self, results: Sequence[RetrievalCandidate]) -> None:
        self.results = list(results)
        self.embeddings: list[Sequence[float]] = []
        self.queries: list[RetrievalQuery] = []
        self.top_n_values: list[int] = []

    async def search(
        self,
        query: RetrievalQuery,
        embedding: Sequence[float],
        top_n: int,
    ) -> list[RetrievalCandidate]:
        self.queries.append(query)
        self.embeddings.append(embedding)
        self.top_n_values.append(top_n)
        return list(self.results)


class FakeKeywordRetriever:
    """Return a scripted keyword list."""

    def __init__(self, results: Sequence[RetrievalCandidate]) -> None:
        self.results = list(results)
        self.queries: list[RetrievalQuery] = []
        self.top_n_values: list[int] = []

    async def search(self, query: RetrievalQuery, top_n: int) -> list[RetrievalCandidate]:
        self.queries.append(query)
        self.top_n_values.append(top_n)
        return list(self.results)


class FakeReranker:
    """Order candidates by content length, then chunk id. No model weights."""

    def __init__(self) -> None:
        self.candidate_ids: list[tuple[str, ...]] = []
        self.top_k_values: list[int] = []

    async def rerank(
        self,
        query: RetrievalQuery,
        candidates: Sequence[RankedResult],
        top_k: int,
    ) -> list[RankedResult]:
        del query
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
            raise RetrievalError("invalid_configuration", "top_k must be at least 1.")
        self.candidate_ids.append(tuple(item.chunk.chunk_id for item in candidates))
        self.top_k_values.append(top_k)
        if not candidates:
            return []
        ordered = sorted(
            candidates,
            key=lambda item: (-len(item.chunk.content), item.chunk.chunk_id),
        )
        return [
            replace(
                item,
                rerank_score=float(len(item.chunk.content)),
                final_rank=position,
            )
            for position, item in enumerate(ordered[:top_k], start=1)
        ]
