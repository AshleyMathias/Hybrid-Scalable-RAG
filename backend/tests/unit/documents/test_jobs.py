import pytest

from app.modules.documents.errors import DocumentError
from app.modules.documents.lifecycle import DocumentState, DocumentStatus
from app.modules.ingestion.status import validate_job_for_document


def test_job_matches_the_active_stage_and_attempt() -> None:
    state = DocumentState(status=DocumentStatus.CHUNKING, attempt_count=2)
    validate_job_for_document(state, stage=DocumentStatus.CHUNKING, attempt=2)


def test_failed_job_matches_the_recorded_stage() -> None:
    state = DocumentState(
        status=DocumentStatus.FAILED,
        error_stage=DocumentStatus.EMBEDDING,
        error_message="encoder down",
        attempt_count=1,
    )
    validate_job_for_document(state, stage=DocumentStatus.EMBEDDING, attempt=1)
    with pytest.raises(DocumentError, match="stage") as caught:
        validate_job_for_document(state, stage=DocumentStatus.CHUNKING, attempt=1)
    assert caught.value.code == "invalid_job"


def test_job_rejects_a_different_attempt_or_an_unstarted_document() -> None:
    chunking = DocumentState(status=DocumentStatus.CHUNKING, attempt_count=1)
    with pytest.raises(DocumentError, match="attempt"):
        validate_job_for_document(chunking, stage=DocumentStatus.CHUNKING, attempt=2)
    pending = DocumentState(status=DocumentStatus.PENDING_UPLOAD, attempt_count=0)
    with pytest.raises(DocumentError, match="attempt"):
        validate_job_for_document(pending, stage=DocumentStatus.PENDING_UPLOAD, attempt=1)
