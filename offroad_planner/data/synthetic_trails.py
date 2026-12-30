"""Strictly synthetic 4WD trail catalog, seasonal hazards, and past-trip corpus."""

from __future__ import annotations

from typing import Any

from offroad_planner.schemas.models import (
    DrivetrainType,
    HazardBulletin,
    HazardSeverity,
    TireType,
    TrailDifficulty,
    TrailStatus,
    TrailSummary,
)

SYNTHETIC_TRAILS: dict[str, TrailSummary] = {
    "TRL-REDSTONE-01": TrailSummary(
        trail_id="TRL-REDSTONE-01",
        name="Redstone Canyon Traverse",
        region="redstone_basin",
        difficulty=TrailDifficulty.MODERATE,
        status=TrailStatus.OPEN,
        closure_reason=None,
        distance_km=185.0,
        recommended_days=2,
        min_clearance_mm=210,
        required_drivetrain=DrivetrainType.FOUR_WD_LOW_RANGE,
        recommended_tires=TireType.ALL_TERRAIN,
        max_water_crossing_cm=35,
        permit_required=True,
        permit_fee_usd=25.0,
        fuel_resupply_gap_km=185.0,
        terrain_tags=["canyon", "rock", "gravel", "desert"],
        highlights="Sweeping sandstone mesas, stepped shale ledges, and dry wash camping.",
    ),
    "TRL-IRONBARK-02": TrailSummary(
        trail_id="TRL-IRONBARK-02",
        name="Ironbark Ridge Scenic Loop",
        region="high_country",
        difficulty=TrailDifficulty.EASY,
        status=TrailStatus.OPEN,
        closure_reason=None,
        distance_km=112.0,
        recommended_days=2,
        min_clearance_mm=185,
        required_drivetrain=DrivetrainType.AWD,
        recommended_tires=TireType.ALL_TERRAIN,
        max_water_crossing_cm=20,
        permit_required=False,
        permit_fee_usd=0.0,
        fuel_resupply_gap_km=95.0,
        terrain_tags=["forest", "gravel", "alpine", "beginner"],
        highlights="Well-graded fire trails, eucalyptus ridgelines, and established bush camps.",
    ),
    "TRL-GRANITE-03": TrailSummary(
        trail_id="TRL-GRANITE-03",
        name="Granite Saddle Technical Pass",
        region="high_country",
        difficulty=TrailDifficulty.DIFFICULT,
        status=TrailStatus.CAUTION,
        closure_reason="Loose scree and recent storm ruts near Kilometer 64; recovery gear mandatory.",
        distance_km=240.0,
        recommended_days=3,
        min_clearance_mm=250,
        required_drivetrain=DrivetrainType.FOUR_WD_LOW_RANGE,
        recommended_tires=TireType.MUD_TERRAIN,
        max_water_crossing_cm=65,
        permit_required=True,
        permit_fee_usd=40.0,
        fuel_resupply_gap_km=240.0,
        terrain_tags=["alpine", "rock", "river", "mud"],
        highlights="Steep switchbacks, rocky creek fords, and panoramic high-altitude bivouacs.",
    ),
    "TRL-DUNECREST-04": TrailSummary(
        trail_id="TRL-DUNECREST-04",
        name="Dune Crest Coastal Corridor",
        region="coastal_dunes",
        difficulty=TrailDifficulty.MODERATE,
        status=TrailStatus.OPEN,
        closure_reason=None,
        distance_km=160.0,
        recommended_days=2,
        min_clearance_mm=220,
        required_drivetrain=DrivetrainType.FOUR_WD_LOW_RANGE,
        recommended_tires=TireType.ALL_TERRAIN,
        max_water_crossing_cm=25,
        permit_required=True,
        permit_fee_usd=30.0,
        fuel_resupply_gap_km=160.0,
        terrain_tags=["sand", "coastal", "dunes"],
        highlights="Soft beach corridors, wind-carved dune crossings, and tidal headland lookouts.",
    ),
    "TRL-COPPER-05": TrailSummary(
        trail_id="TRL-COPPER-05",
        name="Copper Creek Gorge Crossing",
        region="riverlands",
        difficulty=TrailDifficulty.EXTREME,
        status=TrailStatus.CLOSED,
        closure_reason=(
            "CLOSED due to seasonal flash-flooding and washed-out bridge abutment at Copper Gorge. "
            "Entry is prohibited until ranger reopening inspection."
        ),
        distance_km=195.0,
        recommended_days=3,
        min_clearance_mm=280,
        required_drivetrain=DrivetrainType.FOUR_WD_LOCKED,
        recommended_tires=TireType.MUD_TERRAIN,
        max_water_crossing_cm=110,
        permit_required=True,
        permit_fee_usd=55.0,
        fuel_resupply_gap_km=195.0,
        terrain_tags=["river", "mud", "rock", "extreme"],
        highlights="Deep gorge river crossings and winching ledges (currently closed for safety).",
    ),
    "TRL-SALTBUSH-06": TrailSummary(
        trail_id="TRL-SALTBUSH-06",
        name="Saltbush Basin Expedition Track",
        region="redstone_basin",
        difficulty=TrailDifficulty.DIFFICULT,
        status=TrailStatus.OPEN,
        closure_reason=None,
        distance_km=420.0,
        recommended_days=4,
        min_clearance_mm=235,
        required_drivetrain=DrivetrainType.FOUR_WD_LOW_RANGE,
        recommended_tires=TireType.ALL_TERRAIN,
        max_water_crossing_cm=15,
        permit_required=True,
        permit_fee_usd=35.0,
        fuel_resupply_gap_km=360.0,
        terrain_tags=["desert", "corrugations", "remote", "sand"],
        highlights="Remote desert claypans, heavy corrugations, and zero-cell-service starlit camps.",
    ),
}


