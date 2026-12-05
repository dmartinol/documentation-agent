"""Task-bound MCP credential forwarding.

LCORE accepts per-request MCP credentials in an ``MCP-HEADERS`` header, keyed
by the configured MCP server name. The Documentation Agent forwards only the
caller token for the current A2A task and never caches or persists it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextvars import ContextVar, Token
from dataclasses import dataclass

from documentation_agent.config import McpSettings
from documentation_agent.errors import LcoreError, LcoreErrorKind

MCP_HEADERS_HEADER = "MCP-HEADERS"
AUTHORIZATION_HEADER = "authorization"
BEARER_SCHEME = "bearer"
MAX_TOKEN_CHARS = 8192


@dataclass(frozen=True, repr=False)
class TaskToken:
    """A caller token and the one A2A task that may use it."""

    task_id: str
    token: str


_request_token: ContextVar[TaskToken | None] = ContextVar(
    "mcp_request_token", default=None
)


def set_request_token(task_id: str, token: str) -> Token[TaskToken | None]:
    """Bind a caller token to one task."""
    if not task_id:
        raise ValueError("A caller token cannot be bound without a task ID")
    return _request_token.set(TaskToken(task_id=task_id, token=token))


def reset_request_token(token: Token[TaskToken | None]) -> None:
    """Restore the previous caller token binding."""
    _request_token.reset(token)


def current_request_token(task_id: str | None = None) -> str | None:
    """Return the token only when it belongs to the requested task."""
    binding = _request_token.get()
    if binding is None:
        return None
    if task_id is not None and binding.task_id != task_id:
        return None
    return binding.token


def bearer_token(headers: Mapping[str, str]) -> str | None:
    """Extract a usable bearer token without logging it."""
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

    def __init__(self, settings: McpSettings) -> None:
        self._settings = settings

    @property
    def configured(self) -> bool:
        return self._settings.configured

    async def headers(self, task_id: str | None = None) -> dict[str, str]:
        token = current_request_token(task_id)
        if token is None:
            raise LcoreError(
                LcoreErrorKind.AUTH_ERROR,
                "no task-bound caller token is available for the MCP server",
            )
        payload = {
            self._settings.server_name: {"Authorization": f"Bearer {token}"}
        }
        return {MCP_HEADERS_HEADER: json.dumps(payload)}

    async def aclose(self) -> None:
        """Nothing to release: delegated tokens are never stored."""
        return


def build_credentials(settings: McpSettings) -> DelegatedCredentials:
    """Build forwarding credentials for the one configured MCP server."""
    return DelegatedCredentials(settings)
