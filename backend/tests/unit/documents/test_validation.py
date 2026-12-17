import pytest

from app.modules.documents.errors import DocumentError
from app.modules.documents.limits import CHUNK_TEXT_MAX_CHARS
from app.modules.documents.validation import (
    validate_byte_size,
    validate_checksum,
    validate_chunk_text,
    validate_filename,
)


def test_checksum_is_normalized() -> None:
    value = "A" * 64
    assert validate_checksum(value) == "a" * 64


@pytest.mark.parametrize("value", ["", "abc", "g" * 64, True])
def test_checksum_rejects_non_sha256(value: object) -> None:
    with pytest.raises(DocumentError) as caught:
        validate_checksum(value)  # type: ignore[arg-type]
    assert caught.value.code == "invalid_document"


@pytest.mark.parametrize("value", [-1, True, 2**63])
def test_byte_size_rejects_invalid_numbers(value: object) -> None:
    with pytest.raises(DocumentError) as caught:
        validate_byte_size(value)  # type: ignore[arg-type]
    assert caught.value.code == "invalid_document"


@pytest.mark.parametrize("filename", ["", "   ", "a/b.txt", "a\\b.txt", "x" * 1025])
def test_filename_rejects_paths_and_blank_values(filename: str) -> None:
    with pytest.raises(DocumentError):
        validate_filename(filename)


def test_chunk_text_rejects_empty_and_oversized_values() -> None:
    with pytest.raises(DocumentError) as caught:
        validate_chunk_text("   ")
    assert caught.value.code == "invalid_chunk"
    with pytest.raises(DocumentError):
        validate_chunk_text("a" * (CHUNK_TEXT_MAX_CHARS + 1))
    assert validate_chunk_text("a" * CHUNK_TEXT_MAX_CHARS) == "a" * CHUNK_TEXT_MAX_CHARS