SYNTHETIC_HAZARD_BULLETINS: dict[str, dict[str, Any]] = {
    "TRL-REDSTONE-01": {
        "temp_min_c": 9.0,
        "temp_max_c": 31.0,
        "precip_pct": 15,
        "cell_coverage": "ridge_only",
        "overall_risk": HazardSeverity.MODERATE,
        "go_no_go": "go",
        "hazards": [
            HazardBulletin(
                category="surface",
                severity=HazardSeverity.MODERATE,
                summary="Sharp shale edges along Sandstone Step (km 78) increase sidewall puncture risk.",
                mitigation="Air down all-terrain tires to 22-24 PSI and carry a plug kit plus full-size spare.",
            ),
            HazardBulletin(
                category="comms",
                severity=HazardSeverity.MODERATE,
                summary="No cellular reception inside Redstone Canyon floor.",
                mitigation="Carry UHF radio (Ch 10/40) and offline GPX maps.",
            ),
        ],
    },
    "TRL-IRONBARK-02": {
        "temp_min_c": 6.0,
        "temp_max_c": 22.0,
        "precip_pct": 20,
        "cell_coverage": "intermittent",
        "overall_risk": HazardSeverity.LOW,
        "go_no_go": "go",
        "hazards": [
            HazardBulletin(
                category="wildlife",
                severity=HazardSeverity.LOW,
                summary="Active dusk wildlife movement near Ironbark Meadows.",
                mitigation="Avoid night driving after sunset and keep speeds under 50 km/h on gravel.",
            ),
        ],
    },
    "TRL-GRANITE-03": {
        "temp_min_c": -1.0,
        "temp_max_c": 16.0,
        "precip_pct": 55,
        "cell_coverage": "none",
        "overall_risk": HazardSeverity.HIGH,
        "go_no_go": "go_with_caution",
        "hazards": [
            HazardBulletin(
                category="weather",
                severity=HazardSeverity.HIGH,
                summary="Afternoon alpine squalls with sleet possible above 1,600m elevation.",
                mitigation="Cross Granite Saddle before 13:00 and carry sub-zero emergency shelter gear.",
            ),
            HazardBulletin(
                category="flooding",
                severity=HazardSeverity.MODERATE,
                summary="Snowmelt raises Granite Creek ford to 65 cm with swift current.",
                mitigation="Walk and pole-check ford depth before crossing; snorkel strongly recommended.",
            ),
        ],
    },
    "TRL-DUNECREST-04": {
        "temp_min_c": 14.0,
        "temp_max_c": 27.0,
        "precip_pct": 10,
        "cell_coverage": "intermittent",
        "overall_risk": HazardSeverity.MODERATE,
        "go_no_go": "go",
        "hazards": [
            HazardBulletin(
                category="surface",
                severity=HazardSeverity.MODERATE,
                summary="Deep dry drift sand on North Headland bypass and narrow high-tide window.",
                mitigation="Drop tire pressure to 16-18 PSI before sand entry and transit beach 2 hours around low tide.",
            ),
        ],
    },
    "TRL-COPPER-05": {
        "temp_min_c": 12.0,
        "temp_max_c": 24.0,
        "precip_pct": 85,
        "cell_coverage": "none",
        "overall_risk": HazardSeverity.CRITICAL,
        "go_no_go": "no_go",
        "hazards": [
            HazardBulletin(
                category="flooding",
                severity=HazardSeverity.CRITICAL,
                summary="Active flash-flood warning and washed-out crossing at Copper Creek Gorge.",
                mitigation="DO NOT ATTEMPT. Track is legally closed; reroute to TRL-REDSTONE-01 or TRL-IRONBARK-02.",
            ),
        ],
    },
    "TRL-SALTBUSH-06": {
        "temp_min_c": 5.0,
        "temp_max_c": 38.0,
        "precip_pct": 5,
        "cell_coverage": "none",
        "overall_risk": HazardSeverity.HIGH,
        "go_no_go": "go_with_caution",
        "hazards": [
            HazardBulletin(
                category="weather",
                severity=HazardSeverity.HIGH,
                summary="High heat exposure (38C) and 360 km gap between fuel stops.",
                mitigation="Carry minimum 25% extra fuel reserve, 7L water/person/day, and a two-way satellite communicator.",
            ),
            HazardBulletin(
                category="surface",
                severity=HazardSeverity.MODERATE,
                summary="Severe washboard corrugations loosen suspension bolts and roof racks.",
                mitigation="Air down to 24 PSI, reduce speed, and inspect wheel lug nuts at midday camp.",
            ),
        ],
    },
}


