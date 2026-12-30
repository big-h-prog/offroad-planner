"""ADK ``BasePlugin`` for structured intent-vs-outcome logging and OpenTelemetry spans.

Explicitly captures:
1. **Intent (pre-execution)**: What tool or LLM model the agent *intends* to invoke,
   with scrubbed arguments, routing tier, and a unique correlation ``call_id``.
2. **Outcome (post-execution)**: The actual status (``ok``, ``error``,
   ``awaiting_human_confirmation``, ``exception``), latency, token counts, and
   whether the outcome fulfilled the recorded intent — linked by ``call_id`` and
   OpenTelemetry ``trace_id`` / ``span_id``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from opentelemetry.trace import Span, Status, StatusCode

from offroad_planner.observability.logging import get_logger
from offroad_planner.observability.pii_redaction import PIIRedactor, get_pii_redactor
from offroad_planner.observability.tracing import get_tracer

try:
    from google.adk.plugins.base_plugin import BasePlugin
except ImportError:  # pragma: no cover

    class BasePlugin:  # type: ignore[no-redef]
        """Fallback base class when running lightweight unit tests without google-adk."""

        def __init__(self, name: str) -> None:
            self.name = name


@dataclass
class _PendingExecution:
    call_id: str
    target_name: str
    started_at: float
    span: Span | None
    intended_summary: dict[str, Any]


class AgentOpsObservabilityPlugin(BasePlugin):
    """Global ADK plugin recording intent-vs-outcome logs and linked OpenTelemetry spans."""

    def __init__(
        self,
        *,
        name: str = "agentops_observability_plugin",
        redactor: PIIRedactor | None = None,
    ) -> None:
        super().__init__(name=name)
        self._logger = get_logger("offroad_planner.observability")
        self._tracer = get_tracer("offroad_planner.adk")
        self._redactor = redactor or get_pii_redactor()
        self._pending_tools: dict[str, _PendingExecution] = {}
        self._pending_models: dict[str, _PendingExecution] = {}
        self._pending_agents: dict[str, _PendingExecution] = {}

    @staticmethod
    def _context_key(ctx: Any, suffix: str) -> str:
        inv_id = getattr(ctx, "invocation_id", None) or "unknown_invocation"
        agent_name = getattr(ctx, "agent_name", None) or "unknown_agent"
        return f"{inv_id}:{agent_name}:{suffix}"

    async def before_agent_callback(
        self,
        *,
        agent: Any,
        callback_context: Any,
    ) -> Any:
        """Start an OpenTelemetry span and log agent delegation intent."""
        agent_name = getattr(agent, "name", "unknown_agent")
        call_id = uuid.uuid4().hex[:12]
        key = self._context_key(callback_context, f"agent:{agent_name}")

        span = self._tracer.start_span(
            f"agent.{agent_name}",
            attributes={
                "agent.name": agent_name,
                "agent.call_id": call_id,
                "invocation.id": str(getattr(callback_context, "invocation_id", "")),
            },
        )
        self._pending_agents[key] = _PendingExecution(
            call_id=call_id,
            target_name=agent_name,
            started_at=time.perf_counter(),
            span=span,
            intended_summary={"agent_name": agent_name},
        )
        self._logger.info(
            "agent.execution.intent",
            intent_phase="pre_execution",
            call_id=call_id,
            agent_name=agent_name,
            invocation_id=str(getattr(callback_context, "invocation_id", "")),
        )
        return None

    async def after_agent_callback(
        self,
        *,
        agent: Any,
        callback_context: Any,
    ) -> Any:
        """Finish the agent span and record execution outcome."""
        agent_name = getattr(agent, "name", "unknown_agent")
        key = self._context_key(callback_context, f"agent:{agent_name}")
        pending = self._pending_agents.pop(key, None)
        latency_ms = round((time.perf_counter() - pending.started_at) * 1000, 2) if pending else 0.0
        call_id = pending.call_id if pending else "uncorrelated"

        if pending and pending.span is not None:
            pending.span.set_attribute("agent.latency_ms", latency_ms)
            pending.span.end()

        self._logger.info(
            "agent.execution.outcome",
            outcome_phase="post_execution",
            call_id=call_id,
            agent_name=agent_name,
            outcome_status="completed",
            intent_fulfilled=True,
            latency_ms=latency_ms,
        )
        return None

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: Any,
    ) -> Any:
        """Log LLM generation intent (selected model, prompt turn count) before invocation."""
        agent_name = getattr(callback_context, "agent_name", "unknown_agent")
        model_name = str(getattr(llm_request, "model", "default"))
        contents = getattr(llm_request, "contents", None) or []
        call_id = uuid.uuid4().hex[:12]
        key = self._context_key(callback_context, "model")

        span = self._tracer.start_span(
            f"llm.generate.{model_name}",
            attributes={
                "llm.model": model_name,
                "agent.name": agent_name,
                "llm.message_count": len(contents),
                "llm.call_id": call_id,
            },
        )
        self._pending_models[key] = _PendingExecution(
            call_id=call_id,
            target_name=model_name,
            started_at=time.perf_counter(),
            span=span,
            intended_summary={"model": model_name, "message_count": len(contents)},
        )
        self._logger.info(
            "agent.model.intent",
            intent_phase="pre_execution",
            call_id=call_id,
            agent_name=agent_name,
            intended_model=model_name,
            message_count=len(contents),
        )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: Any,
        llm_response: Any,
    ) -> Any:
        """Log actual LLM outcome (tokens, error code, latency) correlated to prior intent."""
        agent_name = getattr(callback_context, "agent_name", "unknown_agent")
        key = self._context_key(callback_context, "model")
        pending = self._pending_models.pop(key, None)
        latency_ms = round((time.perf_counter() - pending.started_at) * 1000, 2) if pending else 0.0
        call_id = pending.call_id if pending else "uncorrelated"

        usage = getattr(llm_response, "usage_metadata", None)
        prompt_tokens = getattr(usage, "prompt_token_count", None) if usage else None
        output_tokens = getattr(usage, "candidates_token_count", None) if usage else None
        error_code = getattr(llm_response, "error_code", None)
        outcome_status = "error" if error_code else "ok"

        if pending and pending.span is not None:
            pending.span.set_attribute("llm.latency_ms", latency_ms)
            if prompt_tokens is not None:
                pending.span.set_attribute("llm.prompt_tokens", int(prompt_tokens))
            if output_tokens is not None:
                pending.span.set_attribute("llm.output_tokens", int(output_tokens))
            if error_code:
                pending.span.set_status(Status(StatusCode.ERROR, str(error_code)))
            pending.span.end()

        self._logger.info(
            "agent.model.outcome",
            outcome_phase="post_execution",
            call_id=call_id,
            agent_name=agent_name,
            intended_model=pending.target_name if pending else "unknown",
            outcome_status=outcome_status,
            intent_fulfilled=outcome_status == "ok",
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
        )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
    ) -> Any:
        """Record the agent's INTENDED tool invocation and scrubbed parameters pre-execution."""
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown_agent")
        call_id = uuid.uuid4().hex[:12]
        key = self._context_key(tool_context, f"tool:{tool_name}")
        scrubbed_args = self._redactor.redact_structure(tool_args)

        span = self._tracer.start_span(
            f"tool.{tool_name}",
            attributes={
                "tool.name": tool_name,
                "tool.call_id": call_id,
                "agent.name": agent_name,
            },
        )
        self._pending_tools[key] = _PendingExecution(
            call_id=call_id,
            target_name=tool_name,
            started_at=time.perf_counter(),
            span=span,
            intended_summary=scrubbed_args,
        )
        self._logger.info(
            "agent.tool.intent",
            intent_phase="pre_execution",
            call_id=call_id,
            agent_name=agent_name,
            intended_tool=tool_name,
            intended_args=scrubbed_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        result: Any,
    ) -> Any:
        """Record the ACTUAL tool outcome correlated against the pre-execution intent."""
        _ = tool_args
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown_agent")
        key = self._context_key(tool_context, f"tool:{tool_name}")
        pending = self._pending_tools.pop(key, None)
        latency_ms = round((time.perf_counter() - pending.started_at) * 1000, 2) if pending else 0.0
        call_id = pending.call_id if pending else "uncorrelated"

        outcome_status = "ok"
        error_code = None
        if isinstance(result, dict):
            if result.get("status") == "error":
                outcome_status = "guided_error"
                error_code = result.get("error_code")
            elif (
                result.get("permit_status") == "awaiting_human_confirmation"
                or result.get("dispatch_status") == "awaiting_human_confirmation"
            ):
                outcome_status = "awaiting_human_confirmation"

        intent_fulfilled = outcome_status == "ok"
        scrubbed_result = self._redactor.redact_structure(result)

        if pending and pending.span is not None:
            pending.span.set_attribute("tool.outcome_status", outcome_status)
            pending.span.set_attribute("tool.intent_fulfilled", intent_fulfilled)
            pending.span.set_attribute("tool.latency_ms", latency_ms)
            if error_code:
                pending.span.set_attribute("tool.error_code", str(error_code))
            pending.span.end()

        self._logger.info(
            "agent.tool.outcome",
            outcome_phase="post_execution",
            call_id=call_id,
            agent_name=agent_name,
            intended_tool=tool_name,
            outcome_status=outcome_status,
            error_code=error_code,
            intent_fulfilled=intent_fulfilled,
            latency_ms=latency_ms,
            outcome_payload_keys=sorted(scrubbed_result.keys())
            if isinstance(scrubbed_result, dict)
            else [],
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        error: Exception,
    ) -> Any:
        """Capture unexpected tool exceptions as explicit failed outcomes."""
        _ = tool_args
        tool_name = getattr(tool, "name", str(tool))
        agent_name = getattr(tool_context, "agent_name", "unknown_agent")
        key = self._context_key(tool_context, f"tool:{tool_name}")
        pending = self._pending_tools.pop(key, None)
        latency_ms = round((time.perf_counter() - pending.started_at) * 1000, 2) if pending else 0.0
        call_id = pending.call_id if pending else "uncorrelated"

        if pending and pending.span is not None:
            pending.span.record_exception(error)
            pending.span.set_status(Status(StatusCode.ERROR, str(error)))
            pending.span.end()

        self._logger.error(
            "agent.tool.outcome",
            outcome_phase="post_execution",
            call_id=call_id,
            agent_name=agent_name,
            intended_tool=tool_name,
            outcome_status="exception",
            intent_fulfilled=False,
            error_type=type(error).__name__,
            latency_ms=latency_ms,
        )
        return None
