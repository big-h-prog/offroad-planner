"""Structured JSON logging compatible with Google Cloud Logging and OpenTelemetry.

All application logs flow through ``structlog`` with automatic:
- Cloud Logging ``severity``, ISO-8601 UTC ``timestamp``, and ``logging.googleapis.com/trace`` fields
- Active OpenTelemetry ``trace_id`` / ``span_id`` correlation
- Active PII & secret redaction via ``PIIRedactor`` before serialization
"""

from __future__ import annotations

import logging
import sys
from collections.abc import MutableMapping
from typing import Any, cast

import structlog

from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.observability.pii_redaction import get_pii_redactor
from offroad_planner.observability.tracing import get_current_trace_context

_LOGGING_CONFIGURED = False


def _inject_otel_and_gcp_fields(
    _: Any,
    method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Attach Cloud Logging severity and active OpenTelemetry trace/span identifiers."""
    event_dict["severity"] = method_name.upper()
    trace_ctx = get_current_trace_context()
    if trace_ctx:
        event_dict.setdefault("trace_id", trace_ctx["trace_id"])
        event_dict.setdefault("span_id", trace_ctx["span_id"])
        project_id = get_settings().gcp_project_id
        if project_id:
            event_dict["logging.googleapis.com/trace"] = (
                f"projects/{project_id}/traces/{trace_ctx['trace_id']}"
            )
            event_dict["logging.googleapis.com/spanId"] = trace_ctx["span_id"]
    return event_dict


def _redact_pii_processor(
    _: Any,
    __: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Scrub all PII and secrets from structured log fields prior to JSON rendering."""
    redactor = get_pii_redactor()
    return cast(MutableMapping[str, Any], redactor.redact_structure(dict(event_dict)))


def configure_logging(
    settings: Settings | None = None,
    *,
    force: bool = False,
) -> None:
    """Configure process-wide structured JSON logging."""
    global _LOGGING_CONFIGURED
    if _LOGGING_CONFIGURED and not force:
        return

    cfg = settings or get_settings()
    level = getattr(logging, cfg.log_level.upper(), logging.INFO)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
        force=True,
    )

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer(sort_keys=True)
        if cfg.log_format == "json"
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _inject_otel_and_gcp_fields,
            _redact_pii_processor,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
    _LOGGING_CONFIGURED = True


def get_logger(name: str = "offroad_planner") -> structlog.stdlib.BoundLogger:
    """Return a structured JSON logger bound to ``name``."""
    configure_logging()
    return structlog.stdlib.get_logger(name)
