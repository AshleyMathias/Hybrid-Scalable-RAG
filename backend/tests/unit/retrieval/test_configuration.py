import pytest

from app.modules.retrieval.errors import RetrievalError
from app.modules.retrieval.models import RetrievalConfiguration, RetrievalQuery
from tests.unit.retrieval.helpers import candidate


def test_reference_defaults_are_accepted() -> None:
    configuration = RetrievalConfiguration()
    assert configuration.dense_top_n == 100
    assert configuration.bm25_top_n == 100
    assert configuration.final_top_k == 5
    assert configuration.rrf_k == 60
    assert configuration.embedding_model == "sentence-transformers/all-MiniLM-L6-v2"
    assert configuration.reranker_model == "cross-encoder/ms-marco-MiniLM-L-6-v2"


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("dense_top_n", 0),
        ("bm25_top_n", 0),
        ("final_top_k", 0),
        ("rrf_k", 0),
        ("dense_top_n", 251),
        ("bm25_top_n", 251),
        ("final_top_k", 21),
        ("max_rerank_candidates", 501),
    ],
)
def test_invalid_configuration_values_are_rejected(field_name: str, value: int) -> None:
    with pytest.raises(RetrievalError) as caught:
        RetrievalConfiguration(**{field_name: value})
    assert caught.value.code == "invalid_configuration"


def test_final_top_k_cannot_exceed_the_rerank_pool() -> None:
    with pytest.raises(RetrievalError, match="max_rerank_candidates"):
        RetrievalConfiguration(final_top_k=5, max_rerank_candidates=4)


@pytest.mark.parametrize("score", [float("nan"), float("inf"), float("-inf"), True, False])
def test_candidate_score_rejects_non_finite_and_boolean_values(score: float) -> None:
    with pytest.raises(RetrievalError, match="score") as caught:
        candidate("a", "vector", 1, score)
    assert caught.value.code == "invalid_configuration"


@pytest.mark.parametrize("score", [0, 1, -2, 0.5, 1.0, -0.25])
def test_candidate_score_accepts_finite_numbers(score: float) -> None:
    assert candidate("a", "vector", 1, score).score == score


def test_query_text_must_not_be_blank() -> None:
    with pytest.raises(RetrievalError, match="query"):
        RetrievalQuery(
            text="   ",
            organization_id="org-1",
            knowledge_base_id="kb-1",
            index_version=1,
        )
