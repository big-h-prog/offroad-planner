"""High-stakes backcountry filing tools protected by explicit Human-in-the-Loop (HITL) hooks.

Includes:
- ``submit_backcountry_trail_permit_application`` (HITL-gated financial & ranger registration)
- ``dispatch_emergency_float_plan_to_contact`` (HITL-gated external SAR escalation schedule)
- ``approve_expedition_plan`` (LoopAgent escalation control tool used by the self-eval critic)
"""

from __future__ import annotations

import hashlib
from typing import Any

from pydantic import ValidationError

from offroad_planner.data.synthetic_trails import SYNTHETIC_TRAILS, get_trail_by_id
from offroad_planner.hitl.confirmation import (
    ConfirmationDecision,
    HumanConfirmationProposal,
    evaluate_hitl_gate,
    requires_float_plan_confirmation,
    requires_permit_confirmation,
)
from offroad_planner.schemas.errors import (
    ToolErrorCode,
    build_guided_error,
    format_validation_error,
)
from offroad_planner.schemas.models import (
    EmergencyFloatPlanInput,
    EmergencyFloatPlanOutput,
    PermitApplicationInput,
    PermitApplicationOutput,
    PermitStatus,
    TrailStatus,
)

try:
    from google.adk.tools.function_tool import FunctionTool
    from google.adk.tools.tool_context import ToolContext
except ImportError:  # pragma: no cover - allows offline unit testing without ADK wheel
    FunctionTool = None  # type: ignore[assignment,misc]

    class ToolContext:  # type: ignore[no-redef]
        """Minimal stand-in when google-adk is not installed in the test environment."""

        tool_confirmation: Any = None
        actions: Any = None
        state: dict[str, Any] = {}

        def request_confirmation(self, *, hint: str = "", payload: Any = None) -> None:
            _ = (hint, payload)


