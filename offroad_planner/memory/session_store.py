"""Persistent ADK Session & Memory Service factories (SQLite / Cloud SQL / Vertex Memory Bank)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.memory.vector_store import (
    BaseVectorStore,
    VectorMemoryRecord,
    get_vector_store,
)
from offroad_planner.observability.logging import get_logger

try:
    from google.adk.memory.base_memory_service import (
        BaseMemoryService,
        MemoryEntry,
        SearchMemoryResponse,
    )
    from google.adk.sessions import DatabaseSessionService
    from google.genai import types as genai_types
except ImportError:  # pragma: no cover
    DatabaseSessionService = None  # type: ignore[assignment,misc]
    genai_types = None  # type: ignore[assignment]

    class BaseMemoryService:  # type: ignore[no-redef]
        """Minimal fallback base class when google-adk is unavailable."""

    class MemoryEntry:  # type: ignore[no-redef]
        def __init__(self, **kwargs: Any) -> None:
            for k, v in kwargs.items():
                setattr(self, k, v)

    class SearchMemoryResponse:  # type: ignore[no-redef]
        def __init__(self, memories: list[Any]) -> None:
            self.memories = memories


def _ensure_sqlite_parent_dir(db_url: str) -> None:
    """Create parent directory for local file-based SQLite URLs."""
    for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
        if db_url.startswith(prefix):
            raw_path = db_url[len(prefix) :]
            if raw_path and raw_path != ":memory:":
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def build_session_service(settings: Settings | None = None) -> Any:
    """Create persistent ADK ``DatabaseSessionService`` (SQLite locally, Cloud SQL Postgres in GCP).

    Never silently falls back to ephemeral in-memory state when a persistent database URL
    is configured.
    """
    cfg = settings or get_settings()
    logger = get_logger("offroad_planner.memory.session_store")
    db_url = cfg.session_db_url.get_secret_value()
    _ensure_sqlite_parent_dir(db_url)

    if DatabaseSessionService is None:
        raise RuntimeError(
            "google-adk is required to instantiate DatabaseSessionService. "
            "Install dependencies via `pip install -e .` or `uv sync`."
        )

    backend_type = "cloud_sql_postgres" if "postgresql" in db_url else "sqlite"
    logger.info("memory.session_service.initialized", backend=backend_type)
    return DatabaseSessionService(db_url=db_url)


class PersistentVectorMemoryService(BaseMemoryService):
    """ADK ``BaseMemoryService`` adapter backed by our persistent SQLite/Firestore vector store."""

    def __init__(self, vector_store: BaseVectorStore | None = None) -> None:
        self._store = vector_store or get_vector_store()
        self._logger = get_logger("offroad_planner.memory.service")

    async def add_session_to_memory(self, session: Any) -> None:
        """Extract conversational events from an ADK session and persist them after PII scrubbing."""
        user_id = str(getattr(session, "user_id", "default_user"))
        session_id = str(getattr(session, "id", uuid.uuid4().hex[:8]))
        events = getattr(session, "events", None) or []

        snippets: list[str] = []
        for event in events:
            content = getattr(event, "content", None)
            parts = getattr(content, "parts", None) if content else None
            if not parts:
                continue
            for part in parts:
                text = getattr(part, "text", None)
                if isinstance(text, str) and text.strip():
                    snippets.append(text.strip())

        if not snippets:
            return

        consolidated = " | ".join(snippets[-6:])[:1000]
        record = VectorMemoryRecord(
            record_id=f"SES-{session_id[:16]}",
            user_id=user_id,
            content=consolidated,
            tags=["session_summary", "auto_consolidated"],
        )
        self._store.upsert(record)
        self._logger.info(
            "memory.session.persisted",
            backend=self._store.backend_name,
            session_id=session_id,
        )

    async def search_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
    ) -> SearchMemoryResponse:
        """Retrieve relevant persisted cross-session memories for ADK memory tools."""
        _ = app_name
        matches = self._store.search(query=query, user_id=user_id, top_k=4)
        entries: list[Any] = []
        for match in matches:
            if genai_types is not None:
                content = genai_types.Content(
                    role="user",
                    parts=[genai_types.Part(text=match.content)],
                )
            else:
                content = {"role": "user", "text": match.content}
            entries.append(
                MemoryEntry(
                    content=content,
                    author=match.user_id,
                    timestamp=match.created_at,
                )
            )
        return SearchMemoryResponse(memories=entries)


def build_memory_service(settings: Settings | None = None) -> BaseMemoryService:
    """Create either ``VertexAiMemoryBankService`` (GCP) or ``PersistentVectorMemoryService``."""
    cfg = settings or get_settings()
    logger = get_logger("offroad_planner.memory.service")

    if (
        cfg.memory_backend == "vertex_memory_bank"
        and cfg.gcp_project_id
        and cfg.vertex_agent_engine_id
    ):
        from google.adk.memory import VertexAiMemoryBankService

        logger.info(
            "memory.service.initialized",
            backend="vertex_ai_memory_bank",
            location=cfg.gcp_location,
        )
        return VertexAiMemoryBankService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=cfg.vertex_agent_engine_id,
        )

    store = get_vector_store(cfg)
    logger.info("memory.service.initialized", backend=store.backend_name)
    return PersistentVectorMemoryService(vector_store=store)
