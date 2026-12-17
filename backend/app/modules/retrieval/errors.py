"""Retrieval failures that callers can handle without vendor-specific types."""


class RetrievalError(ValueError):
    """Invalid retrieval input or a contract violation.

    Subclasses ``ValueError`` so the same checks the reference project raised
    still match ``pytest.raises(ValueError)``.
    """

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)
