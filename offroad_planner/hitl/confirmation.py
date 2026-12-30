"""Explicit Human-in-the-Loop (HITL) confirmation hooks built on Google ADK.

High-stakes actions — specifically committing a paid backcountry permit application
or dispatching an emergency float plan with overdue search-and-rescue escalation —
MUST pause execution and obtain explicit human confirmation before proceeding.

Supports both ADK confirmation mechanisms:
1. Declarative ``FunctionTool(..., require_confirmation=predicate)`` hooks.
2. Programmatic ``tool_context.request_confirmation(hint=..., payload=...)`` pause/resume
   handling inside tools for custom approval summaries and rejection handling.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ConfirmationDecision(StrEnum):
    """Outcome of checking ADK's ``tool_context.tool_confirmation`` state."""

    NEEDS_CONFIRMATION = "needs_confirmation"
    APPROVED = "approved"
    REJECTED = "rejected"


class HumanConfirmationProposal(BaseModel):
    """Structured review payload displayed to a human approver before execution."""

    model_config = ConfigDict(extra="forbid")

    action_type: str = Field(description="High-stakes action identifier.")
    summary: str = Field(description="Human-readable summary of what will happen if approved.")
    irreversible_impact: str = Field(description="Financial, legal, or safety impact of execution.")
    details: dict[str, Any] = Field(description="Sanitized key-value parameters for human verification.")


def requires_permit_confirmation(
    trail_id: str,
    driver_full_name: str,
    vehicle_plate: str,
    start_date: str,
    end_date: str,
    party_size: int = 1,
) -> bool:
    """Declarative ADK ``require_confirmation`` predicate for backcountry permits.

    Every backcountry permit submission commits a fee and registers a vehicle/party
    with park rangers, so human confirmation is ALWAYS required.
    """
    _ = (trail_id, driver_full_name, vehicle_plate, start_date, end_date, party_size)
    return True


def requires_float_plan_confirmation(
    trail_id: str,
    driver_name: str,
    emergency_contact_name: str,
    emergency_contact_channel: str,
    expected_return_iso: str,
    satellite_beacon_id: str | None = None,
) -> bool:
    """Declarative ADK ``require_confirmation`` predicate for emergency float plans.

    Transmitting an emergency check-in schedule to an external contact can trigger
    search-and-rescue escalation if dates are wrong, so explicit human verification
    is ALWAYS required before dispatch.
    """
    _ = (
        trail_id,
        driver_name,
        emergency_contact_name,
        emergency_contact_channel,
        expected_return_iso,
        satellite_beacon_id,
    )
    return True


def evaluate_hitl_gate(
    tool_context: Any | None,
    proposal: HumanConfirmationProposal,
) -> ConfirmationDecision:
    """Check ADK ``ToolContext`` confirmation state and trigger pause if unapproved.

    When running inside Google ADK's Runner, calling ``tool_context.request_confirmation``
    emits an ``adk_request_confirmation`` event that halts execution until the human
    responds with ``ToolConfirmation(confirmed=True|False)``.

    Args:
        tool_context: Optional ADK ``ToolContext`` passed by the framework.
        proposal: Structured proposal presented to the human reviewer.

    Returns:
        ``ConfirmationDecision.APPROVED`` if explicitly confirmed,
        ``ConfirmationDecision.REJECTED`` if explicitly denied, or
        ``ConfirmationDecision.NEEDS_CONFIRMATION`` when execution must pause.
    """
    if tool_context is None:
        return ConfirmationDecision.NEEDS_CONFIRMATION

    confirmation = getattr(tool_context, "tool_confirmation", None)
    if confirmation is None:
        request_fn = getattr(tool_context, "request_confirmation", None)
        if callable(request_fn):
            request_fn(
                hint=f"{proposal.summary} Impact: {proposal.irreversible_impact}",
                payload=proposal.model_dump(mode="json"),
            )
        return ConfirmationDecision.NEEDS_CONFIRMATION

    confirmed = bool(getattr(confirmation, "confirmed", False))
    return ConfirmationDecision.APPROVED if confirmed else ConfirmationDecision.REJECTED