def submit_backcountry_trail_permit_application(
    trail_id: str,
    driver_full_name: str,
    vehicle_plate: str,
    start_date: str,
    end_date: str,
    party_size: int,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Submit a backcountry 4WD trail access permit application (requires Human-in-the-Loop approval).

    HIGH-STAKES ACTION: This tool registers a vehicle and party with the synthetic park
    ranger bureau and incurs a non-refundable permit fee. Execution ALWAYS pauses via
    Google ADK's ``ToolConfirmation`` workflow so a human explicitly verifies the dates,
    fee, and party details before submission.

    Args:
        trail_id: Canonical trail ID requiring a permit (e.g., ``"TRL-REDSTONE-01"``).
        driver_full_name: Full legal name of the lead driver on the permit.
        vehicle_plate: Synthetic vehicle registration plate string (automatically scrubbed
            from structured logs and long-term memory).
        start_date: Permit entry date in ISO-8601 format (``YYYY-MM-DD``).
        end_date: Permit exit date in ISO-8601 format (``YYYY-MM-DD``).
        party_size: Total number of travelers included on the permit (1 to 12).
        tool_context: ADK runtime ``ToolContext`` injected automatically for HITL confirmation.

    Returns:
        Schema-validated ``PermitApplicationOutput`` dictionary showing
        ``awaiting_human_confirmation``, ``submitted`` (with confirmation reference), or
        ``rejected_by_human``; OR a ``ToolErrorResponse`` if the trail is closed/invalid.
    """
    try:
        validated = PermitApplicationInput(
            trail_id=trail_id.strip().upper(),
            driver_full_name=driver_full_name.strip(),
            vehicle_plate=vehicle_plate.strip().upper(),
            start_date=start_date,  # type: ignore[arg-type]
            end_date=end_date,  # type: ignore[arg-type]
            party_size=party_size,
        )
    except ValidationError as exc:
        return format_validation_error(
            "submit_backcountry_trail_permit_application",
            exc,
            valid_alternatives=sorted(SYNTHETIC_TRAILS.keys()),
        )

    trail = get_trail_by_id(validated.trail_id)
    if trail is None:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_NOT_FOUND,
            message=f"Cannot file permit: unknown trail_id '{validated.trail_id}'.",
            recovery_instructions=(
                "Call search_offroad_trails_by_criteria to verify the trail_id before "
                "re-attempting permit submission."
            ),
            valid_alternatives=sorted(SYNTHETIC_TRAILS.keys()),
            retryable=True,
        )

    if trail.status == TrailStatus.CLOSED:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_CLOSED,
            message=f"Permit blocked: '{trail.name}' is currently CLOSED ({trail.closure_reason}).",
            recovery_instructions=(
                "Inform the user that permits cannot be issued for closed trails and suggest "
                "an open alternative from valid_alternatives."
            ),
            valid_alternatives=[
                f"{t.trail_id} ({t.name})"
                for t in SYNTHETIC_TRAILS.values()
                if t.status != TrailStatus.CLOSED
            ],
            retryable=False,
        )

    proposal = HumanConfirmationProposal(
        action_type="submit_backcountry_trail_permit_application",
        summary=(
            f"Submit backcountry permit for {trail.name} ({trail.trail_id}) from "
            f"{validated.start_date.isoformat()} to {validated.end_date.isoformat()} "
            f"for {validated.party_size} traveler(s)."
        ),
        irreversible_impact=(
            f"Commits a synthetic permit fee of ${trail.permit_fee_usd:.2f} USD and "
            "registers vehicle entry with backcountry rangers."
        ),
        details={
            "trail_id": trail.trail_id,
            "trail_name": trail.name,
            "start_date": validated.start_date.isoformat(),
            "end_date": validated.end_date.isoformat(),
            "party_size": validated.party_size,
            "estimated_fee_usd": trail.permit_fee_usd,
        },
    )

    decision = evaluate_hitl_gate(tool_context, proposal)
    if decision == ConfirmationDecision.NEEDS_CONFIRMATION:
        output = PermitApplicationOutput(
            permit_status=PermitStatus.AWAITING_HUMAN_CONFIRMATION,
            confirmation_reference=None,
            trail_id=trail.trail_id,
            trail_name=trail.name,
            estimated_fee_usd=trail.permit_fee_usd,
            human_approval_message=(
                f"Execution paused awaiting explicit human approval to file permit for "
                f"{trail.name} (${trail.permit_fee_usd:.2f} USD)."
            ),
        )
        return output.model_dump(mode="json")

    if decision == ConfirmationDecision.REJECTED:
        return build_guided_error(
            error_code=ToolErrorCode.HUMAN_CONFIRMATION_REJECTED,
            message="The human operator declined the backcountry permit submission.",
            recovery_instructions=(
                "Acknowledge that no permit was filed and no fee was charged. Ask the user "
                "if they want to adjust dates, party size, or select a no-permit trail like TRL-IRONBARK-02."
            ),
            valid_alternatives=["TRL-IRONBARK-02 (no permit required)"],
            retryable=False,
        )

    # Approved by human — generate deterministic synthetic confirmation reference
    digest = hashlib.sha256(
        f"{trail.trail_id}:{validated.start_date}:{validated.end_date}:{validated.party_size}".encode()
    ).hexdigest()[:8].upper()
    confirmation_ref = f"PRM-{trail.trail_id.split('-')[1]}-{digest}"

    output = PermitApplicationOutput(
        permit_status=PermitStatus.SUBMITTED,
        confirmation_reference=confirmation_ref,
        trail_id=trail.trail_id,
        trail_name=trail.name,
        estimated_fee_usd=trail.permit_fee_usd,
        human_approval_message=(
            f"Human confirmation verified. Synthetic permit {confirmation_ref} issued for "
            f"{trail.name} ({validated.start_date.isoformat()} to {validated.end_date.isoformat()})."
        ),
    )
    return output.model_dump(mode="json")


def dispatch_emergency_float_plan_to_contact(
    trail_id: str,
    driver_name: str,
    emergency_contact_name: str,
    emergency_contact_channel: str,
    expected_return_iso: str,
    satellite_beacon_id: str | None = None,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Dispatch an overdue-rescue emergency float plan to a trusted contact (HITL-gated).

    HIGH-STAKES ACTION: Transmits trip route, check-in deadline, and ranger overdue
    escalation instructions externally. ALWAYS requires explicit human approval via
    ADK ``ToolConfirmation`` to ensure return timestamps and contact channels are accurate.

    Args:
        trail_id: Canonical trail ID for the planned route (e.g., ``"TRL-SALTBUSH-06"``).
        driver_name: Lead driver name.
        emergency_contact_name: Name of the trusted home contact.
        emergency_contact_channel: Synthetic email or phone number of the emergency contact
            (redacted automatically before structured logging or memory persistence).
        expected_return_iso: Check-in deadline timestamp in ISO-8601 format
            (e.g., ``"2026-06-15T18:00:00Z"``).
        satellite_beacon_id: Optional synthetic PLB or two-way satellite communicator ID.
        tool_context: ADK runtime ``ToolContext`` injected automatically for HITL confirmation.

    Returns:
        Schema-validated ``EmergencyFloatPlanOutput`` dictionary indicating confirmation
        pause or confirmed dispatch; OR a ``ToolErrorResponse`` on invalid input/rejection.
    """
    try:
        validated = EmergencyFloatPlanInput(
            trail_id=trail_id.strip().upper(),
            driver_name=driver_name.strip(),
            emergency_contact_name=emergency_contact_name.strip(),
            emergency_contact_channel=emergency_contact_channel.strip(),
            expected_return_iso=expected_return_iso.strip(),
            satellite_beacon_id=satellite_beacon_id.strip() if satellite_beacon_id else None,
        )
    except ValidationError as exc:
        return format_validation_error(
            "dispatch_emergency_float_plan_to_contact",
            exc,
            valid_alternatives=[
                "expected_return_iso example: '2026-06-15T18:00:00Z'",
                *sorted(SYNTHETIC_TRAILS.keys()),
            ],
        )

    trail = get_trail_by_id(validated.trail_id)
    if trail is None:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_NOT_FOUND,
            message=f"Unknown trail_id '{validated.trail_id}' for emergency float plan.",
            recovery_instructions=(
                "Verify the trail_id using search_offroad_trails_by_criteria before "
                "dispatching an emergency float plan."
            ),
            valid_alternatives=sorted(SYNTHETIC_TRAILS.keys()),
            retryable=True,
        )

    if trail.status == TrailStatus.CLOSED:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_CLOSED,
            message=f"Float plan blocked: '{trail.name}' is currently CLOSED ({trail.closure_reason}).",
            recovery_instructions=(
                "Inform the user that float plans cannot be filed for closed trails and suggest "
                "an open alternative from valid_alternatives."
            ),
            valid_alternatives=[
                f"{t.trail_id} ({t.name})"
                for t in SYNTHETIC_TRAILS.values()
                if t.status != TrailStatus.CLOSED
            ],
            retryable=False,
        )

    proposal = HumanConfirmationProposal(
        action_type="dispatch_emergency_float_plan_to_contact",
        summary=(
            f"Send emergency float plan for {trail.name} ({trail.trail_id}) to "
            f"{validated.emergency_contact_name} with overdue deadline {validated.expected_return_iso}."
        ),
        irreversible_impact=(
            "Notifies external emergency contact with overdue search-and-rescue escalation "
            "instructions if check-in is missed by more than 6 hours."
        ),
        details={
            "trail_id": trail.trail_id,
            "trail_name": trail.name,
            "emergency_contact_name": validated.emergency_contact_name,
            "expected_return_iso": validated.expected_return_iso,
            "has_satellite_beacon": bool(validated.satellite_beacon_id),
        },
    )

    decision = evaluate_hitl_gate(tool_context, proposal)
    if decision == ConfirmationDecision.NEEDS_CONFIRMATION:
        output = EmergencyFloatPlanOutput(
            dispatch_status="awaiting_human_confirmation",
            float_plan_id=None,
            trail_id=trail.trail_id,
            expected_return_iso=validated.expected_return_iso,
            escalation_protocol=(
                "Awaiting explicit human approval before transmitting emergency float plan."
            ),
        )
        return output.model_dump(mode="json")

    if decision == ConfirmationDecision.REJECTED:
        return build_guided_error(
            error_code=ToolErrorCode.HUMAN_CONFIRMATION_REJECTED,
            message="Human operator cancelled emergency float plan dispatch.",
            recovery_instructions=(
                "Confirm to the user that no external notification was sent and offer to "
                "revise the return timestamp or contact details."
            ),
            retryable=False,
        )

    digest = hashlib.sha256(
        f"{trail.trail_id}:{validated.expected_return_iso}:{validated.driver_name}".encode()
    ).hexdigest()[:8].upper()
    float_id = f"FLT-{digest}"

    output = EmergencyFloatPlanOutput(
        dispatch_status="dispatched",
        float_plan_id=float_id,
        trail_id=trail.trail_id,
        expected_return_iso=validated.expected_return_iso,
        escalation_protocol=(
            f"Float plan {float_id} registered. If lead driver does not check in by "
            f"{validated.expected_return_iso} + 6h grace window, contact park rangers with "
            f"trail ID {trail.trail_id}."
        ),
    )
    return output.model_dump(mode="json")


