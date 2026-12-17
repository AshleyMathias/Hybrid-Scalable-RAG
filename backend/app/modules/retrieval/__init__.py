"""Hybrid retrieval core.

The stage order matches the reference project: embed once, retrieve candidates,
fuse ranks, then rerank that pool. Indexes and model weights are not here.
"""

from app.modules.retrieval.evaluation import ndcg_at_k, recall_at_k, reciprocal_rank
from app.modules.retrieval.models import (
    RankContribution,
    RankedResult,
    RetrievalCandidate,
    RetrievalConfiguration,
    RetrievalQuery,
    RetrievalResult,
    RetrievedChunk,
    SourceLocation,
)
from app.modules.retrieval.orchestrator import RetrievalOrchestrator
from app.modules.retrieval.rrf import reciprocal_rank_fusion

__all__ = [
    "RankContribution",
    "RankedResult",
    "RetrievalCandidate",
    "RetrievalConfiguration",
    "RetrievalOrchestrator",
    "RetrievalQuery",
    "RetrievalResult",
    "RetrievedChunk",
    "SourceLocation",
    "ndcg_at_k",
    "recall_at_k",
    "reciprocal_rank",
    "reciprocal_rank_fusion",
]
