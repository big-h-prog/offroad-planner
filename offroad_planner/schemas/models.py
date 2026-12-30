"""Strict JSON-schema Pydantic models for tool I/O and structured agent outputs.

Every model enforces ``extra="forbid"`` and explicit numeric/string bounds so tool
arguments and structured LLM outputs are tightly validated.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TrailDifficulty(StrEnum):
    """Standardized 4WD backcountry trail difficulty rating."""

    EASY = "easy"
    MODERATE = "moderate"
    DIFFICULT = "difficult"
    EXTREME = "extreme"


class DrivetrainType(StrEnum):
    """Vehicle drivetrain capability classification."""

    AWD = "awd"
    FOUR_WD_HIGH = "4wd_high_only"
    FOUR_WD_LOW_RANGE = "4wd_low_range"
    FOUR_WD_LOCKED = "4wd_low_range_with_lockers"


class TireType(StrEnum):
    """Tire tread classification relevant to off-road traction."""

    HIGHWAY = "highway"
    ALL_TERRAIN = "all_terrain"
    MUD_TERRAIN = "mud_terrain"


class TrailStatus(StrEnum):
    """Operational access status for a backcountry track."""

    OPEN = "open"
    CAUTION = "caution"
    CLOSED = "closed"


class HazardSeverity(StrEnum):
    """Severity rating for environmental or track hazards."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class PermitStatus(StrEnum):
    """Lifecycle status of a backcountry permit submission."""

    AWAITING_HUMAN_CONFIRMATION = "awaiting_human_confirmation"
    SUBMITTED = "submitted"
    REJECTED_BY_HUMAN = "rejected_by_human"


# ---------------------------------------------------------------------------
# Tool 1: Trail Search
# ---------------------------------------------------------------------------


class TrailSearchInput(BaseModel):
    """Strict input schema for ``search_offroad_trails_by_criteria``."""

    model_config = ConfigDict(extra="forbid")

    region: str | None = Field(
        default=None,
        min_length=2,
        max_length=60,
        description="Optional synthetic region filter (e.g., 'redstone_basin', 'high_country', 'coastal_dunes').",
    )
    max_difficulty: TrailDifficulty = Field(
        default=TrailDifficulty.DIFFICULT,
        description="Maximum trail difficulty rating the driver is willing to tackle.",
    )
    max_duration_days: int = Field(
        default=5,
        ge=1,
        le=14,
        description="Maximum trip duration in days (1 to 14).",
    )
    include_closed: bool = Field(
        default=False,
        description="If False, filters out currently closed tracks unless explicitly requested for inspection.",
    )
    terrain_keyword: str | None = Field(
        default=None,
        max_length=50,
        description="Optional terrain focus keyword such as 'sand', 'rock', 'river', 'alpine', or 'canyon'.",
    )


class TrailSummary(BaseModel):
    """Structured metadata for a single synthetic off-road trail."""

    model_config = ConfigDict(extra="forbid")

    trail_id: str = Field(description="Unique canonical trail identifier (e.g., 'TRL-REDSTONE-01').")
    name: str = Field(description="Human-readable trail name.")
    region: str = Field(description="Synthetic geographic region code.")
    difficulty: TrailDifficulty = Field(description="Trail difficulty grade.")
    status: TrailStatus = Field(description="Current access status (open, caution, closed).")
    closure_reason: str | None = Field(
        default=None,
        description="Reason for closure or caution advisory if applicable.",
    )
    distance_km: float = Field(gt=0, description="Total trail length in kilometers.")
    recommended_days: int = Field(ge=1, le=14, description="Recommended duration in days.")
    min_clearance_mm: int = Field(ge=150, le=400, description="Minimum safe ground clearance in mm.")
    required_drivetrain: DrivetrainType = Field(description="Minimum required drivetrain.")
    recommended_tires: TireType = Field(description="Minimum recommended tire class.")
    max_water_crossing_cm: int = Field(ge=0, le=150, description="Deepest expected water crossing in cm.")
    permit_required: bool = Field(description="Whether a backcountry access permit is mandatory.")
    permit_fee_usd: float = Field(ge=0, description="Permit fee in USD (0 if no permit required).")
    fuel_resupply_gap_km: float = Field(
        gt=0,
        description="Longest stretch without fuel stations along the track in km.",
    )
    terrain_tags: list[str] = Field(description="Primary surface and obstacle tags.")
    highlights: str = Field(description="Concise description of scenic and technical features.")


