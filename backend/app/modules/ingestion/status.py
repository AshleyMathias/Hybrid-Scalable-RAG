"""Operator-facing job history. These values do not execute work."""

from enum import StrEnum

from app.modules.documents.errors import DocumentError
from app.modules.documents.lifecycle import RETRYABLE_STATUSES, DocumentState, DocumentStatus
from app.modules.documents.limits import ERROR_MESSAGE_MAX_CHARS


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


JOB_STAGES = RETRYABLE_STATUSES | {DocumentStatus.DELETING}


def validate_job(
    *,
    stage: DocumentStatus,
    status: JobStatus,
    attempt: int,
    error_message: str | None,
) -> str | None:
    """Reject a job row the database checks would also reject."""

    if stage not in JOB_STAGES:
        raise DocumentError("invalid_job", "Job stage is not a processing stage.")
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        raise DocumentError("invalid_job", "Job attempt must be at least 1.")
    if status is JobStatus.FAILED:
        if not isinstance(error_message, str) or not error_message.strip():
            raise DocumentError("invalid_job", "A failed job requires an error message.")
        if len(error_message.strip()) > ERROR_MESSAGE_MAX_CHARS:
            raise DocumentError("invalid_job", "Job error message exceeds the size limit.")
        return error_message.strip()
    if error_message is not None:
        raise DocumentError("invalid_job", "Only a failed job records an error message.")
    return None


def validate_job_for_document(
    state: DocumentState,
    *,
    stage: DocumentStatus,
    attempt: int,
) -> None:
    """A job records the document's active stage and the same attempt number.

    While the document is failed, the active stage is the recorded error stage.
    Attempt 0 means processing has not started, so no job row is valid yet.
    """

    expected = state.error_stage if state.status is DocumentStatus.FAILED else state.status
    if stage is not expected:
        raise DocumentError("invalid_job", "Job stage does not match the document stage.")
    if state.attempt_count < 1 or attempt != state.attempt_count:
        raise DocumentError("invalid_job", "Job attempt does not match the document attempt.")
