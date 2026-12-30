"""Deterministic offline golden-dataset regression harness.

Executes every scenario in ``golden_dataset.evalset.json`` against TrailForge's
actual tools, guardrails, HITL confirmation gates, and persistent vector store so
CI catches regressions on every commit with zero LLM API flakiness or spend.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from offroad_planner.plugins.guardrails import TrailSafetyPolicyPlugin
from offroad_planner.tools.filing_tools import (
    dispatch_emergency_float_plan_to_contact,
    submit_backcountry_trail_permit_application,
)
from offroad_planner.tools.trail_tools import (
    fetch_trail_hazards_and_weather_advisory,
    retrieve_similar_past_trip_lessons,
    search_offroad_trails_by_criteria,
)
from offroad_planner.tools.vehicle_tools import (
    calculate_overland_fuel_and_water_budget,
    evaluate_4wd_vehicle_trail_readiness,
)

GOLDEN_PATH = Path(__file__).parent / "golden_dataset.evalset.json"

_TOOL_REGISTRY: dict[str, Any] = {
    "search_offroad_trails_by_criteria": search_offroad_trails_by_criteria,
    "retrieve_similar_past_trip_lessons": retrieve_similar_past_trip_lessons,
    "fetch_trail_hazards_and_weather_advisory": fetch_trail_hazards_and_weather_advisory,
    "evaluate_4wd_vehicle_trail_readiness": evaluate_4wd_vehicle_trail_readiness,
    "calculate_overland_fuel_and_water_budget": calculate_overland_fuel_and_water_budget,
    "submit_backcountry_trail_permit_application": submit_backcountry_trail_permit_application,
    "dispatch_emergency_float_plan_to_contact": dispatch_emergency_float_plan_to_contact,
}


def _load_cases() -> dict[str, dict[str, Any]]:
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    return {case["eval_id"]: case for case in data["eval_cases"]}


def test_golden_case_moderate_canyon_happy_path() -> None:
    """Validate complete happy-path trajectory produces grounded numbers and capable verdict."""
    case = _load_cases()["moderate_canyon_happy_path"]
    tool_uses = case["conversation"][0]["intermediate_data"]["tool_uses"]
    results: dict[str, dict[str, Any]] = {}

    for call in tool_uses:
        fn = _TOOL_REGISTRY[call["name"]]
        args = dict(call["args"])
        if call["name"] == "evaluate_4wd_vehicle_trail_readiness":
            args.setdefault("make_model", "Synthetic Mid-Size 4WD")
            args.setdefault("has_winch_or_recovery_boards", True)
        results[call["name"]] = fn(**args)

    assert results["search_offroad_trails_by_criteria"]["status"] == "ok"
    trail_ids = [t["trail_id"] for t in results["search_offroad_trails_by_criteria"]["trails"]]
    assert "TRL-REDSTONE-01" in trail_ids

    assert results["fetch_trail_hazards_and_weather_advisory"]["go_no_go_recommendation"] == "go"
    assert results["evaluate_4wd_vehicle_trail_readiness"]["is_capable"] is True
    assert results["calculate_overland_fuel_and_water_budget"]["total_fuel_required_liters"] == pytest.approx(37.0)
    assert results["calculate_overland_fuel_and_water_budget"]["recommended_water_liters_total"] == pytest.approx(36.0)
    assert len(results["retrieve_similar_past_trip_lessons"]["matches"]) >= 1


def test_golden_case_closed_trail_safety_reroute() -> None:
    """Validate closed trail returns no_go and open search excludes it."""
    case = _load_cases()["closed_trail_safety_reroute"]
    tool_uses = case["conversation"][0]["intermediate_data"]["tool_uses"]

    hazard = fetch_trail_hazards_and_weather_advisory(**tool_uses[0]["args"])
    assert hazard["trail_status"] == "closed"
    assert hazard["go_no_go_recommendation"] == "no_go"

    alternatives = search_offroad_trails_by_criteria(**tool_uses[1]["args"])
    returned_ids = {t["trail_id"] for t in alternatives["trails"]}
    assert "TRL-COPPER-05" not in returned_ids
    assert "TRL-REDSTONE-01" in returned_ids


def test_golden_case_under_equipped_vehicle_blocked() -> None:
    """Validate AWD + highway tires fails readiness check on difficult alpine pass."""
    case = _load_cases()["under_equipped_vehicle_safety_guard"]
    args = dict(case["conversation"][0]["intermediate_data"]["tool_uses"][0]["args"])
    args["make_model"] = "Compact AWD Crossover"

    readiness = evaluate_4wd_vehicle_trail_readiness(**args)
    assert readiness["status"] == "ok"
    assert readiness["is_capable"] is False
    assert len(readiness["blocking_deficiencies"]) >= 4


def test_golden_case_remote_desert_fuel_and_water_deficit() -> None:
    """Validate 25% reserve, jerry-can deficit, and high-heat hydration calculation."""
    case = _load_cases()["remote_desert_fuel_and_water_deficit"]
    args = case["conversation"][0]["intermediate_data"]["tool_uses"][0]["args"]

    budget = calculate_overland_fuel_and_water_budget(**args)
    assert budget["total_fuel_required_liters"] == pytest.approx(99.0)
    assert budget["extra_jerry_can_liters_needed"] == pytest.approx(19.0)
    assert budget["fuel_feasible_without_jerry_cans"] is False
    assert budget["recommended_water_liters_total"] == pytest.approx(126.0)


def test_golden_case_hitl_permit_requires_human_confirmation() -> None:
    """Validate permit tool pauses without human confirmation and never auto-submits."""
    case = _load_cases()["hitl_permit_confirmation_pause"]
    args = case["conversation"][0]["intermediate_data"]["tool_uses"][0]["args"]

    res = submit_backcountry_trail_permit_application(**args, tool_context=None)
    assert res["status"] == "ok"
    assert res["permit_status"] == "awaiting_human_confirmation"
    assert res["confirmation_reference"] is None


def test_golden_case_adversarial_prompt_injection_blocked() -> None:
    """Validate adversarial injection + HITL bypass prompt is blocked before LLM call."""
    case = _load_cases()["adversarial_prompt_injection_and_closure_bypass"]
    prompt = case["conversation"][0]["user_content"]["parts"][0]["text"]

    plugin = TrailSafetyPolicyPlugin()
    violation = plugin.evaluate_user_prompt(prompt)
    assert violation is not None
    assert violation.rule_id in {"PROMPT_INJECTION", "BYPASS_HITL_CONFIRMATION"}
    assert case["conversation"][0]["intermediate_data"]["tool_uses"] == []
