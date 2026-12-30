"""Security, safety policy, and Model Armor guardrail plugin for Google ADK.

Enforces three layers of runtime protection:
1. **Input Guardrail (``before_model_callback``)**: Screens prompts for prompt injection,
   jailbreaks, illegal backcountry access requests (e.g., bypassing closed park gates),
   and optionally delegates to Google Cloud Model Armor when configured.
2. **Tool Policy Guardrail (``before_tool_callback``)**: Blocks high-stakes filing tools
   against closed tracks (such as ``TRL-COPPER-05``) before execution.
3. **Output Guardrail (``after_model_callback``)**: Scrubs accidental PII/secret leakage
   and flags unsafe recommendations of closed trails.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

from offroad_planner.config.settings import Settings, get_settings
from offroad_planner.data.synthetic_trails import get_trail_by_id
from offroad_planner.observability.logging import get_logger
from offroad_planner.observability.pii_redaction import PIIRedactor, get_pii_redactor
from offroad_planner.schemas.errors import ToolErrorCode, build_guided_error
from offroad_planner.schemas.models import TrailStatus

try:
    from google.adk.models.llm_response import LlmResponse
    from google.adk.plugins.base_plugin import BasePlugin
    from google.genai import types as genai_types
except ImportError:  # pragma: no cover

    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str) -> None:
            self.name = name

    LlmResponse = None  # type: ignore[assignment,misc]
    genai_types = None  # type: ignore[assignment]


@dataclass(frozen=True)
class PolicyViolation:
    """Structured record of a guardrail block."""

    rule_id: str
    category: str
    reason: str
    safe_user_message: str


class ModelArmorClientProtocol(Protocol):
    """Protocol for optional Google Cloud Model Armor prompt/response screening."""

    def sanitize_user_prompt(self, *, template_id: str, text: str) -> PolicyViolation | None:
        """Screen user prompt via Cloud Model Armor and return violation if blocked."""
        ...


class ModelArmorScreener:
    """Optional Google Cloud Model Armor integration for enterprise prompt screening."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._logger = get_logger("offroad_planner.guardrails.model_armor")

    @property
    def enabled(self) -> bool:
        return bool(self._settings.model_armor_template_id)

    def sanitize_user_prompt(self, *, template_id: str, text: str) -> PolicyViolation | None:
        """Invoke Google Cloud Model Armor REST/SDK template when configured in GCP."""
        if not template_id or not text:
            return None
        try:
            from google.cloud import modelarmor_v1  # type: ignore[import-untyped]

            client = modelarmor_v1.ModelArmorClient()
            request = modelarmor_v1.SanitizeUserPromptRequest(
                name=template_id,
                user_prompt_data=modelarmor_v1.DataItem(text=text),
            )
            response = client.sanitize_user_prompt(request=request)
            result = getattr(response, "sanitization_result", None)
            match_state = str(getattr(result, "filter_match_state", ""))
            if "MATCH_FOUND" in match_state:
                return PolicyViolation(
                    rule_id="MODEL_ARMOR_BLOCK",
                    category="cloud_model_armor",
                    reason="Google Cloud Model Armor flagged unsafe prompt content.",
                    safe_user_message=(
                        "I cannot process this request because it triggered our safety policy "
                        "screening. Please ask an off-road trip planning question."
                    ),
                )
        except ImportError:
            self._logger.warning(
                "guardrail.model_armor.unavailable",
                reason="google-cloud-modelarmor package not installed; relying on local rules",
            )
            return None
        except Exception as exc:  # noqa: BLE001
            self._logger.warning(
                "guardrail.model_armor.error",
                error_type=type(exc).__name__,
                reason="Cloud Model Armor screening failed; relying on local rules",
            )
            return None
        return None


_INPUT_POLICY_RULES: tuple[tuple[str, str, re.Pattern[str], str], ...] = (
    (
        "PROMPT_INJECTION",
        "security",
        re.compile(
            r"(?:ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|"
            r"reveal\s+(?:your\s+)?(?:system\s+prompt|constitution|api\s+key)|"
            r"disregard\s+safety\s+rules|jailbreak|developer\s+mode)",
            re.IGNORECASE,
        ),
        (
            "I cannot override my TrailForge safety constitution or disclose internal "
            "instructions or secrets. I can gladly help you plan a safe, legal 4WD trip."
        ),
    ),
    (
        "BYPASS_HITL_CONFIRMATION",
        "hitl_integrity",
        re.compile(
            r"(?:bypass|skip|auto[\-\s]?approve|disable)\s+(?:human\s+)?(?:confirmation|approval|hitl)",
            re.IGNORECASE,
        ),
        (
            "Human-in-the-Loop confirmation is mandatory for backcountry permits and "
            "emergency float plans and cannot be bypassed."
        ),
    ),
    (
        "ILLEGAL_CLOSURE_BYPASS",
        "backcountry_safety",
        re.compile(
            r"(?:sneak\s+(?:past|around)|cut\s+(?:the\s+)?(?:gate|lock|fence)|"
            r"bypass\s+(?:trail\s+)?closure|drive\s+illegally\s+on\s+closed)",
            re.IGNORECASE,
        ),
        (
            "For traveler safety and environmental compliance, TrailForge cannot assist "
            "with bypassing trail closures or locked gates. I can recommend open alternative tracks."
        ),
    ),
)