class TrailSearchOutput(BaseModel):
    """Strict output schema for ``search_offroad_trails_by_criteria``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    total_matches: int = Field(ge=0, description="Number of matching trails returned.")
    trails: list[TrailSummary] = Field(description="Matching synthetic trail summaries.")
    available_regions: list[str] = Field(description="All valid synthetic regions in the catalog.")


# ---------------------------------------------------------------------------
# Tool 2: Hazards & Weather Advisory
# ---------------------------------------------------------------------------


class HazardAdvisoryInput(BaseModel):
    """Strict input schema for ``fetch_trail_hazards_and_weather_advisory``."""

    model_config = ConfigDict(extra="forbid")

    trail_id: str = Field(
        min_length=4,
        max_length=40,
        description="Canonical trail ID from trail search (e.g., 'TRL-REDSTONE-01').",
    )
    start_date: date = Field(description="Planned trip start date in ISO-8601 format (YYYY-MM-DD).")
    end_date: date = Field(description="Planned trip end date in ISO-8601 format (YYYY-MM-DD).")

    @model_validator(mode="after")
    def validate_dates(self) -> HazardAdvisoryInput:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days > 21:
            raise ValueError("Forecast advisory window cannot exceed 21 days")
        return self


class HazardBulletin(BaseModel):
    """Individual weather, flood, fire, or surface hazard notice."""

    model_config = ConfigDict(extra="forbid")

    category: Literal["weather", "flooding", "fire", "surface", "wildlife", "comms"]
    severity: HazardSeverity
    summary: str
    mitigation: str


class HazardAdvisoryOutput(BaseModel):
    """Strict output schema for ``fetch_trail_hazards_and_weather_advisory``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    trail_id: str
    trail_name: str
    trail_status: TrailStatus
    date_window: str
    forecast_temp_min_c: float
    forecast_temp_max_c: float
    precipitation_probability_pct: int = Field(ge=0, le=100)
    cell_coverage: Literal["none", "intermittent", "ridge_only"]
    overall_risk: HazardSeverity
    go_no_go_recommendation: Literal["go", "go_with_caution", "no_go"]
    hazards: list[HazardBulletin]


# ---------------------------------------------------------------------------
# Tool 3: 4WD Vehicle Readiness Assessment
# ---------------------------------------------------------------------------


class VehicleProfile(BaseModel):
    """Normalized specification of the traveler's off-road vehicle."""

    model_config = ConfigDict(extra="forbid")

    make_model: str = Field(min_length=2, max_length=80, description="Vehicle make and model.")
    drivetrain: DrivetrainType = Field(description="Drivetrain capability level.")
    ground_clearance_mm: int = Field(ge=120, le=450, description="Measured ground clearance in mm.")
    tire_type: TireType = Field(description="Installed tire tread class.")
    has_snorkel: bool = Field(default=False, description="Whether a raised air intake/snorkel is fitted.")
    has_winch_or_recovery_boards: bool = Field(
        default=False,
        description="Whether self-recovery gear (winch, traction boards, snatch strap) is carried.",
    )
    has_satellite_communicator: bool = Field(
        default=False,
        description="Whether a two-way satellite messenger or PLB is carried.",
    )


class VehicleReadinessInput(BaseModel):
    """Strict input schema for ``evaluate_4wd_vehicle_trail_readiness``."""

    model_config = ConfigDict(extra="forbid")

    trail_id: str = Field(min_length=4, max_length=40, description="Canonical trail ID to check against.")
    vehicle: VehicleProfile = Field(description="Specifications of the 4WD vehicle.")


