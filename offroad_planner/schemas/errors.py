"""Guided, machine-readable error responses for LLM self-recovery.

Tools NEVER raise unhandled exceptions back to the ADK runtime for domain or
input-validation errors. Instead, they return a structured ``ToolErrorResponse``
containing concrete recovery instructions and valid alternatives so the LLM can
correct arguments or gracefully guide the user.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ToolErrorCode(StrEnum):
    """Canonical error codes emitted by TrailForge tools."""

    INVALID_INPUT = "INVALID_INPUT"
    TRAIL_NOT_FOUND = "TRAIL_NOT_FOUND"
    TRAIL_CLOSED = "TRAIL_CLOSED"
    VEHICLE_INCOMPATIBLE = "VEHICLE_INCOMPATIBLE"
    INSUFFICIENT_RANGE = "INSUFFICIENT_RANGE"
    INVALID_DATE_RANGE = "INVALID_DATE_RANGE"
    HUMAN_CONFIRMATION_REQUIRED = "HUMAN_CONFIRMATION_REQUIRED"
    HUMAN_CONFIRMATION_REJECTED = "HUMAN_CONFIRMATION_REJECTED"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    BACKEND_UNAVAILABLE = "BACKEND_UNAVAILABLE"


class ToolErrorResponse(BaseModel):
    """Structured error payload with explicit LLM recovery guidance."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = Field(
        default="error",
        description="Fixed discriminator indicating tool execution did not complete normally.",
    )
    error_code: ToolErrorCode = Field(
        description="Stable symbolic error code for programmatic and LLM branching."
    )
    message: str = Field(
        description="Clear, concise explanation of why the tool call failed."
    )
    recovery_instructions: str = Field(
        description="Actionable step-by-step guidance telling the LLM how to fix or work around this error."
    )
    valid_alternatives: list[str] = Field(
        default_factory=list,
        description="Concrete valid parameter values, trail IDs, or fallback actions.",
    )
    retryable: bool = Field(
        default=True,
        description="Whether retrying with corrected arguments is expected to succeed.",
    )


def build_guided_error(
    *,
    error_code: ToolErrorCode,
    message: str,
    recovery_instructions: str,
    valid_alternatives: list[str] | None = None,
    retryable: bool = True,
) -> dict[str, Any]:
    """Build a schema-validated guided error dict for return from a tool."""
    payload = ToolErrorResponse(
        error_code=error_code,
        message=message,
        recovery_instructions=recovery_instructions,
        valid_alternatives=valid_alternatives or [],
        retryable=retryable,
    )
    return payload.model_dump(mode="json")


def format_validation_error(
    tool_name: str,
    exc: ValidationError,
    *,
    valid_alternatives: list[str] | None = None,
) -> dict[str, Any]:
    """Convert a Pydantic ``ValidationError`` into actionable LLM recovery guidance."""
    issues = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "input"
        issues.append(f"{loc}: {err.get('msg', 'invalid value')}")
    detail_str = "; ".join(issues)
    return build_guided_error(
        error_code=ToolErrorCode.INVALID_INPUT,
        message=f"Schema validation failed for '{tool_name}': {detail_str}.",
        recovery_instructions=(
            f"Inspect the invalid field(s) ({detail_str}) and re-invoke '{tool_name}' "
            "with arguments conforming to the strict parameter schema and units."
        ),
        valid_alternatives=valid_alternatives or [],
        retryable=True,
    )