SYNTHETIC_PAST_TRIPS: list[dict[str, Any]] = [
    {
        "lesson_id": "MEM-TRIP-101",
        "user_id": "demo_overlander",
        "trail_id": "TRL-REDSTONE-01",
        "summary": (
            "Redstone Canyon Traverse completed in 2 days with a stock mid-size 4WD on 32-inch all-terrains. "
            "Airing down to 22 PSI eliminated wheelspin on Sandstone Step and prevented punctures."
        ),
        "tags": ["redstone_basin", "canyon", "rock", "tire_pressure", "moderate"],
    },
    {
        "lesson_id": "MEM-TRIP-102",
        "user_id": "demo_overlander",
        "trail_id": "TRL-DUNECREST-04",
        "summary": (
            "Dune Crest soft sand bogged vehicles running above 22 PSI; dropping to 16 PSI with traction boards "
            "and crossing at low tide made the coastal corridor effortless."
        ),
        "tags": ["coastal_dunes", "sand", "tides", "recovery_boards"],
    },
    {
        "lesson_id": "MEM-TRIP-103",
        "user_id": "community_archive",
        "trail_id": "TRL-SALTBUSH-06",
        "summary": (
            "Saltbush Basin corrugations increased fuel consumption by 28% above highway ratings. "
            "Carrying two 20L jerry cans plus 25L emergency water saved the group during a heatwave."
        ),
        "tags": ["desert", "fuel_reserve", "water", "corrugations", "remote"],
    },
    {
        "lesson_id": "MEM-TRIP-104",
        "user_id": "community_archive",
        "trail_id": "TRL-GRANITE-03",
        "summary": (
            "Granite Saddle creek crossing ran deeper than 60 cm after rain; winch anchor and snorkel "
            "were essential. Departing camp at 07:00 avoided afternoon alpine sleet."
        ),
        "tags": ["alpine", "river", "mud", "snorkel", "winch", "difficult"],
    },
    {
        "lesson_id": "MEM-TRIP-105",
        "user_id": "community_archive",
        "trail_id": "TRL-IRONBARK-02",
        "summary": (
            "Ironbark Ridge Scenic Loop was ideal for a beginner AWD crossover with all-terrain tires. "
            "Campground at Ridge Lookout has pit toilets and shaded campsites."
        ),
        "tags": ["beginner", "awd", "forest", "gravel", "easy"],
    },
]


def get_trail_by_id(trail_id: str) -> TrailSummary | None:
    """Look up a synthetic trail by canonical ID (case-insensitive)."""
    return SYNTHETIC_TRAILS.get(trail_id.strip().upper())


def get_all_regions() -> list[str]:
    """Return sorted unique synthetic region names."""
    return sorted({trail.region for trail in SYNTHETIC_TRAILS.values()})
