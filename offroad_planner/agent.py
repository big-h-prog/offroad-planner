"""Standard Google ADK discovery entrypoint for ``adk web``, ``adk run``, ``adk eval``, and ``adk deploy``."""

from offroad_planner.app import app, create_app, root_agent

__all__ = ["app", "create_app", "root_agent"]
