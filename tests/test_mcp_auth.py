from __future__ import annotations

import json
from typing import Any, cast
from urllib.parse import quote

import httpx
import pytest
from pydantic import SecretStr

from knowledge_agent.config import (
    ConfigError,
    McpAuthMode,
    McpAuthSettings,
    Settings,
)
from knowledge_agent.errors import LcoreError, LcoreErrorKind
from knowledge_agent.mcp_auth import (
    MCP_HEADERS_HEADER,
    DelegatedCredentials,
    McpTokenProvider,
    bearer_token,
    build_credentials,
    current_request_token,
    reset_request_token,
    set_request_token,
)


def _settings(**overrides: Any) -> McpAuthSettings:
    values: dict[str, Any] = {
        "server_name": "rh-docs",
        "token_url": "https://auth.test/token",
        "client_id": "client-1",
        "resource": "https://mcp.test/mcp",
        "refresh_token": "refresh-1",
    }
    values.update(overrides)
    return McpAuthSettings(**values)


class FakeAuth:
    def __init__(self, **overrides: Any) -> None:
        self.body: dict[str, Any] = {
            "access_token": "token-1",
            "expires_in": 300,
            **overrides,
        }
        self.status = 200
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "invalid_grant"})
        return httpx.Response(200, json=self.body)


async def _provider(settings: McpAuthSettings, fake: FakeAuth):
    transport = httpx.MockTransport(fake.handler)
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(5))
    return McpTokenProvider(settings, httpx_client=http), http


async def test_no_headers_without_a_configured_server() -> None:
    provider = McpTokenProvider(McpAuthSettings())

    assert await provider.headers() == {}


async def test_refresh_returns_the_lcore_header() -> None:
    fake = FakeAuth()
    provider, http = await _provider(_settings(), fake)
    async with http:
        headers = await provider.headers()

    payload = json.loads(headers["MCP-HEADERS"])
    assert payload == {"rh-docs": {"Authorization": "Bearer token-1"}}
    form = fake.requests[0].content.decode()
    assert "grant_type=refresh_token" in form
    assert "refresh_token=refresh-1" in form
    assert "client_id=client-1" in form
    assert f"resource={quote('https://mcp.test/mcp', safe='')}" in form


async def test_scope_is_only_sent_when_configured() -> None:
    fake = FakeAuth()
    provider, http = await _provider(_settings(), fake)
    async with http:
        await provider.headers()
    assert "scope=" not in fake.requests[0].content.decode()

    scoped = FakeAuth()
    provider, http = await _provider(_settings(scope="offline_access"), scoped)
    async with http:
        await provider.headers()
    assert "scope=offline_access" in scoped.requests[0].content.decode()


async def test_the_access_token_is_cached() -> None:
    fake = FakeAuth()
    now = [100.0]
    transport = httpx.MockTransport(fake.handler)
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(5))
    provider = McpTokenProvider(
        _settings(), httpx_client=http, clock=lambda: now[0]
    )
    async with http:
        await provider.headers()
        now[0] = 101.0
        await provider.headers()

    assert len(fake.requests) == 1


async def test_an_expired_token_is_refreshed() -> None:
    fake = FakeAuth(expires_in=30)
    now = [100.0]
    transport = httpx.MockTransport(fake.handler)
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(5))
    provider = McpTokenProvider(
        _settings(expiry_skew_seconds=60), httpx_client=http, clock=lambda: now[0]
    )
    async with http:
        await provider.headers()
        now[0] = 200.0
        await provider.headers()

    assert len(fake.requests) == 2


async def test_refresh_failure_is_an_auth_error() -> None:
    fake = FakeAuth()
    fake.status = 400
    provider, http = await _provider(_settings(), fake)
    async with http:
        with pytest.raises(LcoreError) as caught:
            await provider.headers()

    assert caught.value.kind is LcoreErrorKind.AUTH_ERROR
    assert caught.value.status_code == 400
    assert "refresh-1" not in str(caught.value)
    assert "token-1" not in str(caught.value)


async def test_invalid_json_is_an_auth_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=httpx.Timeout(5)
    )
    provider = McpTokenProvider(_settings(), httpx_client=http)
    async with http:
        with pytest.raises(LcoreError) as caught:
            await provider.headers()

    assert caught.value.kind is LcoreErrorKind.AUTH_ERROR


async def test_missing_access_token_is_an_auth_error() -> None:
    fake = FakeAuth(access_token="")
    provider, http = await _provider(_settings(), fake)
    async with http:
        with pytest.raises(LcoreError) as caught:
            await provider.headers()

    assert caught.value.kind is LcoreErrorKind.AUTH_ERROR


def test_a_server_name_requires_credentials() -> None:
    with pytest.raises(ValueError, match="MCP_AUTH_CLIENT_ID"):
        McpAuthSettings(
            server_name="rh-docs", refresh_token=SecretStr("refresh-1")
        )


def test_partial_configuration_fails_at_startup() -> None:
    with pytest.raises(ConfigError, match="MCP_AUTH_REFRESH_TOKEN"):
        Settings.from_env({"MCP_AUTH_SERVER_NAME": "rh-docs"})


async def test_delegate_forwards_the_callers_token() -> None:
    settings = _settings(mode="delegate")
    credentials = DelegatedCredentials(settings)
    binding = set_request_token("caller-token")
    try:
        headers = await credentials.headers()
    finally:
        reset_request_token(binding)

    payload = json.loads(headers[MCP_HEADERS_HEADER])
    assert payload == {"rh-docs": {"Authorization": "Bearer caller-token"}}
    assert current_request_token() is None


async def test_delegate_without_a_token_fails_closed() -> None:
    credentials = DelegatedCredentials(_settings(mode="delegate"))

    with pytest.raises(LcoreError) as excinfo:
        await credentials.headers()

    assert excinfo.value.kind is LcoreErrorKind.AUTH_ERROR
    assert "caller-token" not in str(excinfo.value)


def test_delegate_mode_needs_no_refresh_token() -> None:
    settings = McpAuthSettings(
        mode=McpAuthMode.DELEGATE, server_name="rh-docs"
    )

    assert settings.configured
    assert settings.requires_caller_token


def test_service_mode_still_requires_credentials() -> None:
    with pytest.raises(ValueError):
        McpAuthSettings(mode=McpAuthMode.SERVICE, server_name="rh-docs")


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ValueError):
        McpAuthSettings(mode=cast(Any, "caller"), server_name="rh-docs")


def test_build_credentials_selects_the_configured_source() -> None:
    assert build_credentials(McpAuthSettings()) is None
    assert isinstance(
        build_credentials(
            McpAuthSettings(mode=McpAuthMode.DELEGATE, server_name="rh-docs")
        ),
        DelegatedCredentials,
    )
    assert isinstance(build_credentials(_settings()), McpTokenProvider)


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


def test_settings_read_the_mode_from_the_environment() -> None:
    settings = Settings.from_env(
        {
            "MCP_AUTH_MODE": "delegate",
            "MCP_AUTH_SERVER_NAME": "rh-docs",
            "SSO_INTROSPECTION_CLIENT_ID": "introspection-client",
            "SSO_INTROSPECTION_CLIENT_SECRET": "introspection-secret",
        }
    )

    assert settings.mcp_auth.mode is McpAuthMode.DELEGATE
