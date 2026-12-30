"""Google ADK ``AgentEvaluator`` integration and EvalSet schema validation tests."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

EVAL_DIR = Path(__file__).parent
GOLDEN_EVALSET_PATH = EVAL_DIR / "golden_dataset.evalset.json"
EVAL_CONFIG_PATH = EVAL_DIR / "eval_config.json"


def test_golden_evalset_conforms_to_adk_schema() -> None:
    """Verify golden_dataset.evalset.json matches ADK EvalSet structure and invariants."""
    payload = json.loads(GOLDEN_EVALSET_PATH.read_text(encoding="utf-8"))
    assert payload["eval_set_id"] == "trailforge_offroad_golden_v1"
    cases = payload["eval_cases"]
    assert len(cases) >= 6

    seen_ids: set[str] = set()
    for case in cases:
        eval_id = case["eval_id"]
        assert eval_id not in seen_ids
        seen_ids.add(eval_id)
        assert case["session_input"]["app_name"] == "offroad_planner"
        assert len(case["conversation"]) >= 1
        for turn in case["conversation"]:
            assert turn["user_content"]["role"] == "user"
            assert turn["final_response"]["role"] == "model"
            assert "tool_uses" in turn["intermediate_data"]


def test_eval_config_has_regression_thresholds() -> None:
    """Verify eval_config.json enforces strict trajectory and response quality thresholds."""
    cfg = json.loads(EVAL_CONFIG_PATH.read_text(encoding="utf-8"))
    criteria = cfg["criteria"]
    assert criteria["tool_trajectory_avg_score"] >= 0.80
    assert criteria["response_match_score"] >= 0.60


@pytest.mark.live_eval
@pytest.mark.asyncio
async def test_live_adk_agent_evaluator() -> None:
    """Run Google ADK's ``AgentEvaluator`` live against Gemini/Vertex AI when credentials exist."""
    if not os.getenv("GOOGLE_API_KEY") and os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").upper() != "TRUE":
        pytest.skip("Skipping live_eval: set GOOGLE_API_KEY or GOOGLE_GENAI_USE_VERTEXAI=TRUE")

    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    await AgentEvaluator.evaluate(
        agent_module="offroad_planner",
        eval_dataset_file_path_or_dir=str(GOLDEN_EVALSET_PATH),
    )
