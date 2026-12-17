import json
import logging
import sys

from app.core.logging import JsonFormatter, RequestContextFilter
from app.core.request_context import request_id_var


def test_json_log_includes_request_context_and_redacts_url_userinfo() -> None:
    token = request_id_var.set("req-12345678")
    try:
        try:
            raise RuntimeError("failed postgresql+asyncpg://rag:super-secret@db:5432/rag")
        except RuntimeError:
            record = logging.LogRecord(
                name="test",
                level=logging.ERROR,
                pathname=__file__,
                lineno=1,
                msg="database error",
                args=(),
                exc_info=sys.exc_info(),
            )
            RequestContextFilter().filter(record)
    finally:
        request_id_var.reset(token)

    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "database error"
    assert payload["request_id"] == "req-12345678"
    assert payload["error_type"] == "RuntimeError"
    assert "super-secret" not in payload["stack"]
    assert "://***:***@" in payload["stack"]
