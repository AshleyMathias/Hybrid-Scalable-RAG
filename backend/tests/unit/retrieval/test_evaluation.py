import math

import pytest

from app.modules.retrieval.errors import RetrievalError
from app.modules.retrieval.evaluation import ndcg_at_k, recall_at_k, reciprocal_rank


def test_recall_counts_relevant_ids_missing_from_the_ranking() -> None:
    assert recall_at_k(["a", "b", "c"], {"b", "c", "d"}, 2) == 1 / 3


def test_recall_of_an_empty_ranking_is_zero_when_relevant_ids_exist() -> None:
    assert recall_at_k([], {"a"}, 5) == 0.0


def test_recall_without_relevant_ids_is_zero() -> None:
    assert recall_at_k(["a"], set(), 1) == 0.0


def test_reciprocal_rank_of_the_first_relevant_hit() -> None:
    assert reciprocal_rank(["x", "b", "a"], {"a", "b"}) == 0.5


def test_reciprocal_rank_is_zero_when_nothing_matches() -> None:
    assert reciprocal_rank(["x"], {"a"}) == 0.0
    assert reciprocal_rank([], {"a"}) == 0.0


def test_ndcg_perfect_order_is_one() -> None:
    assert ndcg_at_k(["a", "b", "c"], {"a": 3, "b": 2, "c": 1}, 3) == 1.0


def test_ndcg_penalizes_a_missing_relevant_document() -> None:
    perfect = ndcg_at_k(["a", "b"], {"a": 3, "b": 1}, 2)
    missed = ndcg_at_k(["b"], {"a": 3, "b": 1}, 2)
    assert perfect == 1.0
    assert missed < 1.0
    expected = (2**1 - 1) / math.log2(2)
    ideal = (2**3 - 1) / math.log2(2) + (2**1 - 1) / math.log2(3)
    assert missed == pytest.approx(expected / ideal)


def test_ndcg_empty_ranking_is_zero_when_labels_exist() -> None:
    assert ndcg_at_k([], {"a": 3}, 3) == 0.0


def test_ndcg_with_only_zero_grades_is_zero() -> None:
    assert ndcg_at_k(["a"], {"a": 0}, 1) == 0.0


def test_k_must_be_at_least_one() -> None:
    with pytest.raises(RetrievalError, match="k must be at least 1"):
        recall_at_k(["a"], {"a"}, 0)
    with pytest.raises(RetrievalError, match="k must be at least 1"):
        ndcg_at_k(["a"], {"a": 1}, 0)


def test_duplicate_ranked_ids_count_once_for_recall_and_first_for_mrr() -> None:
    assert recall_at_k(["a", "a"], {"a", "b"}, 2) == 0.5
    assert reciprocal_rank(["x", "a", "a"], {"a"}) == 0.5


def test_duplicate_relevant_ids_collapse_before_scoring() -> None:
    repeated_relevant = set(["a", "a"])
    repeated_miss = set(["b", "b"])
    grades = {"a": 3}
    grades["a"] = 1

    assert repeated_relevant == {"a"}
    assert recall_at_k(["a"], repeated_relevant, 1) == 1.0
    assert reciprocal_rank(["a"], repeated_miss) == 0.0
    assert ndcg_at_k(["a"], grades, 1) == 1.0


def test_ndcg_adds_gain_for_every_ranked_occurrence() -> None:
    score = ndcg_at_k(["a", "a"], {"a": 1}, 2)
    expected = (1 / math.log2(2)) + (1 / math.log2(3))
    assert score == pytest.approx(expected)
    assert score > 1.0


def test_empty_relevance_mapping_scores_zero() -> None:
    assert ndcg_at_k(["a", "b"], {}, 2) == 0.0
    assert ndcg_at_k([], {}, 2) == 0.0


def test_ranking_shorter_than_k_uses_only_the_available_ids() -> None:
    assert recall_at_k(["a"], {"a", "b", "c"}, 5) == 1 / 3
    short = ndcg_at_k(["b"], {"a": 3, "b": 1}, 5)
    expected = (2**1 - 1) / math.log2(2)
    ideal = (2**3 - 1) / math.log2(2) + (2**1 - 1) / math.log2(3)
    assert short == pytest.approx(expected / ideal)


def test_grades_outside_zero_to_three_are_rejected() -> None:
    with pytest.raises(RetrievalError, match="grades") as caught:
        ndcg_at_k(["a"], {"a": 4}, 1)
    assert caught.value.code == "invalid_grade"