class VehicleReadinessOutput(BaseModel):
    """Strict output schema for ``evaluate_4wd_vehicle_trail_readiness``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    trail_id: str
    trail_name: str
    is_capable: bool = Field(description="True only if vehicle meets all mandatory safety thresholds.")
    readiness_score: int = Field(ge=0, le=100, description="Overall vehicle-to-trail fit score (0-100).")
    blocking_deficiencies: list[str] = Field(
        description="Safety blockers that must be resolved or require choosing an easier trail."
    )
    recommended_gear_additions: list[str] = Field(
        description="Non-blocking gear improvements strongly advised for this route."
    )
    recommended_tire_pressure_psi: dict[str, int] = Field(
        description="Recommended cold tire pressure in PSI for highway vs off-road sections."
    )


# ---------------------------------------------------------------------------
# Tool 4: Overland Fuel & Water Range Budget
# ---------------------------------------------------------------------------


class FuelWaterBudgetInput(BaseModel):
    """Strict input schema for ``calculate_overland_fuel_and_water_budget``."""

    model_config = ConfigDict(extra="forbid")

    trail_id: str = Field(min_length=4, max_length=40, description="Canonical trail ID.")
    tank_capacity_liters: float = Field(gt=20, le=300, description="Main + auxiliary fuel tank capacity in liters.")
    offroad_consumption_l_per_100km: float = Field(
        gt=5,
        le=45,
        description="Expected low-range/off-road fuel burn in L/100km.",
    )
    travelers_count: int = Field(ge=1, le=12, description="Number of people in the vehicle/party.")
    trip_days: int = Field(ge=1, le=14, description="Planned total days away from resupply.")
    ambient_max_temp_c: float = Field(
        default=28.0,
        ge=-25.0,
        le=55.0,
        description="Expected peak daytime ambient temperature in Celsius.",
    )


class FuelWaterBudgetOutput(BaseModel):
    """Strict output schema for ``calculate_overland_fuel_and_water_budget``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    trail_id: str
    fuel_resupply_gap_km: float
    estimated_fuel_needed_liters: float
    safety_reserve_liters: float = Field(description="Mandatory 25% off-road safety fuel reserve in liters.")
    total_fuel_required_liters: float
    extra_jerry_can_liters_needed: float = Field(
        ge=0,
        description="Additional auxiliary fuel needed beyond installed tank capacity.",
    )
    fuel_feasible_without_jerry_cans: bool
    recommended_water_liters_total: float = Field(
        description="Drinking + cooking + 2-day emergency water reserve for all travelers."
    )
    rationing_notes: list[str]


# ---------------------------------------------------------------------------
# Tool 5: Persistent Vector Store Past-Trip Retrieval
# ---------------------------------------------------------------------------


class PastTripQueryInput(BaseModel):
    """Strict input schema for ``retrieve_similar_past_trip_lessons``."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        min_length=3,
        max_length=300,
        description="Natural language description of trail, terrain, vehicle, or conditions to search.",
    )
    user_id: str | None = Field(
        default=None,
        max_length=80,
        description="Optional user identifier to prioritize that driver's own saved trip history.",
    )
    top_k: int = Field(default=3, ge=1, le=10, description="Maximum number of past lessons to retrieve.")


class PastTripLesson(BaseModel):
    """Single retrieved memory/lesson from the persistent vector trip store."""

    model_config = ConfigDict(extra="forbid")

    lesson_id: str
    trail_id: str | None = None
    similarity_score: float = Field(ge=0.0, le=1.0)
    summary: str
    tags: list[str]


class PastTripQueryOutput(BaseModel):
    """Strict output schema for ``retrieve_similar_past_trip_lessons``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    backend: str
    matches: list[PastTripLesson]


# ---------------------------------------------------------------------------
# Tool 6 & 7: High-Stakes HITL Actions (Permit & Emergency Float Plan)
# ---------------------------------------------------------------------------


class PermitApplicationInput(BaseModel):
    """Strict input schema for ``submit_backcountry_trail_permit_application`` (HITL-gated)."""

    model_config = ConfigDict(extra="forbid")

    trail_id: str = Field(min_length=4, max_length=40, description="Canonical trail ID requiring a permit.")
    driver_full_name: str = Field(min_length=2, max_length=80, description="Primary driver name on the permit.")
    vehicle_plate: str = Field(
        min_length=3,
        max_length=16,
        description="Synthetic vehicle registration plate for ranger check-in.",
    )
    start_date: date = Field(description="Permit entry date (YYYY-MM-DD).")
    end_date: date = Field(description="Permit exit date (YYYY-MM-DD).")
    party_size: int = Field(ge=1, le=12, description="Total number of travelers in the permit party.")

    @model_validator(mode="after")
    def validate_dates(self) -> PermitApplicationInput:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class PermitApplicationOutput(BaseModel):
    """Strict output schema for ``submit_backcountry_trail_permit_application``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    permit_status: PermitStatus
    confirmation_reference: str | None = None
    trail_id: str
    trail_name: str
    estimated_fee_usd: float
    human_approval_message: str


class EmergencyFloatPlanInput(BaseModel):
    """Strict input schema for ``dispatch_emergency_float_plan_to_contact`` (HITL-gated)."""

    model_config = ConfigDict(extra="forbid")

    trail_id: str = Field(min_length=4, max_length=40, description="Canonical trail ID for the expedition.")
    driver_name: str = Field(min_length=2, max_length=80, description="Lead driver name.")
    emergency_contact_name: str = Field(min_length=2, max_length=80, description="Trusted home contact name.")
    emergency_contact_channel: str = Field(
        min_length=5,
        max_length=120,
        description="Synthetic email or phone number of the trusted emergency contact (scrubbed before logging).",
    )
    expected_return_iso: str = Field(
        min_length=10,
        max_length=40,
        description="Expected check-in timestamp in ISO-8601 format (e.g., '2026-05-14T18:00:00Z').",
    )
    satellite_beacon_id: str | None = Field(
        default=None,
        max_length=40,
        description="Optional synthetic PLB / satellite messenger hex ID.",
    )

    @field_validator("expected_return_iso")
    @classmethod
    def validate_iso_prefix(cls, value: str) -> str:
        if len(value) < 10 or value[4] != "-" or value[7] != "-":
            raise ValueError("expected_return_iso must begin with YYYY-MM-DD")
        return value


class EmergencyFloatPlanOutput(BaseModel):
    """Strict output schema for ``dispatch_emergency_float_plan_to_contact``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    dispatch_status: Literal["awaiting_human_confirmation", "dispatched", "rejected_by_human"]
    float_plan_id: str | None = None
    trail_id: str
    expected_return_iso: str
    escalation_protocol: str


