from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from knowledge_agent.config import A2ACallerAuthSettings
from knowledge_agent.token_auth import (
    InsufficientTokenScope,
    IntrospectionUnavailable,
    InvalidAccessToken,
    SSOIntrospector,
)


def _settings(**overrides: object) -> A2ACallerAuthSettings:
    values: dict[str, object] = {
        "introspection_url": "https://sso.test/introspect",
        "client_id": "introspection-client",
        "client_secret": SecretStr("introspection-secret"),
        "audience": "api.graphql",
        "required_scope": "api.graphql",
    }
    values.update(overrides)
    return A2ACallerAuthSettings(**values)


async def test_active_documentation_token_is_accepted() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "active": True,
                "aud": ["api.graphql"],
                "scope": "openid api.graphql",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        introspector = SSOIntrospector(_settings(), http_client=http)
        await introspector.validate("caller-access-token")

    assert len(requests) == 1
    assert requests[0].url == "https://sso.test/introspect"
    assert requests[0].headers["authorization"].startswith("Basic ")
    assert requests[0].read().decode() == (
        "token=caller-access-token&token_type_hint=access_token"
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"active": False, "aud": "api.graphql", "scope": "api.graphql"},
        {"active": True, "aud": "another-api", "scope": "api.graphql"},
        {"active": True, "scope": "api.graphql"},
    ],
)
async def test_inactive_or_wrong_audience_tokens_are_rejected(payload: dict) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    ) as http:
        introspector = SSOIntrospector(_settings(), http_client=http)
        with pytest.raises(InvalidAccessToken):
            await introspector.validate("caller-access-token")


async def test_active_token_without_required_scope_is_rejected() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"active": True, "aud": "api.graphql", "scope": "openid"}
            )
        )
    ) as http:
        introspector = SSOIntrospector(_settings(), http_client=http)
        with pytest.raises(InsufficientTokenScope):
            await introspector.validate("caller-access-token")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(200, text="not-json"),
        httpx.Response(200, json=[]),
    ],
)
async def test_bad_introspection_responses_fail_closed(response: httpx.Response) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: response)
    ) as http:
        introspector = SSOIntrospector(_settings(), http_client=http)
        with pytest.raises(IntrospectionUnavailable):
            await introspector.validate("caller-access-token")


async def test_network_failure_is_reported_without_echoing_the_token() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        introspector = SSOIntrospector(_settings(), http_client=http)
        with pytest.raises(IntrospectionUnavailable) as caught:
            await introspector.validate("never-log-this-token")

    assert "never-log-this-token" not in str(caught.value)
