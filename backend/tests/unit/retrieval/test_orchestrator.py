import asyncio
from collections.abc import Sequence
from dataclasses import replace

import pytest

from app.modules.retrieval.errors import RetrievalError
from app.modules.retrieval.fakes import (
    FakeEmbedder,
    FakeKeywordRetriever,
    FakeReranker,
    FakeVectorRetriever,
)
from app.modules.retrieval.models import (
    RankedResult,
    RetrievalCandidate,
    RetrievalConfiguration,
    RetrievalQuery,
)
from app.modules.retrieval.orchestrator import RetrievalOrchestrator
from app.modules.retrieval.protocols import Reranker
from tests.unit.retrieval.helpers import candidate, chunk, query


def _orchestrator(
    vector: Sequence[RetrievalCandidate],
    keyword: Sequence[RetrievalCandidate],
    embedder: FakeEmbedder | None = None,
    reranker: FakeReranker | None = None,
) -> tuple[
    RetrievalOrchestrator, FakeEmbedder, FakeVectorRetriever, FakeKeywordRetriever, FakeReranker
]:
    embedder = embedder or FakeEmbedder()
    vector_retriever = FakeVectorRetriever(vector)
    keyword_retriever = FakeKeywordRetriever(keyword)
    reranker = reranker or FakeReranker()
    orchestrator = RetrievalOrchestrator(
        embedder,
        vector_retriever,
        keyword_retriever,
        reranker,
    )
    return orchestrator, embedder, vector_retriever, keyword_retriever, reranker


@pytest.mark.asyncio
async def test_embedding_happens_once_and_both_retrievers_see_the_query_scope() -> None:
    orchestrator, embedder, vector, keyword, reranker = _orchestrator(
        [candidate("a", "vector", 1, 0.4, content="short")],
        [candidate("b", "keyword", 1, 8.0, content="a longer keyword passage")],
    )

    result = await orchestrator.search(query())

    assert embedder.texts == ["How does rank fusion work?"]
    assert vector.embeddings == [(1.0, 0.0)]
    assert vector.top_n_values == [100]
    assert keyword.top_n_values == [100]
    assert vector.queries[0].organization_id == "org-1"
    assert keyword.queries[0].knowledge_base_id == "kb-1"
    assert keyword.queries[0].index_version == 1
    assert result.vector_candidate_count == 1
    assert result.keyword_candidate_count == 1
    assert result.fused_candidate_count == 2
    assert reranker.candidate_ids[0] == ("a", "b")
    assert {item.chunk.chunk_id for item in result.results} <= {"a", "b"}
    assert all(item.rerank_score is not None for item in result.results)


@pytest.mark.asyncio
async def test_retrievers_run_concurrently() -> None:
    vector_started = asyncio.Event()
    keyword_started = asyncio.Event()
    release = asyncio.Event()

    class BlockingVector:
        async def search(
            self,
            search_query: RetrievalQuery,
            embedding: Sequence[float],
            top_n: int,
        ) -> list[RetrievalCandidate]:
            del search_query, embedding, top_n
            vector_started.set()
            await release.wait()
            return [candidate("a", "vector", 1, 0.5)]

    class BlockingKeyword:
        async def search(
            self,
            search_query: RetrievalQuery,
            top_n: int,
        ) -> list[RetrievalCandidate]:
            del search_query, top_n
            keyword_started.set()
            await release.wait()
            return [candidate("b", "keyword", 1, 0.5)]

    orchestrator = RetrievalOrchestrator(
        FakeEmbedder(),
        BlockingVector(),
        BlockingKeyword(),
        FakeReranker(),
    )

    async def release_when_both_have_started() -> None:
        await vector_started.wait()
        await keyword_started.wait()
        release.set()

    search_task = asyncio.create_task(orchestrator.search(query()))
    release_task = asyncio.create_task(release_when_both_have_started())
    done, pending = await asyncio.wait(
        {search_task, release_task},
        timeout=1,
        return_when=asyncio.ALL_COMPLETED,
    )

    assert pending == set()
    assert search_task in done
    assert {item.chunk.chunk_id for item in search_task.result().results} == {"a", "b"}


@pytest.mark.asyncio
async def test_retriever_failure_propagates_and_skips_reranking() -> None:
    class FailingVector:
        async def search(
            self,
            search_query: RetrievalQuery,
            embedding: Sequence[float],
            top_n: int,
        ) -> list[RetrievalCandidate]:
            del search_query, embedding, top_n
            raise RuntimeError("vector index down")

    reranker = FakeReranker()
    orchestrator = RetrievalOrchestrator(
        FakeEmbedder(),
        FailingVector(),
        FakeKeywordRetriever([candidate("b", "keyword", 1, 1.0)]),
        reranker,
    )

    with pytest.raises(RuntimeError, match="vector index down"):
        await orchestrator.search(query())
    assert reranker.candidate_ids == []


