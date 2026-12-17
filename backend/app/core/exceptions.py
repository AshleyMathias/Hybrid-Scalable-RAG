"""Application errors. Handlers decide the client payload; routes do not leak internals."""


class AppError(Exception):
    """Safe, intentional failure with a stable client-facing code."""

    status_code = 500
    code = "internal_error"
    message = "The request could not be completed."

    def __init__(
        self, message: str | None = None, details: list[dict[str, object]] | None = None
    ) -> None:
        self.public_message = message or self.message
        self.details = details or []
        super().__init__(self.public_message)
