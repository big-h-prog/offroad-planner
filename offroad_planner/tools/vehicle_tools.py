"""4WD vehicle capability evaluation and overland fuel/water range calculation tools."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from offroad_planner.data.synthetic_trails import SYNTHETIC_TRAILS, get_trail_by_id
from offroad_planner.schemas.errors import (
    ToolErrorCode,
    build_guided_error,
    format_validation_error,
)
from offroad_planner.schemas.models import (
    DrivetrainType,
    FuelWaterBudgetInput,
    FuelWaterBudgetOutput,
    TireType,
    TrailDifficulty,
    TrailStatus,
    VehicleProfile,
    VehicleReadinessInput,
    VehicleReadinessOutput,
)

_DRIVETRAIN_RANK: dict[DrivetrainType, int] = {
    DrivetrainType.AWD: 1,
    DrivetrainType.FOUR_WD_HIGH: 2,
    DrivetrainType.FOUR_WD_LOW_RANGE: 3,
    DrivetrainType.FOUR_WD_LOCKED: 4,
}

_TIRE_RANK: dict[TireType, int] = {
    TireType.HIGHWAY: 1,
    TireType.ALL_TERRAIN: 2,
    TireType.MUD_TERRAIN: 3,
}


def evaluate_4wd_vehicle_trail_readiness(
    trail_id: str,
    make_model: str,
    drivetrain: str,
    ground_clearance_mm: int,
    tire_type: str,
    has_snorkel: bool = False,
    has_winch_or_recovery_boards: bool = False,
    has_satellite_communicator: bool = False,
) -> dict[str, Any]:
    """Audit whether a specific 4WD vehicle safely meets all technical thresholds for a trail.

    Compares the vehicle's drivetrain, measured ground clearance, tire tread class,
    water-fording equipment (snorkel), and self-recovery gear against the selected
    trail's minimum requirements. Returns explicit blocking deficiencies and cold tire
    pressure recommendations for highway vs. off-road sections.

    Args:
        trail_id: Canonical trail ID (e.g., ``"TRL-REDSTONE-01"``).
        make_model: Vehicle make and model string (e.g., ``"Toyota LandCruiser Prado"``).
        drivetrain: Drivetrain capability classification; one of ``"awd"``,
            ``"4wd_high_only"``, ``"4wd_low_range"``, or ``"4wd_low_range_with_lockers"``.
        ground_clearance_mm: Underbody ground clearance in millimeters (120 to 450).
        tire_type: Installed tire class; one of ``"highway"``, ``"all_terrain"``, or
            ``"mud_terrain"``.
        has_snorkel: True if a sealed raised air intake/snorkel is installed.
        has_winch_or_recovery_boards: True if recovery gear (winch, traction boards,
            rated recovery points, snatch strap) is carried.
        has_satellite_communicator: True if a two-way satellite messenger or PLB is carried.

    Returns:
        Schema-validated ``VehicleReadinessOutput`` dictionary detailing capability
        verdict, 0-100 readiness score, blocking safety deficiencies, recommended gear,
        and tire pressure guidance; OR a ``ToolErrorResponse`` with recovery instructions.
    """
    try:
        validated = VehicleReadinessInput(
            trail_id=trail_id.strip().upper(),
            vehicle=VehicleProfile(
                make_model=make_model,
                drivetrain=DrivetrainType(drivetrain.strip().lower()),
                ground_clearance_mm=ground_clearance_mm,
                tire_type=TireType(tire_type.strip().lower()),
                has_snorkel=has_snorkel,
                has_winch_or_recovery_boards=has_winch_or_recovery_boards,
                has_satellite_communicator=has_satellite_communicator,
            ),
        )
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            return format_validation_error(
                "evaluate_4wd_vehicle_trail_readiness",
                exc,
                valid_alternatives=[
                    f"drivetrain in {[d.value for d in DrivetrainType]}",
                    f"tire_type in {[t.value for t in TireType]}",
                ],
            )
        return build_guided_error(
            error_code=ToolErrorCode.INVALID_INPUT,
            message=f"Invalid vehicle specification value: {exc}",
            recovery_instructions=(
                "Map the user's vehicle description to canonical enum values for drivetrain "
                "and tire_type listed in valid_alternatives, then re-invoke this tool."
            ),
            valid_alternatives=[
                f"drivetrain: {[d.value for d in DrivetrainType]}",
                f"tire_type: {[t.value for t in TireType]}",
            ],
            retryable=True,
        )

    trail = get_trail_by_id(validated.trail_id)
    if trail is None:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_NOT_FOUND,
            message=f"Trail '{validated.trail_id}' was not found.",
            recovery_instructions=(
                "Call search_offroad_trails_by_criteria first to select a valid trail_id "
                "before evaluating vehicle readiness."
            ),
            valid_alternatives=sorted(SYNTHETIC_TRAILS.keys()),
            retryable=True,
        )

    if trail.status == TrailStatus.CLOSED:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_CLOSED,
            message=(
                f"Trail '{trail.trail_id}' ({trail.name}) is CLOSED: "
                f"{trail.closure_reason or 'Active safety closure.'}"
            ),
            recovery_instructions=(
                "Do NOT plan or approve travel on a closed track. Call "
                "search_offroad_trails_by_criteria with include_closed=False to recommend "
                "an open alternative suited to the driver's vehicle."
            ),
            valid_alternatives=[
                f"{t.trail_id} ({t.name}, {t.difficulty.value})"
                for t in SYNTHETIC_TRAILS.values()
                if t.status != TrailStatus.CLOSED
            ],
            retryable=True,
        )

    vehicle = validated.vehicle
    blockers: list[str] = []
    recommendations: list[str] = []
    score = 100

    if _DRIVETRAIN_RANK[vehicle.drivetrain] < _DRIVETRAIN_RANK[trail.required_drivetrain]:
        blockers.append(
            f"Drivetrain '{vehicle.drivetrain.value}' is below required "
            f"'{trail.required_drivetrain.value}' for {trail.name}."
        )
        score -= 40

    if vehicle.ground_clearance_mm < trail.min_clearance_mm:
        deficit = trail.min_clearance_mm - vehicle.ground_clearance_mm
        blockers.append(
            f"Ground clearance ({vehicle.ground_clearance_mm} mm) is {deficit} mm below "
            f"the minimum safe clearance ({trail.min_clearance_mm} mm)."
        )
        score -= 30

    if _TIRE_RANK[vehicle.tire_type] < _TIRE_RANK[trail.recommended_tires]:
        if vehicle.tire_type == TireType.HIGHWAY and trail.difficulty != TrailDifficulty.EASY:
            blockers.append(
                f"Highway tires are unsafe on {trail.difficulty.value} terrain; minimum "
                f"'{trail.recommended_tires.value}' tires required."
            )
            score -= 25
        else:
            recommendations.append(
                f"Upgrade to '{trail.recommended_tires.value}' tires for reliable traction."
            )
            score -= 10

    if trail.max_water_crossing_cm >= 60 and not vehicle.has_snorkel:
        blockers.append(
            f"Trail includes {trail.max_water_crossing_cm} cm water crossings; a raised "
            "air intake (snorkel) is mandatory to avoid engine hydrolock."
        )
        score -= 20

    if (
        trail.difficulty in {TrailDifficulty.DIFFICULT, TrailDifficulty.EXTREME}
        and not vehicle.has_winch_or_recovery_boards
    ):
        blockers.append(
            "Self-recovery gear (traction boards, rated recovery points, and snatch strap "
            "or winch) is mandatory for difficult/extreme tracks."
        )
        score -= 15
    elif not vehicle.has_winch_or_recovery_boards:
        recommendations.append("Pack traction boards, rated bow shackles, and a long-handled shovel.")

    if not vehicle.has_satellite_communicator and trail.fuel_resupply_gap_km >= 180:
        recommendations.append(
            "Carry a two-way satellite messenger or PLB because cellular coverage is absent/ridge-only."
        )
        score -= 5

    offroad_psi = 18 if "sand" in trail.terrain_tags else 24
    output = VehicleReadinessOutput(
        trail_id=trail.trail_id,
        trail_name=trail.name,
        is_capable=len(blockers) == 0,
        readiness_score=max(0, min(100, score)),
        blocking_deficiencies=blockers,
        recommended_gear_additions=recommendations,
        recommended_tire_pressure_psi={
            "highway_psi": 36,
            "offroad_psi": offroad_psi,
        },
    )
    return output.model_dump(mode="json")


def calculate_overland_fuel_and_water_budget(
    trail_id: str,
    tank_capacity_liters: float,
    offroad_consumption_l_per_100km: float,
    travelers_count: int,
    trip_days: int,
    ambient_max_temp_c: float = 28.0,
) -> dict[str, Any]:
    """Calculate mandatory fuel (with 25% off-road safety reserve) and potable water requirements.

    Computes fuel consumption across the trail's longest stretch without resupply
    stations, adds a mandatory 25% off-road/low-range contingency reserve, determines
    how many auxiliary jerry-can liters are required, and calculates temperature-adjusted
    water rations plus a 2-day breakdown reserve.

    Args:
        trail_id: Canonical trail ID (e.g., ``"TRL-SALTBUSH-06"``).
        tank_capacity_liters: Installed usable fuel tank capacity in liters (20 to 300).
        offroad_consumption_l_per_100km: Expected off-road burn rate in L/100km (5 to 45).
            Note that sand, mud, and low-range climbing typically burn 25-40% more than
            highway ratings.
        travelers_count: Total number of people in the vehicle/convoy (1 to 12).
        trip_days: Planned number of days away from reliable water/fuel resupply (1 to 14).
        ambient_max_temp_c: Forecast daytime high temperature in Celsius (-25 to 55);
            temperatures above 32C trigger elevated desert hydration rations.

    Returns:
        Schema-validated ``FuelWaterBudgetOutput`` dictionary with exact fuel liters,
        jerry-can deficit, water totals, and rationing notes; OR a ``ToolErrorResponse``
        with recovery guidance if inputs fail bounds checks.
    """
    try:
        validated = FuelWaterBudgetInput(
            trail_id=trail_id.strip().upper(),
            tank_capacity_liters=tank_capacity_liters,
            offroad_consumption_l_per_100km=offroad_consumption_l_per_100km,
            travelers_count=travelers_count,
            trip_days=trip_days,
            ambient_max_temp_c=ambient_max_temp_c,
        )
    except ValidationError as exc:
        return format_validation_error(
            "calculate_overland_fuel_and_water_budget",
            exc,
            valid_alternatives=[
                "tank_capacity_liters between 20 and 300",
                "offroad_consumption_l_per_100km between 5 and 45",
                "trip_days between 1 and 14",
            ],
        )

    trail = get_trail_by_id(validated.trail_id)
    if trail is None:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_NOT_FOUND,
            message=f"Unknown trail_id '{validated.trail_id}'.",
            recovery_instructions=(
                "Call search_offroad_trails_by_criteria to retrieve a valid trail_id "
                "before computing fuel and water budgets."
            ),
            valid_alternatives=sorted(SYNTHETIC_TRAILS.keys()),
            retryable=True,
        )

    base_fuel = (trail.fuel_resupply_gap_km / 100.0) * validated.offroad_consumption_l_per_100km
    reserve_fuel = base_fuel * 0.25
    total_fuel = round(base_fuel + reserve_fuel, 1)
    extra_fuel = round(max(0.0, total_fuel - validated.tank_capacity_liters), 1)

    liters_per_person_per_day = 7.0 if validated.ambient_max_temp_c >= 32.0 else 4.5
    emergency_days = 2
    total_water = round(
        validated.travelers_count * (validated.trip_days + emergency_days) * liters_per_person_per_day,
        1,
    )

    notes = [
        f"Includes mandatory 25% off-road safety reserve ({round(reserve_fuel, 1)} L) across "
        f"the {trail.fuel_resupply_gap_km} km resupply gap.",
        f"Water calculation uses {liters_per_person_per_day} L/person/day plus a "
        f"{emergency_days}-day stranding emergency reserve.",
    ]
    if extra_fuel > 0:
        jerry_cans = int((extra_fuel + 19.9) // 20)
        notes.append(
            f"Tank capacity ({validated.tank_capacity_liters} L) is insufficient alone; "
            f"carry at least {jerry_cans} x 20L approved jerry can(s) ({extra_fuel} L deficit)."
        )

    output = FuelWaterBudgetOutput(
        trail_id=trail.trail_id,
        fuel_resupply_gap_km=trail.fuel_resupply_gap_km,
        estimated_fuel_needed_liters=round(base_fuel, 1),
        safety_reserve_liters=round(reserve_fuel, 1),
        total_fuel_required_liters=total_fuel,
        extra_jerry_can_liters_needed=extra_fuel,
        fuel_feasible_without_jerry_cans=extra_fuel == 0.0,
        recommended_water_liters_total=total_water,
        rationing_notes=notes,
    )
    return output.model_dump(mode="json")
