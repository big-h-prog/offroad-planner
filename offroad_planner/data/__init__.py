"""Strictly synthetic backcountry trail catalog and historical trip fixtures.

All locations, trail IDs, weather bulletins, and trip reports are fictional toy
data created exclusively for public demonstration and automated evaluation.
"""

from offroad_planner.data.synthetic_trails import (
    SYNTHETIC_HAZARD_BULLETINS,
    SYNTHETIC_PAST_TRIPS,
    SYNTHETIC_TRAILS,
    get_all_regions,
    get_trail_by_id,
)

__all__ = [
    "SYNTHETIC_HAZARD_BULLETINS",
    "SYNTHETIC_PAST_TRIPS",
    "SYNTHETIC_TRAILS",
    "get_all_regions",
    "get_trail_by_id",
]
