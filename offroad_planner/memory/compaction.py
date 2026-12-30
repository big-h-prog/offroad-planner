"""History compaction and Vertex AI / Gemini context caching for bloat prevention.

Combines three complementary mechanisms:
1. Native ADK ``EventsCompactionConfig`` + ``LlmEventSummarizer`` pinned to the fast
   ``SUMMARIZER_MODEL`` (``gemini-2.5-flash``) with sliding-window & token-threshold controls.
2. Native ADK ``ContextCacheConfig`` to cache static constitutional instructions & tool schemas.
3. Deterministic ``SlidingWindowCompactor`` providing token-budget truncation and
   structured trip-state summarization testable offline without live LLM calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.observability.logging import get_logger
from offroad_planner.observability.pii_redaction import PIIRedactor, get_pii_redactor

_COMPACTION_SUMMARY_PROMPT = (
    "You are summarizing an off-road 4WD trip planning conversation to prevent context bloat.\n"
    "Preserve ONLY durable planning facts:\n"
    "- Selected or rejected trail IDs and closure alerts\n"
    "- Vehicle specs (drivetrain, clearance, tires, snorkel, recovery gear, fuel tank)\n"
    "- Trip dates, party size, and budget/water requirements\n"
    "- Pending or completed HITL permit / float plan confirmations\n"
    "NEVER preserve personal contact info, license plates, or redundant chatter.\n"
    "Conversation history:\n{conversation_history}"
)


@dataclass(frozen=True)
class ConversationTurn:
    """Single conversational turn for deterministic token-budget compaction."""

    role: str
    text: str
    turn_index: int


@dataclass(frozen=True)
class CompactedHistory:
    """Result of applying sliding-window + token-budget compaction."""

    compacted_summary: str | None
    retained_turns: list[ConversationTurn]
    original_token_estimate: int
    compacted_token_estimate: int
    turns_summarized: int
    compaction_triggered: bool


def estimate_token_count(text: str) -> int:
    """Approximate Gemini token count (~4 chars/token heuristic with minimum 1)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


class SlidingWindowCompactor:
    """Token-budget and sliding-window history compactor with PII scrubbing."""

    def __init__(
        self,
        *,
        max_tokens: int = 6000,
        retain_recent_turns: int = 4,
        redactor: PIIRedactor | None = None,
    ) -> None:
        if max_tokens < 100:
            raise ValueError("max_tokens must be at least 100")
        if retain_recent_turns < 1:
            raise ValueError("retain_recent_turns must be at least 1")
        self._max_tokens = max_tokens
        self._retain_recent_turns = retain_recent_turns
        self._redactor = redactor or get_pii_redactor()
        self._logger = get_logger("offroad_planner.memory.compaction")

    def compact(self, turns: list[ConversationTurn]) -> CompactedHistory:
        """Compact older turns when total tokens exceed ``max_tokens`` or sliding window."""
        original_tokens = sum(estimate_token_count(t.text) for t in turns)
        if original_tokens <= self._max_tokens and len(turns) <= self._retain_recent_turns * 2:
            return CompactedHistory(
                compacted_summary=None,
                retained_turns=list(turns),
                original_token_estimate=original_tokens,
                compacted_token_estimate=original_tokens,
                turns_summarized=0,
                compaction_triggered=False,
            )

        split_idx = max(0, len(turns) - self._retain_recent_turns)
        older_turns = turns[:split_idx]
        recent_turns = list(turns[split_idx:])

        # Build concise, PII-scrubbed deterministic checkpoint summary of older turns
        summary_lines = ["[COMPACTED TRIP CONTEXT SUMMARY]"]
        for turn in older_turns:
            clean = self._redactor.redact_text(turn.text).replace("\n", " ").strip()
            snippet = clean[:140] + ("..." if len(clean) > 140 else "")
            summary_lines.append(f"- Turn {turn.turn_index} ({turn.role}): {snippet}")
        summary_text = "\n".join(summary_lines)

        # Enforce hard token ceiling by trimming summary lines from the oldest end
        recent_tokens = sum(estimate_token_count(t.text) for t in recent_turns)
        budget_for_summary = max(60, self._max_tokens - recent_tokens)
        while estimate_token_count(summary_text) > budget_for_summary and len(summary_lines) > 2:
            summary_lines.pop(1)
            summary_text = "\n".join(summary_lines)

        compacted_tokens = estimate_token_count(summary_text) + recent_tokens
        self._logger.info(
            "memory.history.compacted",
            turns_summarized=len(older_turns),
            turns_retained=len(recent_turns),
            original_tokens=original_tokens,
            compacted_tokens=compacted_tokens,
        )
        return CompactedHistory(
            compacted_summary=summary_text,
            retained_turns=recent_turns,
            original_token_estimate=original_tokens,
            compacted_token_estimate=compacted_tokens,
            turns_summarized=len(older_turns),
            compaction_triggered=True,
        )


def build_adk_compaction_config(settings: Settings | None = None) -> Any:
    """Construct Google ADK ``EventsCompactionConfig`` with ``LlmEventSummarizer``."""
    cfg = settings or get_settings()
    try:
        from google.adk.apps.app import EventsCompactionConfig
        from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
        from google.adk.models import Gemini
    except ImportError:
        return None

    summarizer = LlmEventSummarizer(
        llm=Gemini(model=cfg.summarizer_model),
        prompt_template=_COMPACTION_SUMMARY_PROMPT,
    )
    kwargs: dict[str, Any] = {
        "compaction_interval": cfg.compaction_interval_turns,
        "overlap_size": cfg.compaction_overlap_turns,
        "summarizer": summarizer,
    }
    # Forward-compatible support for ADK versions exposing token_threshold / event_retention_size
    fields = getattr(EventsCompactionConfig, "model_fields", {})
    if "token_threshold" in fields:
        kwargs["token_threshold"] = cfg.compaction_token_threshold
    if "event_retention_size" in fields:
        kwargs["event_retention_size"] = cfg.compaction_retention_events
    return EventsCompactionConfig(**kwargs)


def build_context_cache_config(settings: Settings | None = None) -> Any:
    """Construct Google ADK ``ContextCacheConfig`` for static prompt prefix caching."""
    cfg = settings or get_settings()
    if not cfg.enable_context_cache:
        return None
    try:
        from google.adk.agents.context_cache_config import ContextCacheConfig
    except ImportError:
        return None
    return ContextCacheConfig(
        min_tokens=cfg.context_cache_min_tokens,
        ttl_seconds=cfg.context_cache_ttl_seconds,
    )
