import pytest

from app.modules.retrieval.errors import RetrievalError
from app.modules.retrieval.rrf import reciprocal_rank_fusion
from tests.unit.retrieval.helpers import candidate, chunk


def test_rrf_uses_ranks_and_rewards_chunks_in_both_lists() -> None:
    shared = chunk("b", "shared passage")
    fused = reciprocal_rank_fusion(
        [
            [
                candidate("a", "vector", 1, 0.9, content="alpha"),
                candidate("b", "vector", 2, 0.8, chunk_obj=shared),
            ],
            [
                candidate("b", "keyword", 1, 10.0, chunk_obj=shared),
                candidate("c", "keyword", 2, 2.0, content="gamma"),
            ],
        ],
        rrf_k=60,
    )

    assert [item.chunk.chunk_id for item in fused] == ["b", "a", "c"]
    assert fused[0].fused_score == pytest.approx(1 / 62 + 1 / 61)
    assert fused[1].fused_score == pytest.approx(1 / 61)
    assert fused[2].fused_score == pytest.approx(1 / 62)
    assert fused[0].chunk is shared
    assert [item.retriever for item in fused[0].contributions] == ["vector", "keyword"]
    assert [item.score for item in fused[0].contributions] == [0.8, 10.0]


def test_raw_scores_do_not_change_fusion() -> None:
    fused = reciprocal_rank_fusion(
        [
            [candidate("a", "vector", 1, 0.01)],
            [
                candidate("c", "keyword", 1, 999.0),
                candidate("b", "keyword", 2, 50.0),
            ],
        ]
    )

    assert [item.chunk.chunk_id for item in fused] == ["a", "c", "b"]
    assert fused[0].fused_score == pytest.approx(fused[1].fused_score)
    assert fused[1].fused_score == pytest.approx(1 / 61)
    assert fused[1].fused_score != pytest.approx(999.0)


def test_equal_scores_keep_first_seen_order() -> None:
    fused = reciprocal_rank_fusion(
        [
            [candidate("b", "vector", 1, 0.2)],
            [candidate("a", "keyword", 1, 0.2)],
        ]
    )

    assert [item.chunk.chunk_id for item in fused] == ["b", "a"]
    assert fused[0].fused_score == pytest.approx(fused[1].fused_score)


def test_duplicate_in_one_list_keeps_the_better_rank_only() -> None:
    fused = reciprocal_rank_fusion(
        [
            [
                candidate("a", "vector", 1, 0.9),
                candidate("a", "vector", 2, 0.1),
                candidate("b", "vector", 3, 0.2),
            ]
        ]
    )

    assert [item.chunk.chunk_id for item in fused] == ["a", "b"]
    assert fused[0].contributions[0].rank == 1
    assert fused[0].fused_score == pytest.approx(1 / 61)
    assert fused[1].contributions[0].rank == 3


def test_empty_lists_produce_no_results() -> None:
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_one_empty_list_preserves_the_other() -> None:
    fused = reciprocal_rank_fusion([[], [candidate("a", "keyword", 1, 4.0)]])
    assert [item.chunk.chunk_id for item in fused] == ["a"]
    assert fused[0].contributions[0].retriever == "keyword"


def test_invalid_rrf_constant_is_rejected() -> None:
    with pytest.raises(RetrievalError, match="rrf_k") as caught:
        reciprocal_rank_fusion([[candidate("a", "vector", 1, 0.5)]], rrf_k=0)
    assert caught.value.code == "invalid_configuration"
