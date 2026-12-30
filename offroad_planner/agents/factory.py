"""Google ADK multi-agent orchestration builder for TrailForge Offroad Planner.

Implements four proven ADK orchestration patterns in a cohesive graph:
1. **Coordinator Pattern** (``offroad_coordinator``): Classifies intent and delegates
   to planning pipeline or HITL-gated filing specialist.
2. **Sequential Pattern** (``trip_planning_pipeline``): Structured intake -> parallel
   scouting -> iterative plan synthesis & self-evaluation.
3. **Parallel Pattern** (``parallel_scouting_swarm``): Concurrently executes trail/RAG
   scouting, weather/hazard advisories, and vehicle/fuel/water engineering checks.
4. **Generator-Critic Loop Pattern** (``itinerary_refinement_loop``): Pairs a Gemini Pro
   Expedition Architect (strict ``OverlandItineraryPlan`` JSON schema) with a Self-Eval
   Safety Critic that escalates out of the loop only when safety & groundedness pass.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from google.adk.agents import LlmAgent, LoopAgent, ParallelAgent, SequentialAgent

from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.prompts.constitution import (
    COORDINATOR_INSTRUCTION,
    EXPEDITION_ARCHITECT_INSTRUCTION,
    FILING_SPECIALIST_INSTRUCTION,
    HAZARD_WEATHER_INSTRUCTION,
    SAFETY_CRITIC_INSTRUCTION,
    TRAIL_SCOUT_INSTRUCTION,
    TRIP_INTAKE_INSTRUCTION,
    VEHICLE_LOGISTICS_INSTRUCTION,
)
from offroad_planner.routing.model_router import StrategicModelRouter
from offroad_planner.schemas.models import OverlandItineraryPlan, TripIntakeBrief
from offroad_planner.tools.filing_tools import (
    approve_expedition_plan,
    build_float_plan_hitl_tool,
    build_permit_hitl_tool,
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


@dataclass(frozen=True)
class AgentTopology:
    """Strongly typed handle to every node in the TrailForge multi-agent graph."""

    root_agent: LlmAgent
    trip_planning_pipeline: SequentialAgent
    trip_intake_agent: LlmAgent
    parallel_scouting_swarm: ParallelAgent
    trail_scout_agent: LlmAgent
    hazard_weather_agent: LlmAgent
    vehicle_logistics_agent: LlmAgent
    itinerary_refinement_loop: LoopAgent
    expedition_architect_agent: LlmAgent
    safety_self_eval_critic_agent: LlmAgent
    backcountry_filing_agent: LlmAgent
    routing_map: dict[str, str]


def build_agent_topology(settings: Settings | None = None) -> AgentTopology:
    """Construct the complete multi-agent ADK graph with strategic Flash/Pro routing."""
    cfg = settings or get_settings()
    router = StrategicModelRouter(cfg)

    def _model(agent_name: str) -> str:
        return router.get_model_for_role(agent_name).model_name

    # Stage 1: Fast structured intake (strict output_schema, no tools)
    trip_intake_agent = LlmAgent(
        name="trip_intake_agent",
        model=_model("trip_intake_agent"),
        description="Extracts normalized trip dates, experience level, and 4WD vehicle profile.",
        instruction=TRIP_INTAKE_INSTRUCTION,
        output_schema=TripIntakeBrief,
        output_key="trip_intake_brief",
        disallow_transfer_to_parent=True,
        disallow_transfer_to_peers=True,
    )

    # Stage 2: Parallel research & engineering swarm (Flash tier)
    trail_scout_agent = LlmAgent(
        name="trail_scout_agent",
        model=_model("trail_scout_agent"),
        description="Discovers matching open 4WD trails and retrieves past-trip vector lessons.",
        instruction=TRAIL_SCOUT_INSTRUCTION,
        tools=[
            search_offroad_trails_by_criteria,
            retrieve_similar_past_trip_lessons,
        ],
        output_key="trail_scouting_notes",
    )

    hazard_weather_agent = LlmAgent(
        name="hazard_weather_agent",
        model=_model("hazard_weather_agent"),
        description="Fetches seasonal weather forecasts, flood/fire hazards, and closure status.",
        instruction=HAZARD_WEATHER_INSTRUCTION,
        tools=[
            search_offroad_trails_by_criteria,
            fetch_trail_hazards_and_weather_advisory,
        ],
        output_key="hazard_weather_notes",
    )

    vehicle_logistics_agent = LlmAgent(
        name="vehicle_logistics_agent",
        model=_model("vehicle_logistics_agent"),
        description="Audits 4WD vehicle readiness and computes fuel/water budgets with 25% reserve.",
        instruction=VEHICLE_LOGISTICS_INSTRUCTION,
        tools=[
            search_offroad_trails_by_criteria,
            evaluate_4wd_vehicle_trail_readiness,
            calculate_overland_fuel_and_water_budget,
        ],
        output_key="vehicle_logistics_notes",
    )

    parallel_scouting_swarm = ParallelAgent(
        name="parallel_scouting_swarm",
        description=(
            "Runs trail scouting, weather/hazard intelligence, and 4WD vehicle/logistics "
            "calculations concurrently to minimize end-to-end trip planning latency."
        ),
        sub_agents=[
            trail_scout_agent,
            hazard_weather_agent,
            vehicle_logistics_agent,
        ],
    )

    # Stage 3: Generator-Critic Self-Evaluation Loop (Pro reasoning tier)
    expedition_architect_agent = LlmAgent(
        name="expedition_architect_agent",
        model=_model("expedition_architect_agent"),
        description="Synthesizes parallel scouting findings into a structured OverlandItineraryPlan.",
        instruction=EXPEDITION_ARCHITECT_INSTRUCTION,
        output_schema=OverlandItineraryPlan,
        output_key="final_itinerary",
        disallow_transfer_to_parent=True,
        disallow_transfer_to_peers=True,
    )

    safety_self_eval_critic_agent = LlmAgent(
        name="safety_self_eval_critic_agent",
        model=_model("safety_self_eval_critic_agent"),
        description=(
            "Self-evaluates the drafted itinerary for groundedness, closure compliance, "
            "vehicle capability match, and safety reserves before approval."
        ),
        instruction=SAFETY_CRITIC_INSTRUCTION,
        tools=[approve_expedition_plan],
        output_key="safety_review_verdict",
    )

    itinerary_refinement_loop = LoopAgent(
        name="itinerary_refinement_loop",
        description=(
            "Iteratively synthesizes and self-evaluates the off-road expedition plan up to "
            "2 passes until groundedness and safety criteria pass >= 0.85."
        ),
        sub_agents=[
            expedition_architect_agent,
            safety_self_eval_critic_agent,
        ],
        max_iterations=2,
    )

    trip_planning_pipeline = SequentialAgent(
        name="trip_planning_pipeline",
        description=(
            "End-to-end sequential 4WD expedition planning pipeline: intake -> parallel "
            "scouting & vehicle checks -> Pro synthesis & self-evaluation loop."
        ),
        sub_agents=[
            trip_intake_agent,
            parallel_scouting_swarm,
            itinerary_refinement_loop,
        ],
    )

    # Dedicated HITL-gated filing specialist
    backcountry_filing_agent = LlmAgent(
        name="backcountry_filing_agent",
        model=_model("backcountry_filing_agent"),
        description=(
            "Handles high-stakes backcountry permit applications and emergency float plan "
            "dispatches protected by mandatory Human-in-the-Loop confirmation."
        ),
        instruction=FILING_SPECIALIST_INSTRUCTION,
        tools=[
            build_permit_hitl_tool(),
            build_float_plan_hitl_tool(),
        ],
    )

    # Root Coordinator
    root_agent = LlmAgent(
        name="offroad_coordinator",
        model=_model("offroad_coordinator"),
        description=(
            "TrailForge root concierge coordinating trail discovery, full multi-agent "
            "expedition planning, and HITL-confirmed backcountry permit/float-plan filings."
        ),
        instruction=COORDINATOR_INSTRUCTION,
        tools=[
            search_offroad_trails_by_criteria,
            retrieve_similar_past_trip_lessons,
        ],
        sub_agents=[
            trip_planning_pipeline,
            backcountry_filing_agent,
        ],
    )

    routing_map: dict[str, Any] = {
        agent.name: str(agent.model)
        for agent in (
            root_agent,
            trip_intake_agent,
            trail_scout_agent,
            hazard_weather_agent,
            vehicle_logistics_agent,
            expedition_architect_agent,
            safety_self_eval_critic_agent,
            backcountry_filing_agent,
        )
    }

    return AgentTopology(
        root_agent=root_agent,
        trip_planning_pipeline=trip_planning_pipeline,
        trip_intake_agent=trip_intake_agent,
        parallel_scouting_swarm=parallel_scouting_swarm,
        trail_scout_agent=trail_scout_agent,
        hazard_weather_agent=hazard_weather_agent,
        vehicle_logistics_agent=vehicle_logistics_agent,
        itinerary_refinement_loop=itinerary_refinement_loop,
        expedition_architect_agent=expedition_architect_agent,
        safety_self_eval_critic_agent=safety_self_eval_critic_agent,
        backcountry_filing_agent=backcountry_filing_agent,
        routing_map=routing_map,
    )


def build_root_agent(settings: Settings | None = None) -> LlmAgent:
    """Convenience builder returning the TrailForge coordinator ``root_agent``."""
    return build_agent_topology(settings).root_agent
