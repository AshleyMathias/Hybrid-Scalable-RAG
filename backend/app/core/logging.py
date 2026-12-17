"""JSON logs for the API and worker processes.

Document and chunk text must not be written at info level. Stack traces stay
in the logs with database URL userinfo redacted. Clients never receive them.
"""

import json
import logging
import re
import sys
import traceback
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings
from app.core.request_context import request_id_var

_USERINFO = re.compile(r"://[^/\s:]+:[^/\s@]+@")

_CONTEXT_FIELDS = (
    "request_id",
    "organization_id",
    "knowledge_base_id",
    "user_id",
    "stage",
    "duration_ms",
    "error_type",
)


class RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "request_id", None) is None:
            record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
        }
        for field in _CONTEXT_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        exc_info = record.exc_info
        if exc_info is True:
            exc_info = sys.exc_info()
        if isinstance(exc_info, tuple) and exc_info[0] is not None:
            payload["error_type"] = exc_info[0].__name__
            rendered = "".join(traceback.format_exception(*exc_info))
            payload["stack"] = _USERINFO.sub("://***:***@", rendered)
        return json.dumps(payload, default=str)


def configure_logging(settings: Settings) -> None:
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RequestContextFilter())
    root.addHandler(handler)
    root.setLevel(settings.log_level)
    for logger_name in ("uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        logger.propagate = True
