"""MCP credentials forwarded to one LCORE MCP server.

LCORE accepts per-request MCP credentials in an ``MCP-HEADERS`` header, keyed
by the configured MCP server name. Two sources exist:

* ``service``: the deployment holds a refresh token, mints access tokens here,
  and every answer runs under that one service identity.
* ``delegate``: the caller presents its own access token, which this agent
  forwards unchanged for the duration of that task. Nothing is cached, and the
  refresh token never reaches the deployment.

No token is written to a file, a ConfigMap, or a log line.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable, Mapping
from contextvars import ContextVar, Token
from typing import Any, Protocol

import httpx

from knowledge_agent.config import McpAuthMode, McpAuthSettings
from knowledge_agent.errors import LcoreError, LcoreErrorKind

logger = logging.getLogger(__name__)

MCP_HEADERS_HEADER = "MCP-HEADERS"
AUTHORIZATION_HEADER = "authorization"
BEARER_SCHEME = "bearer"
MAX_TOKEN_CHARS = 8192
DEFAULT_EXPIRES_IN_SECONDS = 300


class McpCredentials(Protocol):
    """Per-request MCP headers for the one configured server."""

    @property
    def configured(self) -> bool: ...

    async def headers(self) -> dict[str, str]: ...

    async def aclose(self) -> None: ...


_request_token: ContextVar[str | None] = ContextVar(
    "mcp_request_token", default=None
)


def set_request_token(token: str | None) -> Token[str | None]:
    """Bind the caller's access token to the current task."""
    return _request_token.set(token)


def reset_request_token(token: Token[str | None]) -> None:
    """Restore the previous caller token binding."""
    _request_token.reset(token)


def current_request_token() -> str | None:
    """Return the access token bound to the current task, if any."""
    return _request_token.get()


def bearer_token(headers: Mapping[str, str]) -> str | None:
    """Extract a usable bearer token from inbound request headers.

    Returns ``None`` when the header is absent, uses another scheme, or is not
    shaped like a token. Nothing here is logged, so a rejected value never
    reaches the server log.
    """
    raw = None
    for name, value in headers.items():
        if name.lower() == AUTHORIZATION_HEADER:
            raw = value
            break
    if not raw:
        return None
    scheme, _, token = raw.strip().partition(" ")
    if scheme.lower() != BEARER_SCHEME:
        return None
    token = token.strip()
    if not token or len(token) > MAX_TOKEN_CHARS:
        return None
    if any(char.isspace() or ord(char) < 0x20 for char in token):
        return None
    return token


class DelegatedCredentials:
    """Forward the caller's own access token for the current task."""

    def __init__(self, settings: McpAuthSettings) -> None:
        self._settings = settings

    @property
    def configured(self) -> bool:
        return self._settings.configured

    async def headers(self) -> dict[str, str]:
        token = current_request_token()
        if token is None:
            raise LcoreError(
                LcoreErrorKind.AUTH_ERROR,
                "no caller access token is available for the MCP server",
            )
        payload = {
            self._settings.server_name: {"Authorization": f"Bearer {token}"}
        }
        return {MCP_HEADERS_HEADER: json.dumps(payload)}

    async def aclose(self) -> None:
        """Nothing to release: delegated tokens are never stored."""
        return


def build_credentials(
    settings: McpAuthSettings,
    *,
    httpx_client: httpx.AsyncClient | None = None,
) -> McpCredentials | None:
    """Select the credential source for the configured MCP server."""
    if not settings.configured:
        return None
    if settings.mode is McpAuthMode.DELEGATE:
        return DelegatedCredentials(settings)
    return McpTokenProvider(settings, httpx_client=httpx_client)


class McpTokenProvider:
    """Refresh and cache one access token for the configured MCP server."""

    def __init__(
        self,
        settings: McpAuthSettings,
        *,
        httpx_client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._owns_http_client = httpx_client is None
        self._http = httpx_client or httpx.AsyncClient(
            timeout=httpx.Timeout(settings.timeout_seconds)
        )
        self._lock = asyncio.Lock()
        self._access_token: str | None = None
        self._expires_at = 0.0

    @property
    def configured(self) -> bool:
        return self._settings.configured

    async def headers(self) -> dict[str, str]:
        """Return the LCORE request headers, or an empty mapping when unset."""
        if not self.configured:
            return {}
        token = await self._token()
        payload = {
            self._settings.server_name: {"Authorization": f"Bearer {token}"}
        }
        return {MCP_HEADERS_HEADER: json.dumps(payload)}

    async def aclose(self) -> None:
        """Close the HTTP client when this instance created it."""
        if self._owns_http_client:
            await self._http.aclose()

    async def _token(self) -> str:
        async with self._lock:
            now = self._clock()
            if self._access_token is not None and now < self._expires_at:
                logger.info(
                    "MCP token reused: server=%s",
                    self._settings.server_name,
                )
                return self._access_token
            token, expires_in = await self._refresh()
            lifetime = max(expires_in - self._settings.expiry_skew_seconds, 1)
            self._access_token = token
            self._expires_at = now + lifetime
            logger.info(
                "MCP token refreshed: server=%s expires_in=%s",
                self._settings.server_name,
                expires_in,
            )
            return token

    async def _refresh(self) -> tuple[str, int]:
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self._settings.refresh_token.get_secret_value(),
            "client_id": self._settings.client_id,
            "resource": self._settings.resource,
        }
        if self._settings.scope:
            data["scope"] = self._settings.scope
        try:
            response = await self._http.post(
                self._settings.token_url,
                data=data,
                headers={"accept": "application/json"},
            )
        except httpx.TimeoutException as exc:
            raise LcoreError(
                LcoreErrorKind.AUTH_ERROR, "MCP token refresh timed out"
            ) from exc
        except httpx.RequestError as exc:
            raise LcoreError(
                LcoreErrorKind.AUTH_ERROR, "MCP token refresh failed"
            ) from exc
        if response.status_code != 200:
            raise LcoreError(
                LcoreErrorKind.AUTH_ERROR,
                f"MCP token refresh returned HTTP {response.status_code}",
                status_code=response.status_code,
            )
        return _parse_token(response)


def _parse_token(response: httpx.Response) -> tuple[str, int]:
    try:
        payload: Any = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LcoreError(
            LcoreErrorKind.AUTH_ERROR, "MCP token endpoint returned invalid JSON"
        ) from exc
    if not isinstance(payload, dict):
        raise LcoreError(
            LcoreErrorKind.AUTH_ERROR, "MCP token endpoint returned invalid JSON"
        )
    token = payload.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise LcoreError(
            LcoreErrorKind.AUTH_ERROR,
            "MCP token endpoint returned no access token",
        )
    expires_in = payload.get("expires_in")
    if isinstance(expires_in, bool) or not isinstance(expires_in, int):
        expires_in = DEFAULT_EXPIRES_IN_SECONDS
    return token.strip(), max(expires_in, 1)
