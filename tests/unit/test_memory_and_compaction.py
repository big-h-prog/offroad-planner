"""Unit tests for Context & Memory: persistent vector store, compaction, and async memory."""

from __future__ import annotations

from pathlib import Path

import pytest

from offroad_planner.memory.async_memory import AsyncMemoryConsolidator, MemoryConsolidationJob
from offroad_planner.memory.compaction import ConversationTurn, SlidingWindowCompactor
from offroad_planner.memory.vector_store import SQLiteVectorStore, VectorMemoryRecord


def test_sqlite_vector_store_persists_across_restarts_and_scrubs_pii(tmp_path: Path) -> None:
    """Verify cross-session persistence to SQLite and mandatory PII scrubbing before write."""
    db_file = tmp_path / "vectors.db"
    store1 = SQLiteVectorStore(db_file, seed_defaults=True)
    initial_count = store1.count()
    assert initial_count >= 5

    store1.upsert(
        VectorMemoryRecord(
            record_id="MEM-CUSTOM-01",
            user_id="driver_42",
            trail_id="TRL-DUNECREST-04",
            content=(
                "Driver email driver42@example.com phone +1 555-234-5678 drove sand dunes "
                "at 16 PSI with traction boards and zero bogging."
            ),
            tags=["sand", "dunes", "16psi"],
        )
    )

    # Re-open a brand new store instance on the same SQLite file to verify persistence
    store2 = SQLiteVectorStore(db_file, seed_defaults=True)
    assert store2.count() == initial_count + 1
    matches = store2.search(query="sand dunes 16 PSI traction boards", user_id="driver_42", top_k=2)
    assert len(matches) >= 1
    top = matches[0]
    assert top.record_id == "MEM-CUSTOM-01"
    assert "driver42@example.com" not in top.content
    assert "555-234-5678" not in top.content
    assert "[REDACTED_EMAIL]" in top.content
    assert "[REDACTED_PHONE]" in top.content

    # Cross-user isolation: another user must not retrieve driver_42's private memory
    other_matches = store2.search(
        query="sand dunes 16 PSI traction boards",
        user_id="driver_99",
        top_k=5,
    )
    assert all(m.user_id in {"driver_99", "community_archive"} for m in other_matches)
    assert all(m.record_id != "MEM-CUSTOM-01" for m in other_matches)


def test_sliding_window_compactor_reduces_token_bloat_and_scrubs_pii() -> None:
    """Verify context compaction triggers above token budget while preserving recent turns."""
    compactor = SlidingWindowCompactor(max_tokens=180, retain_recent_turns=2)
    turns = [
        ConversationTurn(
            role="user",
            turn_index=idx,
            text=(
                f"Turn {idx}: Planning multi-day 4WD desert trip to TRL-SALTBUSH-06 "
                f"with contact user{idx}@example.com and heavy corrugations check "
                + ("extra detail " * 15)
            ),
        )
        for idx in range(1, 9)
    ]

    result = compactor.compact(turns)
    assert result.compaction_triggered is True
    assert result.turns_summarized == 6
    assert len(result.retained_turns) == 2
    assert result.retained_turns[0].turn_index == 7
    assert result.retained_turns[1].turn_index == 8
    assert result.compacted_token_estimate < result.original_token_estimate
    assert result.compacted_summary is not None
    assert "user1@example.com" not in result.compacted_summary


@pytest.mark.asyncio
async def test_async_memory_consolidator_runs_non_blocking_background_task(tmp_path: Path) -> None:
    """Verify memory consolidation runs asynchronously without blocking caller and scrubs PII."""
    store = SQLiteVectorStore(tmp_path / "async_vectors.db", seed_defaults=False)
    consolidator = AsyncMemoryConsolidator(vector_store=store)

    try:
        enqueued = consolidator.enqueue_non_blocking(
            MemoryConsolidationJob(
                user_id="overlander_async",
                session_id="sess-99",
                agent_name="offroad_coordinator",
                conversation_text=(
                    "Completed TRL-REDSTONE-01 planning with 225mm clearance and all_terrain tires. "
                    "Emergency email alert@example.org should never persist."
                ),
            )
        )
        assert enqueued is True
        await consolidator.drain(timeout_seconds=3.0)

        assert consolidator.processed_count == 1
        assert consolidator.failed_count == 0
        assert store.count() == 1

        matches = store.search(query="TRL-REDSTONE-01 clearance all_terrain", user_id="overlander_async")
        assert len(matches) == 1
        assert matches[0].trail_id == "TRL-REDSTONE-01"
        assert "alert@example.org" not in matches[0].content
        assert "[REDACTED_EMAIL]" in matches[0].content
    finally:
        await consolidator.shutdown()


@pytest.mark.asyncio
async def test_persistent_database_session_service_roundtrip(tmp_path: Path) -> None:
    """Verify ADK DatabaseSessionService persists sessions and state to SQLite across instances."""
    pytest.importorskip("google.adk")
    from offroad_planner.config.settings import Settings
    from offroad_planner.memory.session_store import (
        PersistentVectorMemoryService,
        build_session_service,
    )

    db_file = tmp_path / "sessions.db"
    settings = Settings(session_db_url=f"sqlite+aiosqlite:///{db_file}")

    svc1 = build_session_service(settings)
    created = await svc1.create_session(
        app_name="offroad_planner",
        user_id="overlander_db",
        session_id="sess-persist-1",
        state={"preferred_region": "redstone_basin"},
    )
    assert created.id == "sess-persist-1"

    # Re-instantiate service against the same SQLite DB to verify durability
    svc2 = build_session_service(settings)
    loaded = await svc2.get_session(
        app_name="offroad_planner",
        user_id="overlander_db",
        session_id="sess-persist-1",
    )
    assert loaded is not None
    assert loaded.state["preferred_region"] == "redstone_basin"

    # Verify PersistentVectorMemoryService search_memory roundtrip
    vec_store = SQLiteVectorStore(tmp_path / "mem_svc.db", seed_defaults=True)
    mem_svc = PersistentVectorMemoryService(vector_store=vec_store)
    resp = await mem_svc.search_memory(
        app_name="offroad_planner",
        user_id="demo_overlander",
        query="Redstone Canyon tire pressure",
    )
    assert len(resp.memories) >= 1

