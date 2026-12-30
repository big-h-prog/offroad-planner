"""Top-level Google ADK ``App`` container wiring compaction, caching, and AgentOps plugins."""

from __future__ import annotations

from typing import Any

from offroad_planner.config.secrets import get_secret_provider
from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.memory.async_memory import AsyncMemoryPlugin
from offroad_planner.memory.compaction import (
    build_adk_compaction_config,
    build_context_cache_config,
)
from offroad_planner.observability.logging import configure_logging, get_logger
from offroad_planner.observability.tracing import configure_tracing
from offroad_planner.plugins.guardrails import TrailSafetyPolicyPlugin
from offroad_planner.plugins.observability_plugin import AgentOpsObservabilityPlugin
from offroad_planner.routing.model_router import StrategicModelRoutingPlugin


def _build_plugins(settings: Settings) -> list[Any]:
    """Assemble ordered global ADK plugins: Security -> Routing -> Observability -> Memory -> Retry."""
    plugins: list[Any] = [
        TrailSafetyPolicyPlugin(settings=settings),
        StrategicModelRoutingPlugin(),
        AgentOpsObservabilityPlugin(),
        AsyncMemoryPlugin(),
    ]
    # Add ADK's built-in ReflectAndRetryToolPlugin for automatic LLM self-healing on tool errors
    try:
        from google.adk.plugins import ReflectAndRetryToolPlugin

        plugins.append(ReflectAndRetryToolPlugin(max_retries=2))
    except ImportError:
        pass
    return plugins


def create_app(settings: Settings | None = None) -> tuple[Any, Any]:
    """Bootstrap observability, secret injection, multi-agent graph, and ADK ``App``."""
    cfg = settings or get_settings()
    configure_logging(cfg)
    configure_tracing(cfg)
    logger = get_logger("offroad_planner.app")

    secret_status = get_secret_provider().bootstrap_runtime_environment()
    logger.info(
        "app.bootstrap.complete",
        environment=cfg.offroad_env,
        use_secret_manager=cfg.use_secret_manager,
        secrets_loaded=secret_status,
        fast_model=cfg.fast_model,
        reasoning_model=cfg.reasoning_model,
    )

    from google.adk.apps.app import App

    from offroad_planner.agents.factory import build_agent_topology

    topology = build_agent_topology(cfg)
    compaction_config = build_adk_compaction_config(cfg)
    context_cache_config = build_context_cache_config(cfg)
    plugins = _build_plugins(cfg)

    app_kwargs: dict[str, Any] = {
        "name": "offroad_planner",
        "root_agent": topology.root_agent,
        "plugins": plugins,
    }
    if compaction_config is not None:
        app_kwargs["events_compaction_config"] = compaction_config
    if context_cache_config is not None:
        app_kwargs["context_cache_config"] = context_cache_config

    adk_app = App(**app_kwargs)
    logger.info(
        "app.adk.initialized",
        app_name=adk_app.name,
        plugin_count=len(plugins),
        compaction_enabled=compaction_config is not None,
        context_cache_enabled=context_cache_config is not None,
        routing_map=topology.routing_map,
    )
    return adk_app, topology.root_agent


def _lazy_bootstrap() -> tuple[Any, Any]:
    """Initialize module-level ``app`` and ``root_agent`` when google-adk is available."""
    try:
        return create_app()
    except ImportError:  # pragma: no cover - allows importing package in minimal test envs
        return None, None


app, root_agent = _lazy_bootstrap()
