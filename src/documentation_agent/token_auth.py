"""Validate delegated A2A bearer tokens through Red Hat SSO introspection."""

from __future__ import annotations

from typing import Any, Protocol

import httpx

from knowledge_agent.config import A2ACallerAuthSettings


class InvalidAccessToken(Exception):
    """The bearer token is missing, inactive, or not meant for this source."""


class InsufficientTokenScope(Exception):
    """The active token does not carry the required Documentation MCP scope."""


class IntrospectionUnavailable(Exception):
    """The token introspection service could not validate the token."""


class TokenValidator(Protocol):
    """Validate one caller token without retaining it."""

    async def validate(self, token: str) -> None: ...


class SSOIntrospector:
    """Call the SSO introspection endpoint and enforce MCP audience and scope."""

    def __init__(
        self,
        settings: A2ACallerAuthSettings,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(settings.timeout_seconds)
        )

    async def validate(self, token: str) -> None:
        """Reject inactive tokens and active tokens lacking MCP authorization."""
        try:
            response = await self._http.post(
                self._settings.introspection_url,
                data={"token": token, "token_type_hint": "access_token"},
                auth=(
                    self._settings.client_id,
                    self._settings.client_secret.get_secret_value(),
                ),
            )
        except httpx.HTTPError as exc:
            raise IntrospectionUnavailable from exc

        if response.status_code != 200:
            raise IntrospectionUnavailable
        try:
            claims: Any = response.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise IntrospectionUnavailable from exc
        if not isinstance(claims, dict):
            raise IntrospectionUnavailable
        if claims.get("active") is not True:
            raise InvalidAccessToken

        audiences = _string_values(claims.get("aud"))
        if self._settings.audience not in audiences:
            raise InvalidAccessToken

        scopes = _scope_values(claims.get("scope"))
        if self._settings.required_scope not in scopes:
            raise InsufficientTokenScope

    async def aclose(self) -> None:
        """Close the HTTP client when this instance created it."""
        if self._owns_client:
            await self._http.aclose()


def _string_values(value: object) -> set[str]:
    if isinstance(value, str):
        return {item for item in value.split() if item}
    if isinstance(value, list):
        return {item for item in value if isinstance(item, str) and item}
    return set()


def _scope_values(value: object) -> set[str]:
    if isinstance(value, str):
        return {item for item in value.split() if item}
    if isinstance(value, list):
        return {item for item in value if isinstance(item, str) and item}
    return set()
