from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from documentation_agent.agent_card import build_agent_card
from documentation_agent.config import Settings
from documentation_agent.lcore_client import LcoreClient, LcoreResult
from documentation_agent.mcp_auth import current_request_token
from documentation_agent.server import build_search_client, create_app
from documentation_agent.token_auth import (
    DisallowedTokenScope,
    InsufficientTokenScope,
    InvalidAccessToken,
)


def _dev_settings() -> Settings:
    return Settings.from_env({"AGENT_ENV": "dev", "AUTH_MODE": "none"})


def _oauth_settings() -> Settings:
    return Settings.from_env(
        {
            "AGENT_ENV": "production",
            "AUTH_MODE": "oauth",
            "A2A_AUTH_ISSUER": "https://issuer.test",
            "A2A_AUTH_AUTHORIZATION_URL": "https://issuer.test/authorize",
            "A2A_AUTH_TOKEN_URL": "https://issuer.test/token",
            "A2A_AUTH_INTROSPECTION_URL": "https://issuer.test/introspect",
            "A2A_AUTH_CLIENT_ID": "client-id",
            "A2A_AUTH_CLIENT_SECRET": "client-secret",
            "A2A_AUTH_AUDIENCE": "documentation-api",
            "A2A_AUTH_REQUIRED_SCOPES": "docs:read",
            "MCP_SERVER_NAME": "docs-mcp",
        }
    )


@pytest.fixture
def app():
    return create_app(_dev_settings())


@pytest.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        yield client


def _message_send(text: str) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": "test-1",
        "method": "message/send",
        "params": {
            "message": {
                "kind": "message",
                "role": "user",
                "messageId": str(uuid.uuid4()),
                "parts": [{"kind": "text", "text": text}],
            }
        },
    }


def test_only_the_a2a_client_is_available() -> None:
    assert isinstance(build_search_client(_dev_settings()), LcoreClient)


class _TokenValidator:
    async def validate(self, token: str) -> None:
        if token == "invalid-token":
            raise InvalidAccessToken
        if token == "wrong-scope-token":
            raise InsufficientTokenScope
        if token == "disallowed-scope-token":
            raise DisallowedTokenScope


@pytest.mark.parametrize(
    "path", ["/.well-known/agent-card.json", "/.well-known/agent.json"]
)
async def test_agent_card_is_served(
    client: httpx.AsyncClient, path: str
) -> None:
    response = await client.get(path)

    assert response.status_code == 200
    card = response.json()
    assert card["name"] == "Documentation Agent"
    assert card["url"] == "http://127.0.0.1:8081/a2a"
    assert card["protocolVersion"] == "0.3.0"
    assert card["preferredTransport"] == "JSONRPC"
    assert card["security"] == []
    assert card["skills"][0]["id"] == "documentation-search"


async def test_health_reports_service_and_version(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/a2a/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_oauth_agent_card_advertises_scheme_and_dcr_extension() -> None:
    settings = _oauth_settings()
    settings = settings.model_copy(
        update={
            "a2a_auth": settings.a2a_auth.model_copy(
                update={
                    "dcr": settings.a2a_auth.dcr.model_copy(
                        update={
                            "enabled": True,
                            "extension_uri": "urn:agent:dcr",
                            "registration_endpoint": (
                                "https://issuer.test/register"
                            ),
                        }
                    )
                }
            )
        }
    )

    card = build_agent_card(settings).model_dump(by_alias=True)

    assert card["security"] == [{"oauth2": ["docs:read"]}]
    scheme = card["securitySchemes"]["oauth2"]
    assert scheme["type"] == "oauth2"
    flow = scheme["flows"]["authorizationCode"]
    assert flow["authorizationUrl"] == "https://issuer.test/authorize"
    assert flow["tokenUrl"] == "https://issuer.test/token"
    assert flow["scopes"] == {"docs:read": "Required caller authorization."}
    extension = card["capabilities"]["extensions"][0]
    assert extension["uri"] == "urn:agent:dcr"
    assert extension["params"] == {
        "registration_endpoint": "https://issuer.test/register"
    }


class _CapturingSearch:
    def __init__(self) -> None:
        self.calls = 0
        self.tokens: list[str | None] = []

    async def search(
        self, query: str, *, task_id: str | None = None
    ) -> LcoreResult:
        self.calls += 1
        self.tokens.append(current_request_token(task_id))
        return LcoreResult(
            text="LCORE answer",
            task_id="lcore-task",
            context_id="lcore-context",
            evidence=(),
            evidence_status="unavailable",
        )


def _two_step_model() -> FunctionModel:
    steps = [
        ModelResponse(
            parts=[ToolCallPart("search_documentation", {"query": "routes"})]
        ),
        ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result_DocumentationAnswer",
                    {
                        "kind": "answer",
                        "answer": "A route maps a host.",
                        "gaps": [],
                    },
                )
            ]
        ),
    ]

    async def run(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        return steps.pop(0)

    return FunctionModel(run)


def _oauth_app(search: _CapturingSearch):
    return create_app(
        _oauth_settings(),
        search_client=search,
        model=_two_step_model(),
        token_validator=_TokenValidator(),
    )


async def _post(app, text: str, *, token: str | None = None) -> httpx.Response:
    headers = {} if token is None else {"authorization": f"Bearer {token}"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        return await client.post(
            "/a2a", json=_message_send(text), headers=headers
        )


@pytest.mark.parametrize(
    ("token", "status", "authenticate"),
    [
        (None, 401, "Bearer"),
        ("invalid-token", 401, "Bearer"),
        ("wrong-scope-token", 403, 'Bearer error="insufficient_scope"'),
        ("disallowed-scope-token", 403, 'Bearer error="insufficient_scope"'),
    ],
)
async def test_invalid_tokens_fail_before_any_search(
    token: str | None, status: int, authenticate: str
) -> None:
    search = _CapturingSearch()

    response = await _post(
        _oauth_app(search), "How do routes work?", token=token
    )

    assert response.status_code == status
    assert response.headers["www-authenticate"] == authenticate
    assert search.calls == 0


async def test_valid_token_is_forwarded_to_the_search() -> None:
    search = _CapturingSearch()

    response = await _post(
        _oauth_app(search), "How do routes work?", token="caller-token"
    )

    assert response.status_code == 200
    assert search.calls == 1
    assert search.tokens == ["caller-token"]
