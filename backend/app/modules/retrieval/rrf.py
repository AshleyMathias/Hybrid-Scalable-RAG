"""Reciprocal rank fusion.

Ported from Hybrid-Retrieval-Reranking (MIT, Copyright (c) 2026 Ashley Mathias).
The score of a chunk is the sum of ``1 / (rrf_k + rank)`` across lists.
Rank is 1-based. Cosine and BM25 scores are not added.
"""

from collections.abc import Sequence

from app.modules.retrieval.errors import RetrievalError
from app.modules.retrieval.models import RankContribution, RankedResult, RetrievalCandidate


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[RetrievalCandidate]],
    rrf_k: int = 60,
) -> list[RankedResult]:
    """Fuse ranked lists. List position is the rank; raw scores are ignored.

    A chunk that appears twice in one list keeps its first, better rank.
    Equal fused scores keep the order in which chunk ids were first seen,
    matching the reference project's stable sort.
    """

    if isinstance(rrf_k, bool) or not isinstance(rrf_k, int) or rrf_k < 1:
        raise RetrievalError("invalid_configuration", "rrf_k must be at least 1.")

    fused_scores: dict[str, float] = {}
    chunks: dict[str, RetrievalCandidate] = {}
    contributions: dict[str, list[RankContribution]] = {}
    first_seen: dict[str, int] = {}

    for ranked_list in ranked_lists:
        seen_in_list: set[str] = set()
        for rank, candidate in enumerate(ranked_list, start=1):
            chunk_id = candidate.chunk.chunk_id
            if chunk_id in seen_in_list:
                continue
            seen_in_list.add(chunk_id)
            if chunk_id not in chunks:
                chunks[chunk_id] = candidate
                contributions[chunk_id] = []
                first_seen[chunk_id] = len(first_seen)
            contributions[chunk_id].append(
                RankContribution(
                    retriever=candidate.retriever,
                    rank=rank,
                    score=float(candidate.score),
                )
            )
            fused_scores[chunk_id] = fused_scores.get(chunk_id, 0.0) + (1.0 / (rrf_k + rank))

    ordered_ids = sorted(
        fused_scores,
        key=lambda chunk_id: (-fused_scores[chunk_id], first_seen[chunk_id]),
    )
    return [
        RankedResult(
            chunk=chunks[chunk_id].chunk,
            contributions=tuple(contributions[chunk_id]),
            fused_score=fused_scores[chunk_id],
            final_rank=position,
        )
        for position, chunk_id in enumerate(ordered_ids, start=1)
    ]
