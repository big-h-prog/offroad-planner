"""Active PII scrubbing for logging, tracing, and memory persistence pipelines.

Supports two defense-in-depth layers:
1. Optional **Google Cloud Sensitive Data Protection (Cloud DLP)** via
   ``google-cloud-dlp`` ``deidentify_content`` when ``ENABLE_CLOUD_DLP=true``.
2. Deterministic local regex + sensitive-key scrubbing ALWAYS applied so PII
   (emails, phone numbers, vehicle plates, home coordinates, emergency contact
   channels, API keys, and tokens) is never emitted to logs or persisted to memory.
"""

from __future__ import annotations

import re
from typing import Any, Protocol

from offroad_planner.config.settings import Settings, get_settings

_SENSITIVE_KEY_NAMES: frozenset[str] = frozenset(
    {
        "api_key",
        "google_api_key",
        "authorization",
        "bearer",
        "password",
        "secret",
        "token",
        "vehicle_plate",
        "license_plate",
        "emergency_contact_channel",
        "phone",
        "phone_number",
        "email",
        "home_address",
        "driver_full_name",
        "satellite_beacon_id",
    }
)

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "[REDACTED_API_KEY]",
        re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{16,}|ya29\.[0-9A-Za-z\-_]+)\b"),
    ),
    (
        "[REDACTED_BEARER]",
        re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    ),
    (
        "[REDACTED_EMAIL]",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "[REDACTED_SSN]",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    ),
    (
        "[REDACTED_CARD]",
        re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    ),
    (
        "[REDACTED_PHONE]",
        re.compile(
            r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.\-]\d{3,4}[\s.\-]\d{3,4}(?!\w)"
        ),
    ),
    (
        "[REDACTED_GPS]",
        re.compile(r"\b-?(?:[1-8]?\d(?:\.\d{4,}))\s*,\s*-?(?:1[0-7]\d|\d{1,2})(?:\.\d{4,})\b"),
    ),
    (
        "[REDACTED_PLATE]",
        re.compile(r"\b(?:PLATE|REG|REGO)[\s:#\-]*[A-Z0-9]{4,9}\b", re.IGNORECASE),
    ),
)

_CLOUD_DLP_INFO_TYPES: tuple[str, ...] = (
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD_NUMBER",
    "PERSON_NAME",
    "STREET_ADDRESS",
    "US_SOCIAL_SECURITY_NUMBER",
    "VEHICLE_IDENTIFICATION_NUMBER",
)


class CloudDlpClientProtocol(Protocol):
    """Protocol for Google Cloud DLP client dependency injection."""

    def deidentify_content(self, request: dict[str, Any]) -> Any:
        """Call Cloud DLP deidentify_content API."""
        ...


class PIIRedactor:
    """Scrubs sensitive data before storage in logs, traces, or long-term memory."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        dlp_client: CloudDlpClientProtocol | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._dlp_client = dlp_client

    def _get_dlp_client(self) -> CloudDlpClientProtocol | None:
        if not self._settings.enable_cloud_dlp or not self._settings.gcp_project_id:
            return None
        if self._dlp_client is not None:
            return self._dlp_client
        try:
            from google.cloud import dlp_v2  # type: ignore[import-untyped]
        except ImportError:
            return None
        self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _redact_with_cloud_dlp(self, text: str) -> str:
        client = self._get_dlp_client()
        if client is None or not text:
            return text
        try:
            parent = f"projects/{self._settings.gcp_project_id}/locations/global"
            request = {
                "parent": parent,
                "deidentify_config": {
                    "info_type_transformations": {
                        "transformations": [
                            {
                                "primitive_transformation": {
                                    "replace_with_info_type_config": {}
                                }
                            }
                        ]
                    }
                },
                "inspect_config": {
                    "info_types": [{"name": name} for name in _CLOUD_DLP_INFO_TYPES]
                },
                "item": {"value": text},
            }
            response = client.deidentify_content(request=request)
            item = getattr(response, "item", None)
            deidentified = getattr(item, "value", None)
            if isinstance(deidentified, str):
                return deidentified
        except Exception:  # noqa: BLE001
            # Defense in depth: fall back cleanly to local deterministic scrubbing
            return text
        return text

    def redact_text(self, text: str) -> str:
        """Scrub PII and secrets from a plain text string."""
        if not text:
            return text
        scrubbed = self._redact_with_cloud_dlp(text)
        for replacement, pattern in _PATTERNS:
            scrubbed = pattern.sub(replacement, scrubbed)
        return scrubbed

    def redact_structure(self, value: Any, *, key_name: str | None = None) -> Any:
        """Recursively redact PII across dicts, lists, tuples, and strings."""
        if key_name is not None and key_name.strip().lower() in _SENSITIVE_KEY_NAMES:
            if value is None or value == "":
                return value
            return f"[REDACTED_{key_name.strip().upper()}]"

        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            return {
                str(k): self.redact_structure(v, key_name=str(k))
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self.redact_structure(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.redact_structure(item) for item in value)
        return value


_default_redactor: PIIRedactor | None = None


def get_pii_redactor() -> PIIRedactor:
    """Return process-wide ``PIIRedactor`` singleton."""
    global _default_redactor
    if _default_redactor is None:
        _default_redactor = PIIRedactor()
    return _default_redactor
