from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

_tracer = trace.get_tracer("graduation-presentation-generator")


@contextmanager
def integration_span(
    name: str,
    integration: str,
    attributes: dict[str, Any] | None = None,
):
    with _tracer.start_as_current_span(name) as span:
        span.set_attribute("integration", integration)
        for key, value in (attributes or {}).items():
            if value is not None:
                span.set_attribute(key, value)
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


def current_span() -> Span:
    return trace.get_current_span()