@pytest.mark.asyncio
async def test_embedding_failure_does_not_call_retrievers() -> None:
    class FailingEmbedder:
        async def embed_query(self, text: str) -> tuple[float, ...]:
            del text
            raise RuntimeError("embedder down")

    vector = FakeVectorRetriever([])
    keyword = FakeKeywordRetriever([])
    orchestrator = RetrievalOrchestrator(FailingEmbedder(), vector, keyword, FakeReranker())

    with pytest.raises(RuntimeError, match="embedder down"):
        await orchestrator.search(query())
    assert vector.queries == []
    assert keyword.queries == []


@pytest.mark.asyncio
async def test_candidate_pool_is_capped_before_reranking() -> None:
    reranker = FakeReranker()
    orchestrator, _, _, _, _ = _orchestrator(
        [
            candidate("a", "vector", 1, 0.9, content="aa"),
            candidate("b", "vector", 2, 0.8, content="bbb"),
            candidate("c", "vector", 3, 0.7, content="cccc"),
        ],
        [],
        reranker=reranker,
    )

    await orchestrator.search(
        query(),
        RetrievalConfiguration(dense_top_n=3, max_rerank_candidates=2, final_top_k=2),
    )

    assert reranker.candidate_ids == [("a", "b")]


@pytest.mark.asyncio
async def test_retriever_results_are_truncated_to_the_requested_depth() -> None:
    vector = FakeVectorRetriever(
        [
            candidate("a", "vector", 1, 0.9),
            candidate("b", "vector", 2, 0.8),
            candidate("c", "vector", 3, 0.7),
        ]
    )
    orchestrator = RetrievalOrchestrator(
        FakeEmbedder(),
        vector,
        FakeKeywordRetriever([]),
        FakeReranker(),
    )

    result = await orchestrator.search(
        query(), RetrievalConfiguration(dense_top_n=2, final_top_k=2)
    )

    assert result.vector_candidate_count == 2
    assert result.fused_candidate_count == 2


@pytest.mark.asyncio
async def test_empty_retrieval_still_calls_the_reranker_with_an_empty_pool() -> None:
    reranker = FakeReranker()
    orchestrator, _, _, _, _ = _orchestrator([], [], reranker=reranker)

    result = await orchestrator.search(query(), RetrievalConfiguration(final_top_k=3))

    assert result.results == ()
    assert result.fused_candidate_count == 0
    assert reranker.candidate_ids == [()]


@pytest.mark.asyncio
async def test_chunk_outside_the_query_scope_is_rejected() -> None:
    foreign = candidate(
        "foreign",
        "vector",
        1,
        0.5,
        chunk_obj=chunk("foreign", organization_id="org-2"),
    )
    orchestrator, _, _, _, reranker = _orchestrator([foreign], [])

    with pytest.raises(RetrievalError, match="outside the query scope") as caught:
        await orchestrator.search(query())
    assert caught.value.code == "tenant_scope_mismatch"
    assert reranker.candidate_ids == []


@pytest.mark.asyncio
async def test_reranker_cannot_introduce_a_new_chunk() -> None:
    class ExpandingReranker:
        async def rerank(
            self,
            search_query: RetrievalQuery,
            candidates: Sequence[RankedResult],
            top_k: int,
        ) -> list[RankedResult]:
            del search_query, top_k
            extra = RankedResult(
                chunk=chunk("smuggled", content="not retrieved"),
                contributions=(),
                fused_score=None,
                rerank_score=9.0,
                final_rank=1,
            )
            return [extra, *candidates]

    orchestrator = RetrievalOrchestrator(
        FakeEmbedder(),
        FakeVectorRetriever([candidate("a", "vector", 1, 0.4)]),
        FakeKeywordRetriever([]),
        ExpandingReranker(),
    )

    with pytest.raises(RetrievalError, match="was not a candidate"):
        await orchestrator.search(query())


def _search_with_rerank(reranker: Reranker, *, final_top_k: int = 5):
    orchestrator = RetrievalOrchestrator(
        FakeEmbedder(),
        FakeVectorRetriever(
            [
                candidate("a", "vector", 1, 0.4, content="short"),
                candidate("b", "vector", 2, 0.3, content="a longer passage"),
            ]
        ),
        FakeKeywordRetriever([]),
        reranker,
    )
    return orchestrator.search(
        query(),
        RetrievalConfiguration(dense_top_n=2, final_top_k=final_top_k),
    )


