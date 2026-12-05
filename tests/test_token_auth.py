from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from documentation_agent.config import A2ACallerAuthSettings
from documentation_agent.token_auth import (
    DisallowedTokenScope,
    InsufficientTokenScope,
    IntrospectionUnavailable,
    InvalidAccessToken,
    OAuthIntrospector,
)


def _settings(**overrides: object) -> A2ACallerAuthSettings:
    values: dict[str, Any] = {
        "issuer": "https://issuer.test",
        "introspection_url": "https://issuer.test/introspect",
        "client_id": "introspection-client",
        "client_secret": SecretStr("introspection-secret"),
        "audience": "documentation-api",
        "required_scopes": "docs:read docs:search",
    }
    values.update(overrides)
    return A2ACallerAuthSettings(**values)


async def test_active_token_with_required_claims_is_accepted() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "active": True,
                "iss": "https://issuer.test",
                "aud": ["documentation-api"],
                "scope": "openid docs:read docs:search",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        introspector = OAuthIntrospector(_settings(), http_client=http)
        await introspector.validate("caller-access-token")

    assert len(requests) == 1
    assert requests[0].url == "https://issuer.test/introspect"
    assert requests[0].headers["authorization"].startswith("Basic ")
    assert requests[0].read().decode() == (
        "token=caller-access-token&token_type_hint=access_token"
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"active": False, "iss": "https://issuer.test", "aud": "documentation-api", "scope": "docs:read"},
        {"active": True, "iss": "https://other.test", "aud": "documentation-api", "scope": "docs:read"},
        {"active": True, "iss": "https://issuer.test", "aud": "another-api", "scope": "docs:read"},
        {"active": True, "iss": "https://issuer.test", "scope": "docs:read"},
    ],
)
async def test_wrong_issuer_or_audience_is_rejected(payload: dict[str, object]) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    ) as http:
        introspector = OAuthIntrospector(
            _settings(required_scopes="docs:read"), http_client=http
        )
        with pytest.raises(InvalidAccessToken):
            await introspector.validate("caller-access-token")


async def test_missing_required_scope_is_rejected() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "active": True,
                    "iss": "https://issuer.test",
                    "aud": "documentation-api",
                    "scope": "openid docs:read",
                },
            )
        )
    ) as http:
        introspector = OAuthIntrospector(_settings(), http_client=http)
        with pytest.raises(InsufficientTokenScope):
            await introspector.validate("caller-access-token")


async def test_optional_allowlist_rejects_extra_scopes() -> None:
    settings = _settings(allowed_scopes="docs:read docs:search")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={
                    "active": True,
                    "iss": "https://issuer.test",
                    "aud": "documentation-api",
                    "scope": "docs:read docs:search unexpected",
                },
            )
        )
    ) as http:
        introspector = OAuthIntrospector(settings, http_client=http)
        with pytest.raises(DisallowedTokenScope):
            await introspector.validate("caller-access-token")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(200, text="not-json"),
        httpx.Response(200, json=[]),
    ],
)
async def test_bad_introspection_responses_fail_closed(
    response: httpx.Response,
) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: response)
    ) as http:
        introspector = OAuthIntrospector(_settings(), http_client=http)
        with pytest.raises(IntrospectionUnavailable):
            await introspector.validate("caller-access-token")


async def test_network_failure_is_reported_without_echoing_the_token() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        introspector = OAuthIntrospector(_settings(), http_client=http)
        with pytest.raises(IntrospectionUnavailable) as caught:
            await introspector.validate("never-log-this-token")

    assert "never-log-this-token" not in str(caught.value)
