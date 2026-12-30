"""Non-blocking asynchronous memory consolidation pipeline.

Expensive memory extraction, PII scrubbing, deduplication, and vector-index
persistence are decoupled from the user-facing response path via an ``asyncio.Queue``
and background worker ``asyncio.Task``. This guarantees zero UI/latency blocking
while preserving cross-session user & vehicle preferences.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from offroad_planner.memory.vector_store import (
    BaseVectorStore,
    VectorMemoryRecord,
    get_vector_store,
)
from offroad_planner.observability.logging import get_logger
from offroad_planner.observability.pii_redaction import PIIRedactor, get_pii_redactor
from offroad_planner.observability.tracing import traced_span

try:
    from google.adk.plugins.base_plugin import BasePlugin
except ImportError:  # pragma: no cover

    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str) -> None:
            self.name = name


_TRAIL_ID_RE = re.compile(r"\bTRL-[A-Z]+-\d{2}\b", re.IGNORECASE)
_KEYWORD_TAGS: tuple[str, ...] = (
    "sand",
    "rock",
    "river",
    "mud",
    "alpine",
    "desert",
    "snorkel",
    "winch",
    "jerry",
    "permit",
    "beginner",
    "awd",
    "4wd",
    "all_terrain",
    "mud_terrain",
)


@dataclass(frozen=True)
class MemoryConsolidationJob:
    """Payload queued for non-blocking background memory extraction."""

    user_id: str
    session_id: str
    agent_name: str
    conversation_text: str
    enqueued_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


class AsyncMemoryConsolidator:
    """Background ``asyncio`` worker that scrubs, extracts, and persists trip memories."""

    def __init__(
        self,
        *,
        vector_store: BaseVectorStore | None = None,
        redactor: PIIRedactor | None = None,
        max_queue_size: int = 256,
    ) -> None:
        self._store = vector_store or get_vector_store()
        self._redactor = redactor or get_pii_redactor()
        self._max_queue_size = max_queue_size
        self._queue: asyncio.Queue[MemoryConsolidationJob] | None = None
        self._worker_task: asyncio.Task[None] | None = None
        self._logger = get_logger("offroad_planner.memory.async_consolidator")
        self.processed_count = 0
        self.failed_count = 0

    def _ensure_worker_started(self) -> asyncio.Queue[MemoryConsolidationJob]:
        if self._queue is None:
            self._queue = asyncio.Queue(maxsize=self._max_queue_size)
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(
                self._worker_loop(),
                name="trailforge-async-memory-worker",
            )
        return self._queue

    def enqueue_non_blocking(self, job: MemoryConsolidationJob) -> bool:
        """Schedule a memory consolidation job in the background without awaiting I/O.

        Returns:
            True if successfully queued for async processing, False if queue is saturated
            or no running event loop is active.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            self._logger.warning(
                "memory.async.no_event_loop",
                session_id=job.session_id,
            )
            return False

        queue = self._ensure_worker_started()
        try:
            queue.put_nowait(job)
            self._logger.info(
                "memory.async.enqueued",
                session_id=job.session_id,
                agent_name=job.agent_name,
                queue_depth=queue.qsize(),
            )
            return True
        except asyncio.QueueFull:
            self._logger.warning(
                "memory.async.queue_full_dropped",
                session_id=job.session_id,
            )
            return False

    def _extract_durable_record(self, job: MemoryConsolidationJob) -> VectorMemoryRecord | None:
        """Scrub PII, extract trail/vehicle facts, and produce an idempotent record."""
        scrubbed = self._redactor.redact_text(job.conversation_text).strip()
        if len(scrubbed) < 20:
            return None

        trail_match = _TRAIL_ID_RE.search(scrubbed)
        trail_id = trail_match.group(0).upper() if trail_match else None
        lower_text = scrubbed.lower()
        tags = sorted({kw for kw in _KEYWORD_TAGS if kw in lower_text}) or ["trip_note"]

        digest = hashlib.sha256(f"{job.user_id}:{scrubbed[:300]}".encode()).hexdigest()[:12]
        return VectorMemoryRecord(
            record_id=f"MEM-ASYNC-{digest}",
            user_id=job.user_id,
            trail_id=trail_id,
            content=scrubbed[:800],
            tags=tags,
        )

    async def _process_job(self, job: MemoryConsolidationJob) -> None:
        with traced_span(
            "memory.async_consolidate",
            attributes={
                "memory.session_id": job.session_id,
                "memory.agent_name": job.agent_name,
                "memory.backend": self._store.backend_name,
            },
        ) as span:
            record = self._extract_durable_record(job)
            if record is None:
                span.set_attribute("memory.skipped", True)
                return
            # Offload blocking SQLite/network I/O to worker thread to keep event loop fluid
            await asyncio.to_thread(self._store.upsert, record)
            self.processed_count += 1
            span.set_attribute("memory.record_id", record.record_id)
            self._logger.info(
                "memory.async.consolidated",
                record_id=record.record_id,
                session_id=job.session_id,
                trail_id=record.trail_id,
                tags=record.tags,
            )

    async def _worker_loop(self) -> None:
        assert self._queue is not None
        while True:
            job = await self._queue.get()
            try:
                await self._process_job(job)
            except Exception as exc:  # noqa: BLE001
                self.failed_count += 1
                self._logger.error(
                    "memory.async.failed",
                    session_id=job.session_id,
                    error_type=type(exc).__name__,
                )
            finally:
                self._queue.task_done()

    async def drain(self, timeout_seconds: float = 5.0) -> None:
        """Await completion of all currently queued background memory jobs."""
        if self._queue is None:
            return
        await asyncio.wait_for(self._queue.join(), timeout=timeout_seconds)

    async def shutdown(self) -> None:
        """Drain pending jobs and cancel the background worker cleanly."""
        if self._queue is not None:
            with contextlib.suppress(TimeoutError):
                await self.drain(timeout_seconds=3.0)
        if self._worker_task is not None and not self._worker_task.done():
            self._worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker_task
        self._worker_task = None
        self._queue = None


