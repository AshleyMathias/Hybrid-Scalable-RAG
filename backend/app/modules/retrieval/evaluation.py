"""Ranking metrics.

Ported from Hybrid-Retrieval-Reranking (MIT, Copyright (c) 2026 Ashley Mathias).
Recall treats a grade above 0 as relevant when the caller builds that id set.
nDCG uses graded labels. Grades outside 0..3 are rejected.

Duplicate ids follow the reference formulas:

- Recall counts a ranked id once. ``relevant_ids`` is a set, so a repeated
  relevant id is one document.
- Reciprocal rank uses the first relevant hit. A later copy of that id does
  not change the rank.
- nDCG adds gain at every ranked position. A relevance mapping has unique
  keys, so a repeated label keeps one grade. Repeating a ranked id can
  therefore score above 1. The reference loop does not deduplicate.

An empty ranking, an empty relevant set, an empty relevance mapping, and
all-zero grades all score 0. A ranking shorter than K is scored from the
ids that are present. Ideal nDCG still uses up to K grades from the mapping.
"""

import math
from collections.abc import Mapping, Sequence

from app.modules.retrieval.errors import RetrievalError


def recall_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int) -> float:
    """Fraction of known relevant ids present in the first k results."""

    _require_k(k)
    if not relevant_ids:
        return 0.0
    found = set(ranked_ids[:k]) & relevant_ids
    return len(found) / len(relevant_ids)


def reciprocal_rank(ranked_ids: Sequence[str], relevant_ids: set[str]) -> float:
    """Reciprocal rank of the first relevant result; zero if none is found."""

    for rank, document_id in enumerate(ranked_ids, start=1):
        if document_id in relevant_ids:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    ranked_ids: Sequence[str],
    relevance: Mapping[str, int],
    k: int,
) -> float:
    """Normalized discounted cumulative gain using graded relevance labels."""

    _require_k(k)
    _require_grades(relevance)

    def gain(score: int) -> float:
        return (2**score - 1) if score > 0 else 0.0

    dcg = sum(
        gain(relevance.get(document_id, 0)) / math.log2(rank + 1)
        for rank, document_id in enumerate(ranked_ids[:k], start=1)
    )
    ideal_scores = sorted(relevance.values(), reverse=True)[:k]
    ideal_dcg = sum(
        gain(score) / math.log2(rank + 1) for rank, score in enumerate(ideal_scores, start=1)
    )
    return dcg / ideal_dcg if ideal_dcg else 0.0


def _require_k(k: int) -> None:
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise RetrievalError("invalid_k", "k must be at least 1.")


def _require_grades(relevance: Mapping[str, int]) -> None:
    for grade in relevance.values():
        if isinstance(grade, bool) or not isinstance(grade, int) or not 0 <= grade <= 3:
            raise RetrievalError("invalid_grade", "relevance grades must be integers from 0 to 3.")
