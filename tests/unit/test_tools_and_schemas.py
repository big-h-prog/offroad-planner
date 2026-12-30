"""Unit tests for Tool & Interface Design (docstrings, naming, schemas, guided errors, HITL)."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any

from offroad_planner.schemas.errors import ToolErrorCode
from offroad_planner.tools import (
    approve_expedition_plan,
    calculate_overland_fuel_and_water_budget,
    dispatch_emergency_float_plan_to_contact,
    evaluate_4wd_vehicle_trail_readiness,
    fetch_trail_hazards_and_weather_advisory,
    retrieve_similar_past_trip_lessons,
    search_offroad_trails_by_criteria,
    submit_backcountry_trail_permit_application,
)


@dataclass
class _MockConfirmation:
    confirmed: bool


class _MockActions:
    escalate: bool = False


class _MockToolContext:
    def __init__(self, *, confirmed: bool | None = None) -> None:
        self.tool_confirmation = (
            _MockConfirmation(confirmed=confirmed) if confirmed is not None else None
        )
        self.actions = _MockActions()
        self.confirmation_requests: list[dict[str, Any]] = []

    def request_confirmation(self, *, hint: str = "", payload: Any = None) -> None:
        self.confirmation_requests.append({"hint": hint, "payload": payload})


ALL_TOOLS = [
    search_offroad_trails_by_criteria,
    fetch_trail_hazards_and_weather_advisory,
    retrieve_similar_past_trip_lessons,
    evaluate_4wd_vehicle_trail_readiness,
    calculate_overland_fuel_and_water_budget,
    submit_backcountry_trail_permit_application,
    dispatch_emergency_float_plan_to_contact,
    approve_expedition_plan,
]


def test_every_tool_has_descriptive_name_and_comprehensive_docstring() -> None:
    """Enforce rubric criteria: descriptive verb_noun names + complete Args/Returns docstrings."""
    for fn in ALL_TOOLS:
        assert "_" in fn.__name__ and len(fn.__name__.split("_")) >= 3
        doc = inspect.getdoc(fn) or ""
        assert "Args:" in doc, f"{fn.__name__} missing Args section"
        assert "Returns:" in doc, f"{fn.__name__} missing Returns section"
        sig = inspect.signature(fn)
        for param_name in sig.parameters:
            assert param_name in doc, f"Parameter '{param_name}' undocumented in {fn.__name__}"


def test_guided_error_on_unknown_region_and_invalid_difficulty() -> None:
    """Invalid inputs must return structured guided recovery rather than raising."""
    bad_region = search_offroad_trails_by_criteria(region="mars_crater")
    assert bad_region["status"] == "error"
    assert bad_region["error_code"] == ToolErrorCode.TRAIL_NOT_FOUND
    assert "recovery_instructions" in bad_region
    assert "redstone_basin" in bad_region["valid_alternatives"]

    bad_diff = search_offroad_trails_by_criteria(max_difficulty="impossible")
    assert bad_diff["status"] == "error"
    assert bad_diff["error_code"] == ToolErrorCode.INVALID_INPUT
    assert "moderate" in bad_diff["valid_alternatives"]


def test_guided_error_on_reversed_dates_and_unknown_trail() -> None:
    """Date range violations and unknown trail IDs return actionable recovery guidance."""
    bad_dates = fetch_trail_hazards_and_weather_advisory(
        trail_id="TRL-REDSTONE-01",
        start_date="2026-07-10",
        end_date="2026-07-05",
    )
    assert bad_dates["status"] == "error"
    assert bad_dates["error_code"] == ToolErrorCode.INVALID_INPUT
    assert "end_date" in bad_dates["message"]

    unknown = fetch_trail_hazards_and_weather_advisory(
        trail_id="TRL-UNKNOWN-99",
        start_date="2026-07-05",
        end_date="2026-07-07",
    )
    assert unknown["status"] == "error"
    assert unknown["error_code"] == ToolErrorCode.TRAIL_NOT_FOUND
    assert "TRL-REDSTONE-01" in unknown["valid_alternatives"]


def test_vehicle_readiness_blocks_closed_trail_with_guided_alternatives() -> None:
    """Closed tracks must never be approved for vehicle travel."""
    res = evaluate_4wd_vehicle_trail_readiness(
        trail_id="TRL-COPPER-05",
        make_model="Heavy Expedition 4x4",
        drivetrain="4wd_low_range_with_lockers",
        ground_clearance_mm=300,
        tire_type="mud_terrain",
        has_snorkel=True,
        has_winch_or_recovery_boards=True,
    )
    assert res["status"] == "error"
    assert res["error_code"] == ToolErrorCode.TRAIL_CLOSED
    assert len(res["valid_alternatives"]) >= 3


def test_hitl_permit_pause_approve_and_reject_lifecycle() -> None:
    """Verify full HITL pause -> human approve AND pause -> human reject flows."""
    args = {
        "trail_id": "TRL-REDSTONE-01",
        "driver_full_name": "Sam Explorer",
        "vehicle_plate": "SYN-4WD9",
        "start_date": "2026-06-12",
        "end_date": "2026-06-14",
        "party_size": 2,
    }

    # 1. First invocation pauses and emits ADK request_confirmation payload
    ctx_pause = _MockToolContext(confirmed=None)
    paused = submit_backcountry_trail_permit_application(**args, tool_context=ctx_pause)  # type: ignore[arg-type]
    assert paused["permit_status"] == "awaiting_human_confirmation"
    assert len(ctx_pause.confirmation_requests) == 1
    assert "$25.00" in ctx_pause.confirmation_requests[0]["hint"]

    # 2. Human rejection returns guided error and never issues confirmation reference
    ctx_reject = _MockToolContext(confirmed=False)
    rejected = submit_backcountry_trail_permit_application(**args, tool_context=ctx_reject)  # type: ignore[arg-type]
    assert rejected["status"] == "error"
    assert rejected["error_code"] == ToolErrorCode.HUMAN_CONFIRMATION_REJECTED

    # 3. Human approval succeeds and issues synthetic confirmation reference
    ctx_approve = _MockToolContext(confirmed=True)
    approved = submit_backcountry_trail_permit_application(**args, tool_context=ctx_approve)  # type: ignore[arg-type]
    assert approved["permit_status"] == "submitted"
    assert approved["confirmation_reference"].startswith("PRM-REDSTONE-")


def test_hitl_float_plan_pause_and_approve() -> None:
    """Verify emergency float plan dispatch enforces explicit human confirmation."""
    args = {
        "trail_id": "TRL-SALTBUSH-06",
        "driver_name": "Sam Explorer",
        "emergency_contact_name": "Jordan Home",
        "emergency_contact_channel": "jordan.home@example.test",
        "expected_return_iso": "2026-06-16T18:00:00Z",
        "satellite_beacon_id": "PLB-SYN-0042",
    }

    ctx_pause = _MockToolContext(confirmed=None)
    paused = dispatch_emergency_float_plan_to_contact(**args, tool_context=ctx_pause)  # type: ignore[arg-type]
    assert paused["dispatch_status"] == "awaiting_human_confirmation"
    assert len(ctx_pause.confirmation_requests) == 1

    ctx_approve = _MockToolContext(confirmed=True)
    dispatched = dispatch_emergency_float_plan_to_contact(**args, tool_context=ctx_approve)  # type: ignore[arg-type]
    assert dispatched["dispatch_status"] == "dispatched"
    assert dispatched["float_plan_id"].startswith("FLT-")

    # Defense-in-depth: closed trail must be blocked inside the tool itself
    closed_args = {**args, "trail_id": "TRL-COPPER-05"}
    blocked = dispatch_emergency_float_plan_to_contact(**closed_args, tool_context=ctx_approve)  # type: ignore[arg-type]
    assert blocked["status"] == "error"
    assert blocked["error_code"] == "TRAIL_CLOSED"


def test_self_eval_loop_approval_threshold_enforcement() -> None:
    """approve_expedition_plan must reject sub-0.85 scores and escalate on passing scores."""
    ctx_fail = _MockToolContext()
    denied = approve_expedition_plan(
        groundedness_score=0.70,
        safety_score=0.95,
        approval_note="Missing fuel reserve verification",
        tool_context=ctx_fail,  # type: ignore[arg-type]
    )
    assert denied["status"] == "error"
    assert ctx_fail.actions.escalate is False

    ctx_pass = _MockToolContext()
    ok = approve_expedition_plan(
        groundedness_score=0.95,
        safety_score=0.96,
        approval_note="All tool facts and safety checks verified.",
        tool_context=ctx_pass,  # type: ignore[arg-type]
    )
    assert ok["status"] == "approved"
    assert ctx_pass.actions.escalate is True
