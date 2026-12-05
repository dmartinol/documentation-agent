from __future__ import annotations

import json

import pytest

from documentation_agent.config import McpSettings
from documentation_agent.errors import LcoreError, LcoreErrorKind
from documentation_agent.mcp_auth import (
    MCP_HEADERS_HEADER,
    DelegatedCredentials,
    bearer_token,
    build_credentials,
    current_request_token,
    reset_request_token,
    set_request_token,
)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ({"authorization": "Bearer abc.def"}, "abc.def"),
        ({"Authorization": "bearer abc"}, "abc"),
        ({"authorization": "Basic abc"}, None),
        ({"authorization": "Bearer "}, None),
        ({"authorization": "Bearer a b"}, None),
        ({"authorization": "Bearer " + "x" * 9000}, None),
        ({"accept": "text/plain"}, None),
        ({}, None),
    ],
)
def test_bearer_token_parsing(
    header: dict[str, str], expected: str | None
) -> None:
    assert bearer_token(header) == expected


async def test_token_is_bound_to_one_task_and_one_mcp_server() -> None:
    settings = McpSettings(server_name="docs-mcp")
    credentials = DelegatedCredentials(settings)
    binding = set_request_token("task-1", "caller-token")
    try:
        headers = await credentials.headers("task-1")
        assert current_request_token("task-1") == "caller-token"
        assert current_request_token("task-2") is None
    finally:
        reset_request_token(binding)

    assert current_request_token("task-1") is None
    payload = json.loads(headers[MCP_HEADERS_HEADER])
    assert payload == {
        "docs-mcp": {"Authorization": "Bearer caller-token"}
    }


async def test_wrong_task_has_no_token() -> None:
    settings = McpSettings(server_name="docs-mcp")
    credentials = DelegatedCredentials(settings)
    binding = set_request_token("task-1", "caller-token")
    try:
        with pytest.raises(LcoreError) as caught:
            await credentials.headers("task-2")
    finally:
        reset_request_token(binding)

    assert caught.value.kind is LcoreErrorKind.AUTH_ERROR
    assert build_credentials(settings) is not None
