"""Strategic Model Routing: Gemini Flash for fast/structured tasks, Pro for deep reasoning.

Combines:
1. **Static role-to-tier assignment** across ADK sub-agents (Flash for intake, tool
   lookup, filing, and history compaction; Pro for multi-day expedition synthesis and
   safety/groundedness self-evaluation).
2. **Dynamic request-time routing** via ``StrategicModelRoutingPlugin`` that inspects
   prompt complexity (multi-day desert/extreme hazards, convoy planning, long context)
   and upgrades fast agents to Pro when deep reasoning is warranted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.observability.logging import get_logger

try:
    from google.adk.plugins.base_plugin import BasePlugin
except ImportError:  # pragma: no cover

    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str) -> None:
            self.name = name


class ModelTier(StrEnum):
    """Logical model capability tiers mapped to concrete Gemini model identifiers."""

    FAST = "fast"
    REASONING = "reasoning"
    SUMMARIZER = "summarizer"


@dataclass(frozen=True)
class ModelRoutingDecision:
    """Auditable record of why a specific Gemini model was selected."""

    model_name: str
    tier: ModelTier
    rationale: str
    dynamically_upgraded: bool = False


_ROLE_DEFAULT_TIERS: dict[str, ModelTier] = {
    "offroad_coordinator": ModelTier.FAST,
    "trip_intake_agent": ModelTier.FAST,
    "trail_scout_agent": ModelTier.FAST,
    "hazard_weather_agent": ModelTier.FAST,
    "vehicle_logistics_agent": ModelTier.FAST,
    "backcountry_filing_agent": ModelTier.FAST,
    "expedition_architect_agent": ModelTier.REASONING,
    "safety_self_eval_critic_agent": ModelTier.REASONING,
    "compaction_summarizer": ModelTier.SUMMARIZER,
}

_HIGH_COMPLEXITY_RE = re.compile(
    r"(?:multi[\-\s]?day|convoy|3\+\s*days|4\s*days|5\s*days|extreme|flash[\-\s]?flood|"
    r"recovery\s+plan|trade[\-\s]?off|compare\s+routes|compare\s+trails|contingency|evacuation)",
    re.IGNORECASE,
)


class StrategicModelRouter:
    """Maps agent roles and live request complexity to optimal Gemini models."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._logger = get_logger("offroad_planner.routing")

    def resolve_tier(self, tier: ModelTier) -> str:
        """Resolve a logical ``ModelTier`` to its configured Gemini model string."""
        if tier == ModelTier.REASONING:
            return self._settings.reasoning_model
        if tier == ModelTier.SUMMARIZER:
            return self._settings.summarizer_model
        return self._settings.fast_model

    def get_model_for_role(self, agent_name: str) -> ModelRoutingDecision:
        """Return the baseline model routing decision for a named ADK sub-agent."""
        tier = _ROLE_DEFAULT_TIERS.get(agent_name, ModelTier.FAST)
        model = self.resolve_tier(tier)
        rationale = (
            "Complex multi-constraint planning/critique routed to Pro reasoning tier."
            if tier == ModelTier.REASONING
            else "Low-latency structured extraction/tool orchestration routed to Flash tier."
        )
        return ModelRoutingDecision(
            model_name=model,
            tier=tier,
            rationale=rationale,
            dynamically_upgraded=False,
        )

    def select_model_for_request(
        self,
        *,
        agent_name: str,
        prompt_text: str,
        message_count: int = 1,
    ) -> ModelRoutingDecision:
        """Dynamically route a request, upgrading to Pro when complexity thresholds trigger."""
        baseline = self.get_model_for_role(agent_name)
        if baseline.tier == ModelTier.REASONING:
            return baseline

        complexity_hits = _HIGH_COMPLEXITY_RE.findall(prompt_text or "")
        should_upgrade = (
            agent_name == "offroad_coordinator"
            and (len(complexity_hits) >= 2 or len(prompt_text) > 900 or message_count >= 12)
        )
        if should_upgrade:
            pro_model = self.resolve_tier(ModelTier.REASONING)
            return ModelRoutingDecision(
                model_name=pro_model,
                tier=ModelTier.REASONING,
                rationale=(
                    f"Dynamically upgraded '{agent_name}' from Flash to Pro due to high "
                    f"planning complexity (signals={len(complexity_hits)}, turns={message_count})."
                ),
                dynamically_upgraded=True,
            )
        return baseline


class StrategicModelRoutingPlugin(BasePlugin):
    """ADK ``BasePlugin`` applying dynamic model routing in ``before_model_callback``."""

    def __init__(
        self,
        *,
        router: StrategicModelRouter | None = None,
        name: str = "strategic_model_routing_plugin",
    ) -> None:
        super().__init__(name=name)
        self._router = router or StrategicModelRouter()
        self._logger = get_logger("offroad_planner.routing")

    @staticmethod
    def _extract_prompt_text(llm_request: Any) -> str:
        contents = getattr(llm_request, "contents", None) or []
        parts_text: list[str] = []
        for content in contents[-3:]:
            for part in getattr(content, "parts", None) or []:
                text = getattr(part, "text", None)
                if isinstance(text, str):
                    parts_text.append(text)
        return "\n".join(parts_text)

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: Any,
    ) -> Any:
        """Select and assign the optimal model tier on ``llm_request`` before generation."""
        agent_name = getattr(callback_context, "agent_name", "unknown_agent")
        contents = getattr(llm_request, "contents", None) or []
        prompt_text = self._extract_prompt_text(llm_request)

        decision = self._router.select_model_for_request(
            agent_name=agent_name,
            prompt_text=prompt_text,
            message_count=len(contents),
        )
        if hasattr(llm_request, "model"):
            llm_request.model = decision.model_name

        self._logger.info(
            "routing.model.selected",
            agent_name=agent_name,
            selected_model=decision.model_name,
            tier=decision.tier.value,
            dynamically_upgraded=decision.dynamically_upgraded,
            rationale=decision.rationale,
        )
        return None
