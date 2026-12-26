import json
import logging
import logging.config
from datetime import datetime, timezone
from typing import Any


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in (
            "request_id",
            "integration",
            "operation",
            "status_code",
            "node",
            "stage",
            "exception_type",
            "exception_message",
            "exception_traceback",
            "deployment",
            "error_type",
            "error_code",
            "retryable",
            "provider_status_code",
            "model.deployment",
            "query_index",
            "duration_ms",
            "result_count",
            "timeout_seconds",
            "response_sections_shape",
            "section_count",
            "response_characters",
            "expected_section_count",
            "returned_section_count",
            "unique_returned_section_count",
            "evidence_count",
            "unknown_evidence_count",
            "expected_slide_count",
            "returned_slide_count",
            "returned_slide_numbers",
            "slide_number",
            "slide_count",
            "response_field",
            "response_shape",
        ):
            value = getattr(record, key, None)
            if value is not None:
                event[key] = value
        if record.exc_info:
            event["exception"] = self.formatException(record.exc_info)
        return json.dumps(event, ensure_ascii=True)


def configure_structured_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