class AsyncMemoryPlugin(BasePlugin):
    """ADK ``BasePlugin`` triggering non-blocking memory consolidation after root turns."""

    def __init__(
        self,
        *,
        consolidator: AsyncMemoryConsolidator | None = None,
        root_agent_name: str = "offroad_coordinator",
        name: str = "async_memory_consolidation_plugin",
    ) -> None:
        super().__init__(name=name)
        self._consolidator = consolidator or get_memory_consolidator()
        self._root_agent_name = root_agent_name

    async def after_agent_callback(
        self,
        *,
        agent: Any,
        callback_context: Any,
    ) -> Any:
        """Fire-and-forget memory consolidation after the coordinator finishes a turn."""
        agent_name = getattr(agent, "name", "")
        if agent_name != self._root_agent_name:
            return None

        session = getattr(callback_context, "_invocation_context", None)
        session_obj = getattr(session, "session", None) if session else None
        user_id = str(getattr(session_obj, "user_id", "demo_overlander"))
        session_id = str(getattr(session_obj, "id", getattr(callback_context, "invocation_id", "local")))

        state = getattr(callback_context, "state", None) or {}
        summary_parts: list[str] = []
        for key in ("trip_intake_brief", "trail_scouting_notes", "final_itinerary"):
            val = state.get(key) if isinstance(state, dict) else None
            if val:
                summary_parts.append(f"{key}: {val}")

        if not summary_parts:
            return None

        self._consolidator.enqueue_non_blocking(
            MemoryConsolidationJob(
                user_id=user_id,
                session_id=session_id,
                agent_name=agent_name,
                conversation_text=" | ".join(summary_parts),
            )
        )
        return None


_default_consolidator: AsyncMemoryConsolidator | None = None


def get_memory_consolidator() -> AsyncMemoryConsolidator:
    """Return process-wide ``AsyncMemoryConsolidator`` singleton."""
    global _default_consolidator
    if _default_consolidator is None:
        _default_consolidator = AsyncMemoryConsolidator()
    return _default_consolidator
