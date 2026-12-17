"""Document status rules.

Ready is reachable only from indexing. Failed documents retry the recorded
stage and no other stage. Deleting has no outbound transition, so a document
in that state cannot become queryable again.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from app.modules.documents.errors import DocumentError
from app.modules.documents.limits import ERROR_MESSAGE_MAX_CHARS


class DocumentStatus(StrEnum):
    PENDING_UPLOAD = "pending_upload"
    UPLOADED = "uploaded"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    READY = "ready"
    FAILED = "failed"
    DELETING = "deleting"


# Stages a worker can resume. pending_upload is an upload problem, not a retry.
RETRYABLE_STATUSES = frozenset(
    {
        DocumentStatus.UPLOADED,
        DocumentStatus.PARSING,
        DocumentStatus.CHUNKING,
        DocumentStatus.EMBEDDING,
        DocumentStatus.INDEXING,
    }
)

_FAILURE_SOURCES = RETRYABLE_STATUSES | {DocumentStatus.PENDING_UPLOAD}

_FORWARD = {
    DocumentStatus.PENDING_UPLOAD: DocumentStatus.UPLOADED,
    DocumentStatus.UPLOADED: DocumentStatus.PARSING,
    DocumentStatus.PARSING: DocumentStatus.CHUNKING,
    DocumentStatus.CHUNKING: DocumentStatus.EMBEDDING,
    DocumentStatus.EMBEDDING: DocumentStatus.INDEXING,
    DocumentStatus.INDEXING: DocumentStatus.READY,
}


@dataclass(frozen=True, slots=True)
class DocumentState:
    """The status fields the transition function is allowed to change."""

    status: DocumentStatus
    error_stage: DocumentStatus | None = None
    error_message: str | None = None
    attempt_count: int = 0
    ready_at: datetime | None = None


def transition(
    state: DocumentState,
    target: DocumentStatus,
    *,
    error_message: str | None = None,
    ready_at: datetime | None = None,
) -> DocumentState:
    """Return the next state, or reject the edge.

    The first move from uploaded to parsing records attempt 1. A retry from
    failed increments the attempt and clears the failure. Other edges keep
    the current attempt. Failure records the current status as error_stage.
    """

    _require_attempt(state.attempt_count)
    if state.status is DocumentStatus.DELETING:
        raise DocumentError(
            "invalid_transition",
            "A deleting document cannot change status.",
        )
    if target is DocumentStatus.DELETING:
        return replace(state, status=DocumentStatus.DELETING)
    if target is DocumentStatus.FAILED:
        return _fail(state, error_message)
    if state.status is DocumentStatus.FAILED:
        return _retry(state, target)
    expected = _FORWARD.get(state.status)
    if expected is None or target is not expected:
        raise DocumentError(
            "invalid_transition",
            f"Cannot move from {state.status.value} to {target.value}.",
        )
    if target is DocumentStatus.READY:
        return _ready(state, ready_at)
    attempt_count = state.attempt_count
    if state.status is DocumentStatus.UPLOADED and attempt_count == 0:
        attempt_count = 1
    return replace(
        state,
        status=target,
        error_stage=None,
        error_message=None,
        attempt_count=attempt_count,
    )


def _fail(state: DocumentState, error_message: str | None) -> DocumentState:
    if state.status not in _FAILURE_SOURCES:
        raise DocumentError(
            "invalid_transition",
            "This document cannot move to failed.",
        )
    message = _clean_error(error_message)
    return replace(
        state,
        status=DocumentStatus.FAILED,
        error_stage=state.status,
        error_message=message,
    )


def _retry(state: DocumentState, target: DocumentStatus) -> DocumentState:
    if state.error_stage not in RETRYABLE_STATUSES or target is not state.error_stage:
        raise DocumentError(
            "invalid_transition",
            "A failed document can only retry its recorded stage.",
        )
    return replace(
        state,
        status=target,
        error_stage=None,
        error_message=None,
        attempt_count=state.attempt_count + 1,
    )


def _ready(state: DocumentState, ready_at: datetime | None) -> DocumentState:
    if ready_at is None or ready_at.tzinfo is None:
        raise DocumentError(
            "invalid_transition",
            "A ready document requires a timezone-aware ready_at.",
        )
    return replace(
        state,
        status=DocumentStatus.READY,
        error_stage=None,
        error_message=None,
        ready_at=ready_at,
    )


def _require_attempt(attempt_count: int) -> None:
    if isinstance(attempt_count, bool) or not isinstance(attempt_count, int) or attempt_count < 0:
        raise DocumentError("invalid_document", "attempt_count must be at least 0.")


def _clean_error(error_message: str | None) -> str:
    if not isinstance(error_message, str):
        raise DocumentError("invalid_document", "A failed document requires an error message.")
    cleaned = error_message.strip()
    if not cleaned or len(cleaned) > ERROR_MESSAGE_MAX_CHARS:
        raise DocumentError(
            "invalid_document",
            "A failed document requires an error message within the size limit.",
        )
    return cleaned
