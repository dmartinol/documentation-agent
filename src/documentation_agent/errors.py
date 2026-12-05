"""Stable failure categories shared by the LCORE clients.

Kept in its own module so the MCP token provider can raise the same errors
without importing a client module that imports the provider.
"""

from __future__ import annotations

from enum import StrEnum


class LcoreErrorKind(StrEnum):
    """Stable failure categories for workflow decisions and logs."""

    CARD_UNAVAILABLE = "card_unavailable"
    PROTOCOL_UNSUPPORTED = "protocol_unsupported"
    TIMEOUT = "timeout"
    HTTP_ERROR = "http_error"
    JSONRPC_ERROR = "jsonrpc_error"
    TASK_NOT_COMPLETED = "task_not_completed"
    INVALID_RESPONSE = "invalid_response"
    AUTH_ERROR = "auth_error"


class LcoreError(Exception):
    """Normalized upstream failure without exposing request content."""

    def __init__(
        self,
        kind: LcoreErrorKind,
        message: str,
        *,
        status_code: int | None = None,
        rpc_code: int | None = None,
        task_state: str | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status_code = status_code
        self.rpc_code = rpc_code
        self.task_state = task_state
