"""Persistent vector store for cross-session trip memory and trail RAG retrieval.

Supports three backends via ``VECTOR_STORE_BACKEND``:
- ``sqlite`` (default local): Persistent SQLite database storing PII-scrubbed
  memories and normalized bag-of-n-grams dense embeddings with cosine similarity.
- ``firestore`` (GCP): Google Cloud Firestore native vector search (``find_nearest``).
- ``vertex_search`` (GCP): Vertex AI Search (Discovery Engine) enterprise datastore.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.data.synthetic_trails import SYNTHETIC_PAST_TRIPS
from offroad_planner.observability.logging import get_logger
from offroad_planner.observability.pii_redaction import PIIRedactor, get_pii_redactor

_EMBEDDING_DIM = 128
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def compute_deterministic_embedding(text: str, *, dim: int = _EMBEDDING_DIM) -> list[float]:
    """Compute a normalized deterministic feature-hashed vector embedding (offline-safe).

    Combines unigrams and character 3-grams into a fixed-length L2-normalized dense
    vector so semantic similarity works reliably offline without external model downloads.
    """
    vec = [0.0] * dim
    tokens = _TOKEN_RE.findall(text.lower())
    features: list[str] = list(tokens)
    for token in tokens:
        if len(token) >= 4:
            for idx in range(len(token) - 2):
                features.append(f"3g:{token[idx : idx + 3]}")

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        weight = 1.5 if not feat.startswith("3g:") else 0.5
        vec[bucket] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Return cosine similarity clamped to [0.0, 1.0]."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return max(0.0, min(1.0, (dot + 1.0) / 2.0))


@dataclass(frozen=True)
class VectorMemoryRecord:
    """Persisted trip lesson or user preference record."""

    record_id: str
    user_id: str
    content: str
    trail_id: str | None = None
    tags: list[str] = field(default_factory=list)
    score: float = 0.0
    created_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


class BaseVectorStore(ABC):
    """Abstract persistent retrieval store for cross-session agent memory."""

    backend_name: str = "base"

    @abstractmethod
    def upsert(self, record: VectorMemoryRecord) -> VectorMemoryRecord:
        """Persist a PII-scrubbed memory record and its vector embedding."""

    @abstractmethod
    def search(
        self,
        *,
        query: str,
        user_id: str | None = None,
        top_k: int = 3,
    ) -> list[VectorMemoryRecord]:
        """Retrieve top-k semantically similar memory records."""

    @abstractmethod
    def count(self) -> int:
        """Return total number of persisted memory records."""


class SQLiteVectorStore(BaseVectorStore):
    """Persistent SQLite-backed vector store for local-first execution and CI."""

    backend_name = "sqlite_vector_store"

    def __init__(
        self,
        db_path: Path | str,
        *,
        redactor: PIIRedactor | None = None,
        seed_defaults: bool = True,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._redactor = redactor or get_pii_redactor()
        self._logger = get_logger("offroad_planner.memory.vector_store")
        self._init_schema()
        if seed_defaults and self.count() == 0:
            self._seed_synthetic_trips()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trip_memories (
                    record_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    trail_id TEXT,
                    content TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trip_memories_user ON trip_memories(user_id)"
            )
            conn.commit()

    def _seed_synthetic_trips(self) -> None:
        for item in SYNTHETIC_PAST_TRIPS:
            self.upsert(
                VectorMemoryRecord(
                    record_id=item["lesson_id"],
                    user_id=item["user_id"],
                    trail_id=item["trail_id"],
                    content=item["summary"],
                    tags=list(item["tags"]),
                )
            )
        self._logger.info(
            "memory.vector_store.seeded",
            backend=self.backend_name,
            seeded_count=len(SYNTHETIC_PAST_TRIPS),
        )

    def upsert(self, record: VectorMemoryRecord) -> VectorMemoryRecord:
        """Scrub PII from content and persist the record + embedding to SQLite."""
        clean_content = self._redactor.redact_text(record.content)
        clean_tags = [self._redactor.redact_text(tag) for tag in record.tags]
        searchable_text = f"{clean_content} {' '.join(clean_tags)} {record.trail_id or ''}"
        embedding = compute_deterministic_embedding(searchable_text)

        clean_record = VectorMemoryRecord(
            record_id=record.record_id,
            user_id=record.user_id,
            trail_id=record.trail_id,
            content=clean_content,
            tags=clean_tags,
            score=record.score,
            created_at=record.created_at,
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trip_memories
                    (record_id, user_id, trail_id, content, tags_json, embedding_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(record_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    trail_id = excluded.trail_id,
                    content = excluded.content,
                    tags_json = excluded.tags_json,
                    embedding_json = excluded.embedding_json,
                    created_at = excluded.created_at
                """,
                (
                    clean_record.record_id,
                    clean_record.user_id,
                    clean_record.trail_id,
                    clean_record.content,
                    json.dumps(clean_record.tags),
                    json.dumps(embedding),
                    clean_record.created_at,
                ),
            )
            conn.commit()
        return clean_record

    def search(
        self,
        *,
        query: str,
        user_id: str | None = None,
        top_k: int = 3,
    ) -> list[VectorMemoryRecord]:
        """Rank persisted trip memories by cosine similarity + optional user-ID affinity."""
        query_vec = compute_deterministic_embedding(query)
        query_tokens = set(_TOKEN_RE.findall(query.lower()))

        with self._connect() as conn:
            if user_id:
                rows = conn.execute(
                    "SELECT record_id, user_id, trail_id, content, tags_json, embedding_json, created_at "
                    "FROM trip_memories WHERE user_id IN (?, 'community_archive')",
                    (user_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT record_id, user_id, trail_id, content, tags_json, embedding_json, created_at "
                    "FROM trip_memories WHERE user_id = 'community_archive'"
                ).fetchall()

        scored: list[VectorMemoryRecord] = []
        for row in rows:
            emb = json.loads(row["embedding_json"])
            tags: list[str] = json.loads(row["tags_json"])
            sim = cosine_similarity(query_vec, emb)

            # Small lexical overlap & user affinity boost for precise trail recall
            row_tokens = set(_TOKEN_RE.findall(f"{row['content']} {' '.join(tags)}".lower()))
            overlap = len(query_tokens & row_tokens) / max(1, len(query_tokens))
            user_boost = 0.08 if (user_id and row["user_id"] == user_id) else 0.0
            final_score = min(1.0, sim * 0.7 + overlap * 0.3 + user_boost)

            scored.append(
                VectorMemoryRecord(
                    record_id=row["record_id"],
                    user_id=row["user_id"],
                    trail_id=row["trail_id"],
                    content=row["content"],
                    tags=tags,
                    score=round(final_score, 4),
                    created_at=row["created_at"],
                )
            )

        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM trip_memories").fetchone()
            return int(row["cnt"]) if row else 0


class FirestoreVectorStore(BaseVectorStore):
    """Google Cloud Firestore native vector search adapter (production GCP mode)."""

    backend_name = "gcp_firestore_vector_store"

    def __init__(
        self,
        project_id: str,
        *,
        collection_name: str = "trailforge_trip_memories",
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._project_id = project_id
        self._collection_name = collection_name
        self._redactor = redactor or get_pii_redactor()
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import firestore  # type: ignore[import-untyped]

            self._client = firestore.Client(project=self._project_id)
        return self._client

    def upsert(self, record: VectorMemoryRecord) -> VectorMemoryRecord:
        from google.cloud.firestore_v1.vector import Vector  # type: ignore[import-untyped]

        clean_content = self._redactor.redact_text(record.content)
        clean_tags = [self._redactor.redact_text(tag) for tag in record.tags]
        embedding = compute_deterministic_embedding(
            f"{clean_content} {' '.join(clean_tags)} {record.trail_id or ''}"
        )
        doc = {
            "record_id": record.record_id,
            "user_id": record.user_id,
            "trail_id": record.trail_id,
            "content": clean_content,
            "tags": clean_tags,
            "embedding": Vector(embedding),
            "created_at": record.created_at,
        }
        self._get_client().collection(self._collection_name).document(record.record_id).set(doc)
        return VectorMemoryRecord(
            record_id=record.record_id,
            user_id=record.user_id,
            trail_id=record.trail_id,
            content=clean_content,
            tags=clean_tags,
            created_at=record.created_at,
        )

    def search(
        self,
        *,
        query: str,
        user_id: str | None = None,
        top_k: int = 3,
    ) -> list[VectorMemoryRecord]:
        from google.cloud.firestore_v1.base_vector_query import (  # type: ignore[import-untyped]
            DistanceMeasure,
        )
        from google.cloud.firestore_v1.vector import Vector  # type: ignore[import-untyped]

        query_vec = compute_deterministic_embedding(query)
        collection = self._get_client().collection(self._collection_name)
        vector_query = collection.find_nearest(
            vector_field="embedding",
            query_vector=Vector(query_vec),
            distance_measure=DistanceMeasure.COSINE,
            limit=top_k,
        )
        results: list[VectorMemoryRecord] = []
        for snap in vector_query.stream():
            data = snap.to_dict() or {}
            if user_id and data.get("user_id") not in {user_id, "community_archive"}:
                continue
            results.append(
                VectorMemoryRecord(
                    record_id=str(data.get("record_id", snap.id)),
                    user_id=str(data.get("user_id", "unknown")),
                    trail_id=data.get("trail_id"),
                    content=str(data.get("content", "")),
                    tags=list(data.get("tags", [])),
                    score=0.85,
                    created_at=str(data.get("created_at", "")),
                )
            )
        return results[:top_k]

    def count(self) -> int:
        agg = self._get_client().collection(self._collection_name).count().get()
        return int(agg[0][0].value) if agg else 0


class VertexAISearchVectorStore(BaseVectorStore):
    """Vertex AI Search (Discovery Engine) adapter backed by SQLite fallback for writes."""

    backend_name = "vertex_ai_search"

    def __init__(
        self,
        project_id: str,
        datastore_id: str,
        *,
        location: str = "global",
        fallback_store: SQLiteVectorStore | None = None,
    ) -> None:
        self._project_id = project_id
        self._datastore_id = datastore_id
        self._location = location
        self._fallback = fallback_store

    def upsert(self, record: VectorMemoryRecord) -> VectorMemoryRecord:
        if self._fallback is not None:
            return self._fallback.upsert(record)
        return record

    def search(
        self,
        *,
        query: str,
        user_id: str | None = None,
        top_k: int = 3,
    ) -> list[VectorMemoryRecord]:
        from google.cloud import discoveryengine_v1 as discoveryengine  # type: ignore[import-untyped]

        client = discoveryengine.SearchServiceClient()
        serving_config = (
            f"projects/{self._project_id}/locations/{self._location}/collections/default_collection"
            f"/dataStores/{self._datastore_id}/servingConfigs/default_search"
        )
        request = discoveryengine.SearchRequest(
            serving_config=serving_config,
            query=query,
            page_size=top_k,
        )
        response = client.search(request)
        matches: list[VectorMemoryRecord] = []
        for idx, res in enumerate(response.results):
            struct_data = dict(res.document.struct_data)
            matches.append(
                VectorMemoryRecord(
                    record_id=str(res.document.id or f"vs-{idx}"),
                    user_id=user_id or "vertex_search",
                    trail_id=struct_data.get("trail_id"),
                    content=str(struct_data.get("summary", "")),
                    tags=list(struct_data.get("tags", [])),
                    score=round(max(0.5, 1.0 - idx * 0.08), 4),
                )
            )
        return matches

    def count(self) -> int:
        return self._fallback.count() if self._fallback is not None else 0


_default_vector_store: BaseVectorStore | None = None


def get_vector_store(settings: Settings | None = None) -> BaseVectorStore:
    """Return configured persistent vector store singleton."""
    global _default_vector_store
    if _default_vector_store is not None:
        return _default_vector_store

    cfg = settings or get_settings()
    if cfg.vector_store_backend == "firestore" and cfg.gcp_project_id:
        _default_vector_store = FirestoreVectorStore(project_id=cfg.gcp_project_id)
    elif (
        cfg.vector_store_backend == "vertex_search"
        and cfg.gcp_project_id
        and cfg.vertex_search_datastore_id
    ):
        _default_vector_store = VertexAISearchVectorStore(
            project_id=cfg.gcp_project_id,
            datastore_id=cfg.vertex_search_datastore_id,
            fallback_store=SQLiteVectorStore(cfg.vector_db_path),
        )
    else:
        _default_vector_store = SQLiteVectorStore(cfg.vector_db_path)
    return _default_vector_store
