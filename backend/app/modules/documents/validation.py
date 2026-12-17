"""Input checks that run before a database write."""

import re
from uuid import UUID

from app.modules.documents.errors import DocumentError
from app.modules.documents.limits import (
    CHUNK_TEXT_MAX_CHARS,
    CONTENT_TYPE_MAX_CHARS,
    FILENAME_MAX_CHARS,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def object_key_for(organization_id: UUID, knowledge_base_id: UUID, document_id: UUID) -> str:
    """Canonical private object path. The organization id comes from the server."""

    return f"org/{organization_id}/kb/{knowledge_base_id}/doc/{document_id}/original"


def validate_filename(filename: str) -> str:
    if not isinstance(filename, str):
        raise DocumentError("invalid_document", "filename must be text.")
    cleaned = filename.strip()
    if not cleaned or len(cleaned) > FILENAME_MAX_CHARS or "/" in cleaned or "\\" in cleaned:
        raise DocumentError("invalid_document", "filename is empty, too long, or a path.")
    return cleaned


def validate_content_type(content_type: str) -> str:
    if not isinstance(content_type, str):
        raise DocumentError("invalid_document", "content_type must be text.")
    cleaned = content_type.strip().lower()
    if not cleaned or len(cleaned) > CONTENT_TYPE_MAX_CHARS:
        raise DocumentError("invalid_document", "content_type is empty or too long.")
    return cleaned


def validate_checksum(checksum_sha256: str) -> str:
    if not isinstance(checksum_sha256, str):
        raise DocumentError("invalid_document", "checksum_sha256 must be text.")
    cleaned = checksum_sha256.strip().lower()
    if _SHA256.fullmatch(cleaned) is None:
        raise DocumentError("invalid_document", "checksum_sha256 must be 64 hex characters.")
    return cleaned


def validate_byte_size(byte_size: int) -> int:
    if isinstance(byte_size, bool) or not isinstance(byte_size, int) or byte_size < 0:
        raise DocumentError("invalid_document", "byte_size must be at least 0.")
    if byte_size > 2**63 - 1:
        raise DocumentError("invalid_document", "byte_size exceeds bigint.")
    return byte_size


def validate_chunk_text(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise DocumentError("invalid_chunk", "chunk text must not be empty.")
    if len(text) > CHUNK_TEXT_MAX_CHARS:
        raise DocumentError("invalid_chunk", "chunk text exceeds the defensive size limit.")
    return text


def validate_non_negative(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise DocumentError("invalid_chunk", f"{field_name} must be at least 0.")
    return value


def validate_optional_range(
    start: int | None,
    end: int | None,
    *,
    field_name: str,
    minimum: int,
) -> None:
    for value in (start, end):
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise DocumentError("invalid_chunk", f"{field_name} is below {minimum}.")
    if start is not None and end is not None and end < start:
        raise DocumentError("invalid_chunk", f"{field_name} end is before start.")
