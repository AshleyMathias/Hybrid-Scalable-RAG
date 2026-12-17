import pytest

from app.modules.retrieval.fakes import FakeReranker
from app.modules.retrieval.models import RankContribution, RankedResult
from app.modules.retrieval.rrf import reciprocal_rank_fusion
from tests.unit.retrieval.helpers import candidate, query


@pytest.mark.asyncio
async def test_fake_reranker_orders_by_content_length_and_limits_top_k() -> None:
    fused = reciprocal_rank_fusion(
        [
            [
                candidate("short", "vector", 1, 0.2, content="tiny"),
                candidate("long", "vector", 2, 0.1, content="a much longer passage"),
            ]
        ]
    )
    reranker = FakeReranker()

    reranked = await reranker.rerank(query(), fused, top_k=1)

    assert [item.chunk.chunk_id for item in reranked] == ["long"]
    assert reranked[0].rerank_score == len("a much longer passage")
    assert reranked[0].final_rank == 1
    assert reranked[0].fused_score == fused[1].fused_score
    assert reranker.top_k_values == [1]


@pytest.mark.asyncio
async def test_reranker_preserves_metadata_and_does_not_copy_or_change_text() -> None:
    original = candidate(
        "a",
        "vector",
        1,
        0.4,
        content="unchanged passage",
    )
    fused = reciprocal_rank_fusion([[original]])
    reranked = await FakeReranker().rerank(query(), fused, top_k=5)

    assert len(reranked) == 1
    assert reranked[0].chunk is original.chunk
    assert reranked[0].chunk.content == "unchanged passage"
    assert reranked[0].chunk.metadata["origin"] == "a"
    assert reranked[0].chunk.source.document_title == "Title a"
    assert reranked[0].chunk.organization_id == "org-1"
    assert reranked[0].contributions == (RankContribution(retriever="vector", rank=1, score=0.4),)


@pytest.mark.asyncio
async def test_reranker_empty_candidate_list_returns_empty() -> None:
    reranked = await FakeReranker().rerank(query(), [], top_k=3)
    assert reranked == []


@pytest.mark.asyncio
async def test_reranker_rejects_invalid_top_k() -> None:
    with pytest.raises(Exception, match="top_k"):
        await FakeReranker().rerank(query(), [], top_k=0)


def test_ranked_result_can_be_built_without_duplicating_the_chunk() -> None:
    fused = reciprocal_rank_fusion([[candidate("a", "keyword", 1, 1.5, content="body")]])
    again = RankedResult(
        chunk=fused[0].chunk,
        contributions=fused[0].contributions,
        fused_score=fused[0].fused_score,
        rerank_score=3.0,
        final_rank=1,
    )
    assert again.chunk is fused[0].chunk