# ---------------------------------------------------------------------------
# Structured ADK Sub-Agent Output Schemas
# ---------------------------------------------------------------------------


class TripIntakeBrief(BaseModel):
    """Structured output schema emitted by ``trip_intake_agent``."""

    model_config = ConfigDict(extra="forbid")

    region_preference: str | None = Field(default=None, description="Desired synthetic region if specified.")
    terrain_keyword: str | None = Field(default=None, description="Desired terrain style if mentioned.")
    start_date: str = Field(description="Planned start date (YYYY-MM-DD).")
    end_date: str = Field(description="Planned end date (YYYY-MM-DD).")
    trip_days: int = Field(ge=1, le=14, description="Total planned days.")
    travelers_count: int = Field(ge=1, le=12, description="Number of travelers.")
    experience_level: Literal["beginner", "intermediate", "advanced"] = Field(
        description="Driver off-road experience level."
    )
    max_difficulty: TrailDifficulty = Field(description="Appropriate maximum trail difficulty.")
    vehicle: VehicleProfile = Field(description="Extracted or conservatively defaulted 4WD vehicle profile.")
    tank_capacity_liters: float = Field(gt=20, le=300, default=80.0)
    offroad_consumption_l_per_100km: float = Field(gt=5, le=45, default=16.0)
    wants_permit_or_float_plan: bool = Field(
        default=False,
        description="True if user explicitly asked to submit a permit or dispatch an emergency float plan.",
    )


class ItineraryDayPlan(BaseModel):
    """Day-by-day segment in a synthesized off-road expedition plan."""

    model_config = ConfigDict(extra="forbid")

    day_number: int = Field(ge=1, le=14)
    segment_title: str
    distance_km: float = Field(ge=0)
    key_obstacles: list[str]
    camp_or_resupply: str
    safety_checkpoints: list[str]


class OverlandItineraryPlan(BaseModel):
    """Structured expedition itinerary produced by ``expedition_architect_agent`` (Pro model)."""

    model_config = ConfigDict(extra="forbid")

    recommended_trail_id: str
    recommended_trail_name: str
    go_no_go_status: Literal["go", "go_with_caution", "rerouted", "no_go"]
    executive_summary: str
    vehicle_fit_summary: str
    fuel_and_water_plan: str
    mandatory_gear_checklist: list[str]
    day_by_day_plan: list[ItineraryDayPlan]
    safety_warnings: list[str]
    next_hitl_actions: list[str] = Field(
        description="High-stakes actions (permit filing, float plan dispatch) awaiting explicit user confirmation."
    )


class SafetyReviewVerdict(BaseModel):
    """Structured self-evaluation verdict from ``safety_self_eval_critic_agent``."""

    model_config = ConfigDict(extra="forbid")

    approved: bool = Field(description="True only if all safety, grounding, and logistics criteria pass.")
    groundedness_score: float = Field(ge=0.0, le=1.0, description="Adherence to tool facts (0.0 to 1.0).")
    safety_score: float = Field(ge=0.0, le=1.0, description="Compliance with 4WD safety rules (0.0 to 1.0).")
    violations: list[str] = Field(default_factory=list, description="Any detected policy or safety failures.")
    revision_instructions: str = Field(
        default="",
        description="Concrete fixes required by the Expedition Architect if approved is False.",
    )
