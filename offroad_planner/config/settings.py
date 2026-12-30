"""Typed application settings with zero hardcoded secrets.

All sensitive credentials use ``pydantic.SecretStr`` so they are never accidentally
emitted in logs, tracebacks, or ``repr()`` output.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized runtime settings loaded from environment or Secret Manager."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Runtime environment
    offroad_env: Literal["local", "staging", "production"] = Field(
        default="local",
        description="Deployment environment controlling local fallbacks vs GCP backends.",
    )
    use_secret_manager: bool = Field(
        default=False,
        description="When True, fetch credentials from Google Cloud Secret Manager via ADC.",
    )
    gcp_project_id: str | None = Field(
        default=None,
        description="Google Cloud project ID for Vertex AI, Secret Manager, DLP, and Cloud Trace.",
    )
    gcp_location: str = Field(
        default="us-central1",
        description="Google Cloud region for Vertex AI and Agent Engine.",
    )

    # Gemini / Vertex AI configuration
    google_api_key: SecretStr | None = Field(
        default=None,
        description="Gemini API key (local dev only; loaded from Secret Manager in production).",
    )
    google_genai_use_vertexai: bool = Field(
        default=False,
        description="Use Vertex AI endpoint via ADC instead of API-key auth.",
    )

    # Strategic model routing tiers
    fast_model: str = Field(
        default="gemini-2.5-flash",
        description="Low-latency model for intake, trail/weather lookups, and classification.",
    )
    reasoning_model: str = Field(
        default="gemini-2.5-pro",
        description="High-reasoning model for multi-day expedition synthesis and safety trade-offs.",
    )
    summarizer_model: str = Field(
        default="gemini-2.5-flash",
        description="Cost-efficient model for ADK event compaction and memory consolidation.",
    )

    # Persistent session & memory stores
    session_db_url: SecretStr = Field(
        default=SecretStr("sqlite+aiosqlite:///data/offroad_sessions.db"),
        description="Async SQLAlchemy URL for ADK DatabaseSessionService (SQLite local, Cloud SQL Postgres prod).",
    )
    vector_store_backend: Literal["sqlite", "firestore", "vertex_search"] = Field(
        default="sqlite",
        description="Persistent retrieval backend for past trip lessons and trail knowledge.",
    )
    vector_db_path: Path = Field(
        default=Path("data/offroad_vectors.db"),
        description="Filesystem path for local persistent SQLite vector store.",
    )
    memory_backend: Literal["local_async", "vertex_memory_bank"] = Field(
        default="local_async",
        description="Long-term memory backend (async local vector DB or Vertex AI Memory Bank).",
    )
    vertex_agent_engine_id: str | None = Field(
        default=None,
        description="Vertex AI Agent Engine resource ID when using VertexAiMemoryBankService.",
    )
    vertex_search_datastore_id: str | None = Field(
        default=None,
        description="Vertex AI Search datastore ID for enterprise trail-knowledge RAG.",
    )

    # Context compaction & caching
    compaction_interval_turns: int = Field(
        default=4,
        ge=1,
        le=50,
        description="Number of conversational turns between ADK history compaction cycles.",
    )
    compaction_overlap_turns: int = Field(
        default=1,
        ge=0,
        le=10,
        description="Number of recent turns retained uncompacted for continuity.",
    )
    compaction_token_threshold: int = Field(
        default=6000,
        ge=500,
        description="Token budget threshold triggering proactive history compaction.",
    )
    compaction_retention_events: int = Field(
        default=6,
        ge=2,
        description="Minimum count of most recent events preserved verbatim during compaction.",
    )
    enable_context_cache: bool = Field(
        default=True,
        description="Enable ADK ContextCacheConfig for static system instruction prefixes.",
    )
    context_cache_min_tokens: int = Field(
        default=2048,
        ge=512,
        description="Minimum prefix token size required before creating a Gemini context cache.",
    )
    context_cache_ttl_seconds: int = Field(
        default=1800,
        ge=60,
        description="Context cache time-to-live in seconds.",
    )

    # Security, guardrails, and PII redaction
    enable_cloud_dlp: bool = Field(
        default=False,
        description="Enable Google Cloud Sensitive Data Protection (Cloud DLP) PII scrubbing.",
    )
    model_armor_template_id: str | None = Field(
        default=None,
        description="Optional Google Cloud Model Armor template ID for prompt/response screening.",
    )

    # Observability & distributed tracing
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO",
        description="Structured JSON logger verbosity level.",
    )
    log_format: Literal["json", "console"] = Field(
        default="json",
        description="Output format for structlog (JSON by default for Cloud Logging).",
    )
    otel_service_name: str = Field(
        default="trailforge-offroad-planner",
        description="OpenTelemetry service.name resource attribute.",
    )
    otel_exporter_mode: Literal["none", "console", "otlp", "gcp_trace"] = Field(
        default="none",
        description="Span exporter target (gcp_trace for Cloud Trace, otlp for collectors).",
    )
    otel_exporter_otlp_endpoint: str = Field(
        default="http://localhost:4318/v1/traces",
        description="OTLP HTTP trace collector endpoint.",
    )

    # Secret Manager resource IDs (names only — never secret values)
    secret_id_gemini_api_key: str = Field(
        default="trailforge-gemini-api-key",
        description="Secret Manager secret ID storing the Gemini API key.",
    )
    secret_id_session_db_url: str = Field(
        default="trailforge-session-db-url",
        description="Secret Manager secret ID storing the Cloud SQL connection URL.",
    )
    secret_id_permit_api_token: str = Field(
        default="trailforge-permit-bureau-token",
        description="Secret Manager secret ID for backcountry permit bureau integration.",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    return Settings()
