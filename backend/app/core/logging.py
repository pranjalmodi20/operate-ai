import json
import logging
from datetime import UTC, datetime

logger = logging.getLogger("operate_ai")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for field in (
            "request_id",
            "method",
            "route",
            "status",
            "duration_ms",
            "exception_type",
            "component",
            "task",
            "outcome",
            "provider",
            "model",
            "operation",
            "input_tokens",
            "output_tokens",
            "estimated_usd",
        ):
            if hasattr(record, field):
                event[field] = getattr(record, field)
        return json.dumps(event)


def configure_logging(level: str) -> None:
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