@pytest.mark.asyncio
async def test_reranker_order_keeps_the_original_chunk_and_fusion_metadata() -> None:
    seen: list[RankedResult] = []

    class ReverseReranker:
        async def rerank(
            self,
            search_query: RetrievalQuery,
            candidates: Sequence[RankedResult],
            top_k: int,
        ) -> list[RankedResult]:
            del search_query, top_k
            seen.extend(candidates)
            ordered = list(reversed(candidates))
            return [
                replace(item, rerank_score=float(position), final_rank=position)
                for position, item in enumerate(ordered, start=1)
            ]

    result = await _search_with_rerank(ReverseReranker())

    assert [item.chunk.chunk_id for item in result.results] == ["b", "a"]
    assert result.results[0].chunk is seen[1].chunk
    assert result.results[1].chunk is seen[0].chunk
    assert result.results[0].contributions == seen[1].contributions
    assert result.results[0].fused_score == seen[1].fused_score
    assert result.results[0].rerank_score == 1.0


@pytest.mark.asyncio
async def test_reranker_cannot_substitute_a_reconstructed_chunk() -> None:
    class ReconstructedReranker:
        async def rerank(
            self,
            search_query: RetrievalQuery,
            candidates: Sequence[RankedResult],
            top_k: int,
        ) -> list[RankedResult]:
            del search_query, top_k
            original = candidates[0]
            copy = chunk(original.chunk.chunk_id, content=original.chunk.content)
            return [replace(original, chunk=copy, rerank_score=1.0)]

    with pytest.raises(RetrievalError, match="different object") as caught:
        await _search_with_rerank(ReconstructedReranker(), final_top_k=1)
    assert caught.value.code == "reranker_scope"


@pytest.mark.asyncio
async def test_reranker_cannot_return_the_same_chunk_twice() -> None:
    class DuplicateReranker:
        async def rerank(
            self,
            search_query: RetrievalQuery,
            candidates: Sequence[RankedResult],
            top_k: int,
        ) -> list[RankedResult]:
            del search_query, top_k
            item = candidates[0]
            return [
                replace(item, rerank_score=1.0, final_rank=1),
                replace(item, rerank_score=0.5, final_rank=2),
            ]

    with pytest.raises(RetrievalError, match="more than once") as caught:
        await _search_with_rerank(DuplicateReranker(), final_top_k=2)
    assert caught.value.code == "reranker_scope"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda item: replace(item, contributions=(), rerank_score=1.0), "ranking metadata"),
        (lambda item: replace(item, fused_score=0.0, rerank_score=1.0), "ranking metadata"),
    ],
)
async def test_reranker_cannot_change_fusion_metadata(mutate, match: str) -> None:
    class MutatingReranker:
        async def rerank(
            self,
            search_query: RetrievalQuery,
            candidates: Sequence[RankedResult],
            top_k: int,
        ) -> list[RankedResult]:
            del search_query, top_k
            return [mutate(candidates[0])]

    with pytest.raises(RetrievalError, match=match):
        await _search_with_rerank(MutatingReranker(), final_top_k=1)


@pytest.mark.asyncio
@pytest.mark.parametrize("score", [float("nan"), float("inf"), float("-inf"), True, None])
async def test_reranker_scores_must_be_finite_numbers(score: float | None) -> None:
    class ScoredReranker:
        async def rerank(
            self,
            search_query: RetrievalQuery,
            candidates: Sequence[RankedResult],
            top_k: int,
        ) -> list[RankedResult]:
            del search_query, top_k
            return [replace(candidates[0], rerank_score=score)]

    with pytest.raises(RetrievalError, match="finite") as caught:
        await _search_with_rerank(ScoredReranker(), final_top_k=1)
    assert caught.value.code == "reranker_scope"


@pytest.mark.asyncio
async def test_reranker_cannot_return_more_results_than_top_k() -> None:
    class OverflowReranker:
        async def rerank(
            self,
            search_query: RetrievalQuery,
            candidates: Sequence[RankedResult],
            top_k: int,
        ) -> list[RankedResult]:
            del search_query, top_k
            return [
                replace(item, rerank_score=1.0, final_rank=position)
                for position, item in enumerate(candidates, start=1)
            ]

    with pytest.raises(RetrievalError, match="above top_k") as caught:
        await _search_with_rerank(OverflowReranker(), final_top_k=1)
    assert caught.value.code == "reranker_scope"


def test_orchestrator_module_does_not_import_vendor_clients() -> None:
    from pathlib import Path

    import app.modules.retrieval.orchestrator as orchestrator

    source = Path(orchestrator.__file__).read_text(encoding="utf-8").lower()
    assert "qdrant" not in source
    assert "opensearch" not in source
    assert "sentence_transformers" not in source
