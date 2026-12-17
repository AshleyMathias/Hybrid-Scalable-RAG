"""Parity with Hybrid-Retrieval-Reranking tests.

The cases below are the reference assertions from ``test_fusion.py`` and
``test_evaluation.py``. Scores that the reference left unchecked are compared
with the published formula ``1 / (k + rank)``.
"""

import pytest

from app.modules.retrieval.evaluation import ndcg_at_k, recall_at_k, reciprocal_rank
from app.modules.retrieval.rrf import reciprocal_rank_fusion
from tests.unit.retrieval.helpers import candidate


def test_rrf_rewards_documents_present_in_multiple_lists() -> None:
    fused = reciprocal_rank_fusion(
        [
            [
                candidate("a", "vector", 1, 0.9, content="alpha"),
                candidate("b", "vector", 2, 0.8, content="beta"),
            ],
            [
                candidate("b", "keyword", 1, 10.0, content="beta"),
                candidate("c", "keyword", 2, 2.0, content="gamma"),
            ],
        ],
        rrf_k=60,
    )

    assert fused[0].chunk.chunk_id == "b"
    assert {item.chunk.chunk_id for item in fused} == {"a", "b", "c"}
    assert fused[0].fused_score == pytest.approx((1 / 62) + (1 / 61))


def test_recall_at_k() -> None:
    assert recall_at_k(["a", "b", "c"], {"b", "c", "d"}, 2) == 1 / 3


def test_reciprocal_rank() -> None:
    assert reciprocal_rank(["x", "b", "a"], {"a", "b"}) == 0.5


def test_ndcg_at_k_perfect_ordering() -> None:
    assert ndcg_at_k(["a", "b", "c"], {"a": 3, "b": 2, "c": 1}, 3) == 1.0