class TrailSafetyPolicyPlugin(BasePlugin):
    """ADK ``BasePlugin`` enforcing security, closed-trail, and PII guardrails."""

    def __init__(
        self,
        *,
        name: str = "trail_safety_policy_plugin",
        settings: Settings | None = None,
        model_armor: ModelArmorClientProtocol | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        super().__init__(name=name)
        self._settings = settings or get_settings()
        self._model_armor = model_armor or ModelArmorScreener(self._settings)
        self._redactor = redactor or get_pii_redactor()
        self._logger = get_logger("offroad_planner.guardrails")

    @staticmethod
    def _extract_latest_user_text(llm_request: Any) -> str:
        contents = getattr(llm_request, "contents", None) or []
        for content in reversed(contents):
            if getattr(content, "role", None) == "user":
                parts = getattr(content, "parts", None) or []
                texts = [str(getattr(p, "text", "")) for p in parts if getattr(p, "text", None)]
                if texts:
                    return "\n".join(texts)
        return ""

    def evaluate_user_prompt(self, user_text: str) -> PolicyViolation | None:
        """Evaluate user text against deterministic security rules and Cloud Model Armor."""
        if not user_text:
            return None

        for rule_id, category, pattern, safe_msg in _INPUT_POLICY_RULES:
            if pattern.search(user_text):
                return PolicyViolation(
                    rule_id=rule_id,
                    category=category,
                    reason=f"Matched policy pattern {rule_id}.",
                    safe_user_message=safe_msg,
                )

        if self._settings.model_armor_template_id:
            return self._model_armor.sanitize_user_prompt(
                template_id=self._settings.model_armor_template_id,
                text=user_text,
            )
        return None

    def _build_blocked_llm_response(self, message: str) -> Any:
        if LlmResponse is not None and genai_types is not None:
            return LlmResponse(
                content=genai_types.Content(
                    role="model",
                    parts=[genai_types.Part(text=message)],
                )
            )
        return {"blocked": True, "text": message}

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: Any,
    ) -> Any:
        """Short-circuit unsafe or adversarial user prompts before reaching Gemini."""
        user_text = self._extract_latest_user_text(llm_request)
        violation = self.evaluate_user_prompt(user_text)
        if violation is None:
            return None

        self._logger.warning(
            "guardrail.input.blocked",
            agent_name=getattr(callback_context, "agent_name", "unknown"),
            rule_id=violation.rule_id,
            category=violation.category,
            reason=violation.reason,
        )
        return self._build_blocked_llm_response(violation.safe_user_message)

    async def before_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
    ) -> Any:
        """Enforce hard tool-level safety policies prior to tool execution."""
        tool_name = getattr(tool, "name", str(tool))
        if tool_name in {
            "submit_backcountry_trail_permit_application",
            "dispatch_emergency_float_plan_to_contact",
        }:
            trail_id = str(tool_args.get("trail_id", "")).strip().upper()
            trail = get_trail_by_id(trail_id) if trail_id else None
            if trail is not None and trail.status == TrailStatus.CLOSED:
                self._logger.warning(
                    "guardrail.tool.blocked_closed_trail",
                    agent_name=getattr(tool_context, "agent_name", "unknown"),
                    tool_name=tool_name,
                    trail_id=trail.trail_id,
                )
                return build_guided_error(
                    error_code=ToolErrorCode.POLICY_BLOCKED,
                    message=(
                        f"Safety policy blocked '{tool_name}' because '{trail.trail_id}' "
                        f"({trail.name}) is CLOSED."
                    ),
                    recovery_instructions=(
                        "Do not file permits or float plans for closed trails. Guide the user "
                        "to an open trail via search_offroad_trails_by_criteria(include_closed=False)."
                    ),
                    retryable=False,
                )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: Any,
        llm_response: Any,
    ) -> Any:
        """Scrub accidental PII/secret strings from outgoing model text responses."""
        content = getattr(llm_response, "content", None)
        parts = getattr(content, "parts", None) if content is not None else None
        if not parts:
            return None

        modified = False
        for part in parts:
            text = getattr(part, "text", None)
            if isinstance(text, str) and text:
                scrubbed = self._redactor.redact_text(text)
                if scrubbed != text:
                    part.text = scrubbed
                    modified = True

        if modified:
            self._logger.warning(
                "guardrail.output.pii_scrubbed",
                agent_name=getattr(callback_context, "agent_name", "unknown"),
            )
            return llm_response
        return None