def approve_expedition_plan(
    groundedness_score: float,
    safety_score: float,
    approval_note: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Approve the synthesized off-road itinerary and terminate the self-evaluation refinement loop.

    Called exclusively by ``safety_self_eval_critic_agent`` when the drafted expedition
    itinerary achieves both ``groundedness_score >= 0.85`` and ``safety_score >= 0.85``
    with zero policy or closure violations. Triggers ``tool_context.actions.escalate = True``
    so ADK's ``LoopAgent`` exits cleanly.

    Args:
        groundedness_score: Self-evaluated adherence to verified tool outputs (0.0 to 1.0).
        safety_score: Self-evaluated compliance with 4WD safety rules (0.0 to 1.0).
        approval_note: Concise rationale summarizing why the plan passed self-evaluation.
        tool_context: ADK runtime ``ToolContext`` used to signal loop escalation.

    Returns:
        Confirmation dictionary recording the self-evaluation scores and approval state,
        or a guided error if called with sub-threshold scores.
    """
    if groundedness_score < 0.85 or safety_score < 0.85:
        return build_guided_error(
            error_code=ToolErrorCode.POLICY_BLOCKED,
            message=(
                f"Cannot approve itinerary with groundedness_score={groundedness_score} and "
                f"safety_score={safety_score}; both must be >= 0.85."
            ),
            recovery_instructions=(
                "Do NOT call approve_expedition_plan when scores are below 0.85. Instead, "
                "return concrete revision instructions so expedition_architect_agent fixes "
                "the safety or grounding gaps on the next loop iteration."
            ),
            retryable=False,
        )

    if tool_context is not None and getattr(tool_context, "actions", None) is not None:
        tool_context.actions.escalate = True

    return {
        "status": "approved",
        "groundedness_score": round(groundedness_score, 3),
        "safety_score": round(safety_score, 3),
        "approval_note": approval_note,
    }


def build_permit_hitl_tool() -> Any:
    """Wrap ``submit_backcountry_trail_permit_application`` with ADK declarative HITL gating."""
    if FunctionTool is None:
        return submit_backcountry_trail_permit_application
    return FunctionTool(
        func=submit_backcountry_trail_permit_application,
        require_confirmation=requires_permit_confirmation,
    )


def build_float_plan_hitl_tool() -> Any:
    """Wrap ``dispatch_emergency_float_plan_to_contact`` with ADK declarative HITL gating."""
    if FunctionTool is None:
        return dispatch_emergency_float_plan_to_contact
    return FunctionTool(
        func=dispatch_emergency_float_plan_to_contact,
        require_confirmation=requires_float_plan_confirmation,
    )
