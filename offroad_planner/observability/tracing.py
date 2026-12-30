"""OpenTelemetry distributed tracing setup with Cloud Trace & OTLP exporter support.

Links spans end-to-end across user request -> coordinator -> multi-agent pipeline ->
LLM model invocation -> tool execution -> async background memory consolidation.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, Status, StatusCode, Tracer

from offroad_planner.config.settings import Settings, get_settings

_TRACING_CONFIGURED = False


def _build_exporter(settings: Settings) -> SpanExporter | None:
    mode = settings.otel_exporter_mode
    if mode == "none":
        return None
    if mode == "console":
        return ConsoleSpanExporter()
    if mode == "otlp":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        return OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
    if mode == "gcp_trace":
        try:
            from opentelemetry.exporter.cloud_trace import (  # type: ignore[import-untyped]
                CloudTraceSpanExporter,
            )

            return cast(
                SpanExporter,
                CloudTraceSpanExporter(project_id=settings.gcp_project_id),
            )
        except ImportError:
            return ConsoleSpanExporter()
    return None


def configure_tracing(
    settings: Settings | None = None,
    *,
    extra_span_processor: SpanProcessor | None = None,
    force: bool = False,
) -> TracerProvider:
    """Initialize OpenTelemetry ``TracerProvider`` and hook into Google ADK telemetry.

    Args:
        settings: Optional application settings.
        extra_span_processor: Optional span processor (e.g., ``SimpleSpanProcessor``
            with ``InMemorySpanExporter`` for deterministic tests).
        force: Re-initialize tracer provider even if already configured.

    Returns:
        Configured OpenTelemetry ``TracerProvider``.
    """
    global _TRACING_CONFIGURED
    cfg = settings or get_settings()

    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        if extra_span_processor is not None:
            current.add_span_processor(extra_span_processor)
        _TRACING_CONFIGURED = True
        return current

    if _TRACING_CONFIGURED and not force:
        return cast(TracerProvider, current)

    resource = Resource.create(
        {
            "service.name": cfg.otel_service_name,
            "service.version": "1.0.0",
            "deployment.environment": cfg.offroad_env,
        }
    )
    provider = TracerProvider(resource=resource)

    exporter = _build_exporter(cfg)
    if exporter is not None:
        processor: SpanProcessor = (
            SimpleSpanProcessor(exporter)
            if cfg.otel_exporter_mode == "console"
            else BatchSpanProcessor(exporter)
        )
        provider.add_span_processor(processor)

    if extra_span_processor is not None:
        provider.add_span_processor(extra_span_processor)

    trace.set_tracer_provider(provider)
    _TRACING_CONFIGURED = True

    # Integrate with Google ADK's built-in OTel wiring if configured for OTLP
    if cfg.otel_exporter_mode == "otlp":
        os.environ.setdefault("OTEL_SERVICE_NAME", cfg.otel_service_name)
        os.environ.setdefault(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", cfg.otel_exporter_otlp_endpoint
        )
        try:
            from google.adk.telemetry.setup import maybe_set_otel_providers

            maybe_set_otel_providers()
        except Exception:  # noqa: BLE001
            pass

    return provider


def get_tracer(name: str = "offroad_planner") -> Tracer:
    """Return an OpenTelemetry ``Tracer`` bound to the active provider."""
    return trace.get_tracer(name)


def get_current_trace_context() -> dict[str, str]:
    """Extract active W3C ``trace_id`` and ``span_id`` hex strings for log correlation."""
    span = trace.get_current_span()
    span_ctx = span.get_span_context() if span is not None else None
    if span_ctx is None or not span_ctx.is_valid:
        return {}
    return {
        "trace_id": f"{span_ctx.trace_id:032x}",
        "span_id": f"{span_ctx.span_id:016x}",
    }


@contextmanager
def traced_span(
    name: str,
    *,
    attributes: dict[str, Any] | None = None,
    tracer_name: str = "offroad_planner",
) -> Iterator[Span]:
    """Context manager creating a linked OpenTelemetry child span with error recording."""
    tracer = get_tracer(tracer_name)
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, val in attributes.items():
                if val is not None:
                    span.set_attribute(key, str(val) if not isinstance(val, (bool, int, float, str)) else val)
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise
