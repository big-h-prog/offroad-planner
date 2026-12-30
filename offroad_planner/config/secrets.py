"""Secure secret injection via Google Cloud Secret Manager with local env fallback.

Design guarantees:
- Zero hardcoded API keys, tokens, or database passwords anywhere in code.
- Production deployments retrieve secrets on-demand from Google Cloud Secret Manager
  authenticated via Workload Identity / Application Default Credentials (ADC).
- Returned secrets are wrapped in ``pydantic.SecretStr`` and cached with a bounded TTL.
- Secret values are never logged.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Protocol

from pydantic import SecretStr

from offroad_planner.config.settings import Settings, get_settings


class SecretManagerClientProtocol(Protocol):
    """Minimal protocol for dependency injection and unit testing of Secret Manager."""

    def access_secret_version(self, request: dict[str, str]) -> object:
        """Fetch a secret version payload from Google Cloud Secret Manager."""
        ...


@dataclass(frozen=True)
class _CachedSecret:
    value: SecretStr
    expires_at: float


class SecretRetrievalError(RuntimeError):
    """Raised when a required secret cannot be securely retrieved."""


class SecretManagerProvider:
    """Retrieves runtime secrets from Google Cloud Secret Manager or local environment."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        client: SecretManagerClientProtocol | None = None,
        cache_ttl_seconds: float = 300.0,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cache: dict[str, _CachedSecret] = {}

    def _get_gcp_client(self) -> SecretManagerClientProtocol:
        if self._client is not None:
            return self._client
        try:
            from google.cloud import secretmanager  # type: ignore[import-untyped]
        except ImportError as exc:
            raise SecretRetrievalError(
                "google-cloud-secret-manager is not installed. Install with "
                "`pip install 'offroad-planner[gcp]'` or disable USE_SECRET_MANAGER for local runs."
            ) from exc
        self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def get_secret(
        self,
        secret_id: str,
        *,
        env_var: str | None = None,
        version: str = "latest",
        required: bool = False,
    ) -> SecretStr | None:
        """Retrieve a secret securely by Secret Manager ID or environment variable fallback.

        Args:
            secret_id: Name of the secret in Google Cloud Secret Manager.
            env_var: Optional environment variable name checked when Secret Manager is disabled
                or used as a local developer fallback.
            version: Secret Manager version alias or number (defaults to ``"latest"``).
            required: If True, raises ``SecretRetrievalError`` when unavailable.

        Returns:
            A ``SecretStr`` wrapping the secret value, or ``None`` if optional and unset.
        """
        cache_key = f"{secret_id}:{version}"
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached is not None and cached.expires_at > now:
            return cached.value

        raw_value: str | None = None
        if self._settings.use_secret_manager:
            if not self._settings.gcp_project_id:
                raise SecretRetrievalError(
                    "GCP_PROJECT_ID must be configured when USE_SECRET_MANAGER=true."
                )
            resource_name = (
                f"projects/{self._settings.gcp_project_id}/secrets/{secret_id}/versions/{version}"
            )
            client = self._get_gcp_client()
            response = client.access_secret_version(request={"name": resource_name})
            payload = getattr(response, "payload", None)
            data = getattr(payload, "data", None)
            if isinstance(data, bytes):
                raw_value = data.decode("utf-8").strip()
            elif isinstance(data, str):
                raw_value = data.strip()
        elif env_var:
            raw_value = os.getenv(env_var)

        if not raw_value:
            if required:
                source = (
                    f"Secret Manager ({secret_id})"
                    if self._settings.use_secret_manager
                    else f"environment variable {env_var or secret_id}"
                )
                raise SecretRetrievalError(
                    f"Required secret '{secret_id}' was not found in {source}."
                )
            return None

        wrapped = SecretStr(raw_value)
        self._cache[cache_key] = _CachedSecret(
            value=wrapped,
            expires_at=now + self._cache_ttl_seconds,
        )
        return wrapped

    def bootstrap_runtime_environment(self) -> dict[str, bool]:
        """Inject Secret Manager credentials into runtime environment without logging values.

        Returns:
            Mapping of secret logical names to booleans indicating whether each was loaded.
        """
        loaded: dict[str, bool] = {}

        if not self._settings.google_genai_use_vertexai:
            api_key = self.get_secret(
                self._settings.secret_id_gemini_api_key,
                env_var="GOOGLE_API_KEY",
                required=False,
            )
            if api_key is not None:
                os.environ["GOOGLE_API_KEY"] = api_key.get_secret_value()
                loaded["gemini_api_key"] = True
            else:
                loaded["gemini_api_key"] = False
        else:
            loaded["vertex_ai_adc"] = True

        db_url = self.get_secret(
            self._settings.secret_id_session_db_url,
            env_var="SESSION_DB_URL",
            required=False,
        )
        if db_url is not None:
            os.environ["SESSION_DB_URL"] = db_url.get_secret_value()
            loaded["session_db_url"] = True
        else:
            loaded["session_db_url"] = False

        permit_token = self.get_secret(
            self._settings.secret_id_permit_api_token,
            env_var="PERMIT_BUREAU_API_TOKEN",
            required=False,
        )
        loaded["permit_bureau_token"] = permit_token is not None
        return loaded

    def clear_cache(self) -> None:
        """Clear in-memory cached secret values."""
        self._cache.clear()


_default_provider: SecretManagerProvider | None = None


def get_secret_provider() -> SecretManagerProvider:
    """Return process-wide ``SecretManagerProvider`` instance."""
    global _default_provider
    if _default_provider is None:
        _default_provider = SecretManagerProvider()
    return _default_provider
