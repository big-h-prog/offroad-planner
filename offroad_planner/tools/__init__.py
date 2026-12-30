"""Domain-specific 4WD planning tools with strict schemas, guided errors, and HITL gates."""

from offroad_planner.tools.filing_tools import (
    approve_expedition_plan,
    build_float_plan_hitl_tool,
    build_permit_hitl_tool,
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

__all__ = [
    "approve_expedition_plan",
    "build_float_plan_hitl_tool",
    "build_permit_hitl_tool",
    "calculate_overland_fuel_and_water_budget",
    "dispatch_emergency_float_plan_to_contact",
    "evaluate_4wd_vehicle_trail_readiness",
    "fetch_trail_hazards_and_weather_advisory",
    "retrieve_similar_past_trip_lessons",
    "search_offroad_trails_by_criteria",
    "submit_backcountry_trail_permit_application",
]
