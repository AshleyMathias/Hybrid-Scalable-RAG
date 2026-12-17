"""Document persistence failures. These are not HTTP responses."""


class DocumentError(ValueError):
    """Invalid document input, transition, or database constraint."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)
