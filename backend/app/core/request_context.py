"""Request-scoped values that logs may include. Tenant ids are not read from clients."""

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
