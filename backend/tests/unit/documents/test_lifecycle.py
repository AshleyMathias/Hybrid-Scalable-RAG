from datetime import UTC, datetime

import pytest

from app.modules.documents.errors import DocumentError
from app.modules.documents.lifecycle import DocumentState, DocumentStatus, transition

_FORWARD = (
    (DocumentStatus.PENDING_UPLOAD, DocumentStatus.UPLOADED),
    (DocumentStatus.UPLOADED, DocumentStatus.PARSING),
    (DocumentStatus.PARSING, DocumentStatus.CHUNKING),
    (DocumentStatus.CHUNKING, DocumentStatus.EMBEDDING),
    (DocumentStatus.EMBEDDING, DocumentStatus.INDEXING),
    (DocumentStatus.INDEXING, DocumentStatus.READY),
)

_INVALID = (
    (DocumentStatus.PENDING_UPLOAD, DocumentStatus.READY),
    (DocumentStatus.PARSING, DocumentStatus.READY),
    (DocumentStatus.INDEXING, DocumentStatus.PARSING),
    (DocumentStatus.READY, DocumentStatus.PARSING),
    (DocumentStatus.READY, DocumentStatus.FAILED),
    (DocumentStatus.DELETING, DocumentStatus.READY),
    (DocumentStatus.DELETING, DocumentStatus.DELETING),
    (DocumentStatus.FAILED, DocumentStatus.READY),
)


@pytest.mark.parametrize(("source", "target"), _FORWARD)
def test_forward_transitions(source: DocumentStatus, target: DocumentStatus) -> None:
    ready_at = datetime(2026, 12, 17, tzinfo=UTC) if target is DocumentStatus.READY else None
    result = transition(DocumentState(status=source), target, ready_at=ready_at)
    assert result.status is target
    assert result.error_stage is None
    assert result.error_message is None


def test_first_parse_records_attempt_one() -> None:
    result = transition(DocumentState(status=DocumentStatus.UPLOADED), DocumentStatus.PARSING)
    assert result.attempt_count == 1


def test_later_parse_does_not_increment_again() -> None:
    state = DocumentState(status=DocumentStatus.UPLOADED, attempt_count=2)
    result = transition(state, DocumentStatus.PARSING)
    assert result.attempt_count == 2


@pytest.mark.parametrize(
    "source",
    [
        DocumentStatus.PENDING_UPLOAD,
        DocumentStatus.UPLOADED,
        DocumentStatus.PARSING,
        DocumentStatus.CHUNKING,
        DocumentStatus.EMBEDDING,
        DocumentStatus.INDEXING,
    ],
)
def test_processing_stages_can_fail_and_keep_the_stage(source: DocumentStatus) -> None:
    result = transition(
        DocumentState(status=source, attempt_count=1),
        DocumentStatus.FAILED,
        error_message="parser stopped",
    )
    assert result.status is DocumentStatus.FAILED
    assert result.error_stage is source
    assert result.error_message == "parser stopped"
    assert result.attempt_count == 1


def test_failed_document_retries_only_its_recorded_stage() -> None:
    failed = DocumentState(
        status=DocumentStatus.FAILED,
        error_stage=DocumentStatus.CHUNKING,
        error_message="window overflow",
        attempt_count=1,
    )
    retried = transition(failed, DocumentStatus.CHUNKING)
    assert retried.status is DocumentStatus.CHUNKING
    assert retried.error_stage is None
    assert retried.error_message is None
    assert retried.attempt_count == 2
    with pytest.raises(DocumentError, match="recorded stage") as caught:
        transition(failed, DocumentStatus.EMBEDDING)
    assert caught.value.code == "invalid_transition"


def test_failed_document_cannot_become_ready() -> None:
    failed = DocumentState(
        status=DocumentStatus.FAILED,
        error_stage=DocumentStatus.INDEXING,
        error_message="index down",
    )
    with pytest.raises(DocumentError) as caught:
        transition(failed, DocumentStatus.READY, ready_at=datetime(2026, 12, 17, tzinfo=UTC))
    assert caught.value.code == "invalid_transition"


@pytest.mark.parametrize(("source", "target"), _INVALID)
def test_invalid_transitions_are_rejected(source: DocumentStatus, target: DocumentStatus) -> None:
    state = DocumentState(status=source)
    if source is DocumentStatus.FAILED:
        state = DocumentState(
            status=source,
            error_stage=DocumentStatus.PARSING,
            error_message="broken",
        )
    with pytest.raises(DocumentError) as caught:
        transition(state, target, error_message="nope", ready_at=datetime(2026, 12, 17, tzinfo=UTC))
    assert caught.value.code == "invalid_transition"


def test_deleting_is_terminal_and_not_queryable() -> None:
    ready = DocumentState(
        status=DocumentStatus.READY,
        ready_at=datetime(2026, 12, 17, tzinfo=UTC),
    )
    deleting = transition(ready, DocumentStatus.DELETING)
    assert deleting.status is DocumentStatus.DELETING
    assert deleting.ready_at == ready.ready_at
    assert deleting.status is not DocumentStatus.READY
    with pytest.raises(DocumentError, match="cannot change status"):
        transition(deleting, DocumentStatus.READY, ready_at=ready.ready_at)


def test_ready_requires_a_timezone_aware_timestamp() -> None:
    indexing = DocumentState(status=DocumentStatus.INDEXING)
    with pytest.raises(DocumentError, match="ready_at"):
        transition(indexing, DocumentStatus.READY)
    with pytest.raises(DocumentError, match="ready_at"):
        transition(indexing, DocumentStatus.READY, ready_at=datetime(2026, 12, 17))


def test_failure_requires_a_message() -> None:
    with pytest.raises(DocumentError, match="error message"):
        transition(DocumentState(status=DocumentStatus.PARSING), DocumentStatus.FAILED)
