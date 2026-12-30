"""Human-in-the-Loop (HITL) confirmation gates for high-stakes off-road actions."""

from offroad_planner.hitl.confirmation import (
    ConfirmationDecision,
    HumanConfirmationProposal,
    evaluate_hitl_gate,
    requires_float_plan_confirmation,
    requires_permit_confirmation,
)

__all__ = [
    "ConfirmationDecision",
    "HumanConfirmationProposal",
    "evaluate_hitl_gate",
    "requires_float_plan_confirmation",
    "requires_permit_confirmation",
]
