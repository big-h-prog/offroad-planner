"""Unit tests for Strategic Model Routing, Secret Manager injection, Constitution, and ADK topology."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from offroad_planner.config.secrets import SecretManagerProvider, SecretRetrievalError
from offroad_planner.config.settings import Settings
from offroad_planner.prompts.constitution import TRAILFORGE_CONSTITUTION
from offroad_planner.routing.model_router import (
    ModelTier,
    StrategicModelRouter,
    StrategicModelRoutingPlugin,
)


class _FakeSecretClient:
    def __init__(self, secrets: dict[str, bytes]) -> None:
        self._secrets = secrets
        self.requested_names: list[str] = []

    def access_secret_version(self, request: dict[str, str]) -> object:
        name = request["name"]
        self.requested_names.append(name)
        return SimpleNamespace(payload=SimpleNamespace(data=self._secrets[name]))


def test_strategic_model_router_assigns_flash_and_pro_tiers() -> None:
    """Verify Flash is routed to fast lookup agents and Pro to planning/self-eval agents."""
    settings = Settings(fast_model="gemini-2.5-flash", reasoning_model="gemini-2.5-pro")
    router = StrategicModelRouter(settings)

    scout = router.get_model_for_role("trail_scout_agent")
    assert scout.tier == ModelTier.FAST
    assert scout.model_name == "gemini-2.5-flash"

    architect = router.get_model_for_role("expedition_architect_agent")
    assert architect.tier == ModelTier.REASONING
    assert architect.model_name == "gemini-2.5-pro"

    critic = router.get_model_for_role("safety_self_eval_critic_agent")
    assert critic.tier == ModelTier.REASONING
    assert critic.model_name == "gemini-2.5-pro"

    # Dynamic complexity upgrade on root coordinator
    simple_req = router.select_model_for_request(
        agent_name="offroad_coordinator",
        prompt_text="List easy trails.",
        message_count=1,
    )
    assert simple_req.model_name == "gemini-2.5-flash"
    assert simple_req.dynamically_upgraded is False

    complex_req = router.select_model_for_request(
        agent_name="offroad_coordinator",
        prompt_text=(
            "Plan a multi-day convoy crossing with extreme flash-flood recovery plan "
            "and compare routes with evacuation trade-offs."
        ),
        message_count=4,
    )
    assert complex_req.model_name == "gemini-2.5-pro"
    assert complex_req.dynamically_upgraded is True


@pytest.mark.asyncio
async def test_strategic_model_routing_plugin_updates_llm_request_model() -> None:
    """Verify StrategicModelRoutingPlugin sets llm_request.model before generation."""
    plugin = StrategicModelRoutingPlugin()
    req = SimpleNamespace(
        model="placeholder",
        contents=[SimpleNamespace(parts=[SimpleNamespace(text="Quick trail check")])],
    )
    ctx = SimpleNamespace(agent_name="expedition_architect_agent")
    await plugin.before_model_callback(callback_context=ctx, llm_request=req)
    assert req.model == "gemini-2.5-pro"


def test_secret_manager_provider_fetches_and_caches_without_leaking() -> None:
    """Verify Secret Manager client integration, SecretStr masking, and TTL caching."""
    secret_name = "projects/demo-gcp-proj/secrets/trailforge-gemini-api-key/versions/latest"
    fake_client = _FakeSecretClient({secret_name: b"synthetic-secret-value-123"})
    settings = Settings(use_secret_manager=True, gcp_project_id="demo-gcp-proj")
    provider = SecretManagerProvider(settings=settings, client=fake_client, cache_ttl_seconds=60.0)

    first = provider.get_secret("trailforge-gemini-api-key", required=True)
    second = provider.get_secret("trailforge-gemini-api-key", required=True)

    assert first is not None and second is not None
    assert first.get_secret_value() == "synthetic-secret-value-123"
    assert "synthetic-secret-value-123" not in repr(first)
    # Second call served from cache
    assert len(fake_client.requested_names) == 1

    # Missing GCP project fails safely with clear error
    bad_provider = SecretManagerProvider(
        settings=Settings(use_secret_manager=True, gcp_project_id=None)
    )
    with pytest.raises(SecretRetrievalError):
        bad_provider.get_secret("trailforge-gemini-api-key", required=True)


def test_constitution_contains_required_safety_and_recovery_pillars() -> None:
    """Verify the TrailForge constitution explicitly covers persona, domain, constraints, and recovery."""
    for pillar in (
        "PERSONA & MISSION",
        "DOMAIN KNOWLEDGE",
        "NON-NEGOTIABLE SAFETY",
        "GUIDED TOOL ERROR RECOVERY",
        "Human-in-the-Loop",
        "25% off-road safety reserve",
    ):
        assert pillar in TRAILFORGE_CONSTITUTION


def test_no_hardcoded_api_keys_anywhere_in_repository() -> None:
    """Static hygiene test ensuring zero real API keys or private keys exist in the repo."""
    repo_root = Path(__file__).resolve().parents[2]
    secret_patterns = [
        re.compile(r"AIza[0-9A-Za-z\-_]{30,}"),
        re.compile(r"sk-[0-9A-Za-z]{24,}"),
        re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY"),
    ]
    findings: list[str] = []
    for path in repo_root.rglob("*"):
        if not path.is_file() or any(part in {".git", ".venv", "__pycache__"} for part in path.parts):
            continue
        if path.suffix in {".py", ".tf", ".yml", ".yaml", ".json", ".md", ".toml"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pattern in secret_patterns:
                if pattern.search(text):
                    findings.append(str(path.relative_to(repo_root)))
    assert findings == [], f"Potential hardcoded secret in: {findings}"


def test_settings_masks_session_db_url_credentials() -> None:
    """Verify session_db_url is wrapped in SecretStr so DB passwords never leak in repr()."""
    from offroad_planner.config.settings import Settings

    cfg = Settings(
        session_db_url="postgresql+asyncpg://trailuser:super-secret-pw@/offroad_sessions"  # type: ignore[arg-type]
    )
    assert "super-secret-pw" not in repr(cfg)
    assert cfg.session_db_url.get_secret_value().endswith("/offroad_sessions")


def test_adk_multi_agent_topology_wires_all_patterns() -> None:
    """Verify ADK multi-agent topology connects Coordinator, Sequential, Parallel, Loop, and App."""
    google_adk = pytest.importorskip("google.adk")
    _ = google_adk

    from google.adk.agents import LoopAgent, ParallelAgent, SequentialAgent

    from offroad_planner.agents.factory import build_agent_topology
    from offroad_planner.app import create_app

    topology = build_agent_topology()
    assert topology.root_agent.name == "offroad_coordinator"
    assert isinstance(topology.trip_planning_pipeline, SequentialAgent)
    assert isinstance(topology.parallel_scouting_swarm, ParallelAgent)
    assert isinstance(topology.itinerary_refinement_loop, LoopAgent)
    assert len(topology.parallel_scouting_swarm.sub_agents) == 3
    assert topology.routing_map["trail_scout_agent"] != topology.routing_map["expedition_architect_agent"]

    adk_app, root = create_app()
    assert adk_app.name == "offroad_planner"
    assert root.name == "offroad_coordinator"
    assert adk_app.events_compaction_config is not None
    assert adk_app.context_cache_config is not None
    assert len(adk_app.plugins) >= 4

    # Verify standard ADK discovery entrypoint offroad_planner/agent.py
    import offroad_planner.agent as adk_entry

    assert adk_entry.root_agent is not None
    assert adk_entry.app is not None

