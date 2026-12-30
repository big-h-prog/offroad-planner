"""Structured JSON logging, OpenTelemetry distributed tracing, and PII redaction."""

from offroad_planner.observability.logging import configure_logging, get_logger
from offroad_planner.observability.pii_redaction import PIIRedactor, get_pii_redactor
from offroad_planner.observability.tracing import (
    configure_tracing,
    get_current_trace_context,
    get_tracer,
    traced_span,
)

__all__ = [
    "PIIRedactor",
    "configure_logging",
    "configure_tracing",
    "get_current_trace_context",
    "get_logger",
    "get_pii_redactor",
    "get_tracer",
    "traced_span",
]
