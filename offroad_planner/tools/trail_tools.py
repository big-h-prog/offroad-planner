"""Trail discovery, hazard/weather advisory, and persistent vector-RAG retrieval tools.

Every tool enforces strict Pydantic input/output validation and returns guided
recovery instructions on errors rather than raising unhandled exceptions.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from offroad_planner.data.synthetic_trails import (
    SYNTHETIC_HAZARD_BULLETINS,
    SYNTHETIC_TRAILS,
    get_all_regions,
    get_trail_by_id,
)
from offroad_planner.schemas.errors import (
    ToolErrorCode,
    build_guided_error,
    format_validation_error,
)
from offroad_planner.schemas.models import (
    HazardAdvisoryInput,
    HazardAdvisoryOutput,
    PastTripLesson,
    PastTripQueryInput,
    PastTripQueryOutput,
    TrailDifficulty,
    TrailSearchInput,
    TrailSearchOutput,
    TrailStatus,
)

_DIFFICULTY_RANK: dict[TrailDifficulty, int] = {
    TrailDifficulty.EASY: 1,
    TrailDifficulty.MODERATE: 2,
    TrailDifficulty.DIFFICULT: 3,
    TrailDifficulty.EXTREME: 4,
}


def search_offroad_trails_by_criteria(
    region: str | None = None,
    max_difficulty: str = "difficult",
    max_duration_days: int = 5,
    include_closed: bool = False,
    terrain_keyword: str | None = None,
) -> dict[str, Any]:
    """Search the backcountry 4WD trail catalog using strict difficulty, duration, and region filters.

    Use this tool FIRST whenever a user asks for trail recommendations or supplies a
    trail name whose canonical ``trail_id`` is not yet known. By default, closed tracks
    are omitted for safety; pass ``include_closed=True`` only when verifying why a
    specific track cannot be driven.

    Args:
        region: Optional synthetic geographic region code to filter by. Valid regions
            include ``"redstone_basin"``, ``"high_country"``, ``"coastal_dunes"``, and
            ``"riverlands"``. Omit or pass ``None`` to search across all regions.
        max_difficulty: Maximum trail difficulty the driver can safely handle. Must be
            one of ``"easy"``, ``"moderate"``, ``"difficult"``, or ``"extreme"``.
        max_duration_days: Maximum recommended trip length in days, between 1 and 14.
        include_closed: Whether to include trails whose status is currently ``"closed"``.
            Defaults to ``False`` to avoid proposing impassable routes.
        terrain_keyword: Optional surface or feature keyword (e.g., ``"sand"``,
            ``"rock"``, ``"canyon"``, ``"alpine"``, ``"river"``, ``"desert"``).

    Returns:
        Schema-validated ``TrailSearchOutput`` dictionary containing matching trails
        with canonical IDs, ground-clearance minimums, drivetrain requirements, fuel
        resupply gaps, and permit fees; OR a ``ToolErrorResponse`` dictionary with
        recovery instructions if parameters are invalid or no region matches.
    """
    try:
        validated = TrailSearchInput(
            region=region.strip().lower() if isinstance(region, str) else region,
            max_difficulty=TrailDifficulty(max_difficulty.strip().lower()),
            max_duration_days=max_duration_days,
            include_closed=include_closed,
            terrain_keyword=(
                terrain_keyword.strip().lower()
                if isinstance(terrain_keyword, str) and terrain_keyword.strip()
                else None
            ),
        )
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            return format_validation_error(
                "search_offroad_trails_by_criteria",
                exc,
                valid_alternatives=[
                    f"regions={get_all_regions()}",
                    "max_difficulty in ['easy', 'moderate', 'difficult', 'extreme']",
                ],
            )
        return build_guided_error(
            error_code=ToolErrorCode.INVALID_INPUT,
            message=f"Invalid difficulty value '{max_difficulty}'.",
            recovery_instructions=(
                "Re-invoke search_offroad_trails_by_criteria using one of the four "
                "canonical difficulty grades: easy, moderate, difficult, or extreme."
            ),
            valid_alternatives=[d.value for d in TrailDifficulty],
            retryable=True,
        )

    valid_regions = get_all_regions()
    if validated.region is not None and validated.region not in valid_regions:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_NOT_FOUND,
            message=f"Region '{validated.region}' does not exist in the synthetic trail catalog.",
            recovery_instructions=(
                "Retry search_offroad_trails_by_criteria either with region=None to search all "
                "regions, or choose one of the valid region identifiers listed in valid_alternatives."
            ),
            valid_alternatives=valid_regions,
            retryable=True,
        )

    max_rank = _DIFFICULTY_RANK[validated.max_difficulty]
    matches = []
    for trail in SYNTHETIC_TRAILS.values():
        if not validated.include_closed and trail.status == TrailStatus.CLOSED:
            continue
        if validated.region and trail.region != validated.region:
            continue
        if _DIFFICULTY_RANK[trail.difficulty] > max_rank:
            continue
        if trail.recommended_days > validated.max_duration_days:
            continue
        if validated.terrain_keyword:
            searchable = " ".join(trail.terrain_tags + [trail.name.lower(), trail.highlights.lower()])
            if validated.terrain_keyword not in searchable:
                continue
        matches.append(trail)

    if not matches:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_NOT_FOUND,
            message="No open off-road trails matched all requested filters simultaneously.",
            recovery_instructions=(
                "Relax one filter (for example remove terrain_keyword, increase max_duration_days, "
                "or set region=None) and re-run search_offroad_trails_by_criteria."
            ),
            valid_alternatives=[
                f"{t.trail_id} ({t.name}, {t.difficulty.value}, {t.status.value})"
                for t in SYNTHETIC_TRAILS.values()
                if t.status != TrailStatus.CLOSED
            ],
            retryable=True,
        )

    output = TrailSearchOutput(
        total_matches=len(matches),
        trails=sorted(matches, key=lambda item: item.trail_id),
        available_regions=valid_regions,
    )
    return output.model_dump(mode="json")


def fetch_trail_hazards_and_weather_advisory(
    trail_id: str,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """Fetch live-style seasonal weather, flooding, communications, and closure advisories for a trail.

    Call this tool BEFORE finalizing any off-road itinerary so every recommendation is
    grounded in current track access status and environmental risks. If the returned
    ``go_no_go_recommendation`` is ``"no_go"`` or ``trail_status`` is ``"closed"``,
    you MUST NOT recommend driving the trail and must propose an open alternative.

    Args:
        trail_id: Canonical trail identifier returned by ``search_offroad_trails_by_criteria``
            (e.g., ``"TRL-REDSTONE-01"``).
        start_date: Planned trip departure date in strict ISO-8601 format ``YYYY-MM-DD``.
        end_date: Planned trip return date in strict ISO-8601 format ``YYYY-MM-DD``; must
            be on or after ``start_date`` and within 21 days.

    Returns:
        Schema-validated ``HazardAdvisoryOutput`` dictionary containing temperatures,
        precipitation chance, cellular coverage, hazard bulletins, and go/no-go status;
        OR a ``ToolErrorResponse`` dictionary with valid trail IDs / date format fixes.
    """
    try:
        validated = HazardAdvisoryInput(
            trail_id=trail_id.strip().upper(),
            start_date=start_date,  # type: ignore[arg-type]
            end_date=end_date,  # type: ignore[arg-type]
        )
    except ValidationError as exc:
        return format_validation_error(
            "fetch_trail_hazards_and_weather_advisory",
            exc,
            valid_alternatives=[
                "ISO-8601 date format example: start_date='2026-06-12', end_date='2026-06-14'",
                *sorted(SYNTHETIC_TRAILS.keys()),
            ],
        )

    trail = get_trail_by_id(validated.trail_id)
    if trail is None:
        return build_guided_error(
            error_code=ToolErrorCode.TRAIL_NOT_FOUND,
            message=f"Unknown trail_id '{validated.trail_id}'.",
            recovery_instructions=(
                "Call search_offroad_trails_by_criteria first to obtain a valid canonical "
                "trail_id, then re-invoke fetch_trail_hazards_and_weather_advisory."
            ),
            valid_alternatives=sorted(SYNTHETIC_TRAILS.keys()),
            retryable=True,
        )

    bulletin = SYNTHETIC_HAZARD_BULLETINS[trail.trail_id]
    output = HazardAdvisoryOutput(
        trail_id=trail.trail_id,
        trail_name=trail.name,
        trail_status=trail.status,
        date_window=f"{validated.start_date.isoformat()} to {validated.end_date.isoformat()}",
        forecast_temp_min_c=bulletin["temp_min_c"],
        forecast_temp_max_c=bulletin["temp_max_c"],
        precipitation_probability_pct=bulletin["precip_pct"],
        cell_coverage=bulletin["cell_coverage"],
        overall_risk=bulletin["overall_risk"],
        go_no_go_recommendation=bulletin["go_no_go"],
        hazards=bulletin["hazards"],
    )
    return output.model_dump(mode="json")


def retrieve_similar_past_trip_lessons(
    query: str,
    user_id: str | None = None,
    top_k: int = 3,
) -> dict[str, Any]:
    """Search the persistent vector knowledge store for past off-road trip lessons and preferences.

    Queries the configured persistent vector backend (SQLite vector index locally, or
    Firestore / Vertex AI Search in GCP) to surface historical tire pressures, camp
    warnings, fuel surprises, and prior user vehicle preferences across sessions.

    Args:
        query: Natural-language query describing the trail, region, terrain, or vehicle
            setup (e.g., ``"sand dune tire pressure coastal recovery"``).
        user_id: Optional user identifier to boost lessons previously consolidated for
            this specific traveler.
        top_k: Number of top matching lessons to return (integer between 1 and 10).

    Returns:
        Schema-validated ``PastTripQueryOutput`` dictionary containing ranked lessons
        and cosine similarity scores; OR a ``ToolErrorResponse`` dictionary on error.
    """
    try:
        validated = PastTripQueryInput(query=query, user_id=user_id, top_k=top_k)
    except ValidationError as exc:
        return format_validation_error("retrieve_similar_past_trip_lessons", exc)

    from offroad_planner.memory.vector_store import get_vector_store

    try:
        store = get_vector_store()
        raw_matches = store.search(
            query=validated.query,
            user_id=validated.user_id,
            top_k=validated.top_k,
        )
    except Exception as exc:  # noqa: BLE001
        return build_guided_error(
            error_code=ToolErrorCode.BACKEND_UNAVAILABLE,
            message=f"Persistent vector store query failed: {type(exc).__name__}.",
            recovery_instructions=(
                "Continue planning using primary trail and hazard tools, and note in the "
                "final brief that historical trip memory lookup was temporarily unavailable."
            ),
            retryable=False,
        )

    lessons = [
        PastTripLesson(
            lesson_id=item.record_id,
            trail_id=item.trail_id,
            similarity_score=round(max(0.0, min(1.0, item.score)), 4),
            summary=item.content,
            tags=item.tags,
        )
        for item in raw_matches
    ]
    output = PastTripQueryOutput(
        backend=store.backend_name,
        matches=lessons,
    )
    return output.model_dump(mode="json")
