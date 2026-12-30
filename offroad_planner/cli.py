"""Interactive CLI runner with persistent sessions, OpenTelemetry tracing, and HITL approvals."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from offroad_planner.app import create_app
from offroad_planner.config.settings import get_settings
from offroad_planner.memory.async_memory import get_memory_consolidator
from offroad_planner.memory.session_store import build_memory_service, build_session_service
from offroad_planner.observability.logging import get_logger
from offroad_planner.observability.tracing import traced_span


async def _run_turn(
    *,
    runner: Any,
    user_id: str,
    session_id: str,
    message_text: str,
    auto_confirm: bool | None = None,
) -> str:
    """Execute one conversational turn, pausing for interactive HITL approval if triggered."""
    from google.genai import types as genai_types

    logger = get_logger("offroad_planner.cli")
    content: Any = genai_types.Content(
        role="user",
        parts=[genai_types.Part(text=message_text)],
    )
    final_chunks: list[str] = []

    with traced_span(
        "cli.handle_turn",
        attributes={"session.id": session_id, "user.id": user_id},
    ):
        while True:
            pending_confirmation_call: Any = None
            async for event in runner.run_async(
                user_id=user_id,
                session_id=session_id,
                new_message=content,
            ):
                event_content = getattr(event, "content", None)
                parts = getattr(event_content, "parts", None) or []
                for part in parts:
                    fn_call = getattr(part, "function_call", None)
                    if fn_call and getattr(fn_call, "name", "") == "adk_request_confirmation":
                        pending_confirmation_call = fn_call
                    text = getattr(part, "text", None)
                    if text and getattr(event, "is_final_response", lambda: False)():
                        final_chunks.append(text)

            if pending_confirmation_call is None:
                break

            args = dict(getattr(pending_confirmation_call, "args", {}) or {})
            print("\n=== HUMAN-IN-THE-LOOP CONFIRMATION REQUIRED ===")
            print(json.dumps(args, indent=2, default=str))
            if auto_confirm is not None:
                approved = auto_confirm
            else:
                answer = input("Approve this high-stakes action? [y/N]: ").strip().lower()
                approved = answer in {"y", "yes"}

            logger.info(
                "hitl.human_decision",
                session_id=session_id,
                approved=approved,
                call_id=getattr(pending_confirmation_call, "id", "unknown"),
            )
            content = genai_types.Content(
                role="user",
                parts=[
                    genai_types.Part(
                        function_response=genai_types.FunctionResponse(
                            id=getattr(pending_confirmation_call, "id", None),
                            name="adk_request_confirmation",
                            response={"confirmed": approved},
                        )
                    )
                ],
            )

    return "\n".join(final_chunks).strip()


async def _async_main(args: argparse.Namespace) -> int:
    from google.adk.runners import Runner

    settings = get_settings()
    adk_app, _ = create_app(settings)
    session_service = build_session_service(settings)
    memory_service = build_memory_service(settings)

    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=memory_service,
    )

    existing = await session_service.get_session(
        app_name=adk_app.name,
        user_id=args.user_id,
        session_id=args.session_id,
    )
    if existing is None:
        await session_service.create_session(
            app_name=adk_app.name,
            user_id=args.user_id,
            session_id=args.session_id,
        )

    try:
        if args.prompt:
            reply = await _run_turn(
                runner=runner,
                user_id=args.user_id,
                session_id=args.session_id,
                message_text=args.prompt,
                auto_confirm=args.auto_confirm,
            )
            print(reply)
            return 0

        print("TrailForge Offroad Planner CLI (type 'exit' to quit)")
        while True:
            try:
                user_input = input("\noverlander> ").strip()
            except EOFError:
                break
            if not user_input or user_input.lower() in {"exit", "quit"}:
                break
            reply = await _run_turn(
                runner=runner,
                user_id=args.user_id,
                session_id=args.session_id,
                message_text=user_input,
            )
            print(f"\ntrailforge> {reply}")
    finally:
        await get_memory_consolidator().shutdown()
    return 0


def main() -> None:
    """CLI entrypoint for single-shot or interactive TrailForge sessions."""
    parser = argparse.ArgumentParser(
        prog="offroad-planner",
        description="TrailForge 4WD & Overlanding Multi-Agent Trip Planner CLI",
    )
    parser.add_argument("--user-id", default="demo_overlander", help="Persistent user identifier.")
    parser.add_argument("--session-id", default="expedition-001", help="Persistent session ID.")
    parser.add_argument("--prompt", default=None, help="Optional single-shot prompt to execute.")
    parser.add_argument(
        "--auto-confirm",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Optional non-interactive override for HITL confirmation demos.",
    )
    parsed = parser.parse_args()
    sys.exit(asyncio.run(_async_main(parsed)))


if __name__ == "__main__":
    main()
