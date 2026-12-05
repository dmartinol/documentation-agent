import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from knowledge_agent.agent_card import build_agent_card
from knowledge_agent.config import Settings
from knowledge_agent.lcore_client import LcoreClient, LcoreResult
from knowledge_agent.lcore_rest import RestLcoreClient
from knowledge_agent.mcp_auth import current_request_token
from knowledge_agent.server import build_search_client, create_app
from knowledge_agent.token_auth import (
    InsufficientTokenScope,
    InvalidAccessToken,
)


@pytest.fixture
def app():
    return create_app(Settings.from_env({}))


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


def test_default_transport_is_a2a() -> None:
    assert isinstance(build_search_client(Settings.from_env({})), LcoreClient)


def test_rest_transport_is_selected() -> None:
    settings = Settings.from_env(
        {
            "LCORE_RETRIEVER": "rest",
            "LCORE_REST_URL": "http://lcore.test:8080",
        }
    )

    assert isinstance(build_search_client(settings), RestLcoreClient)


class _TokenValidator:
    async def validate(self, token: str) -> None:
        if token == "invalid-token":
            raise InvalidAccessToken
        if token == "wrong-scope-token":
            raise InsufficientTokenScope


@pytest.mark.parametrize(
    "path", ["/.well-known/agent-card.json", "/.well-known/agent.json"]
)
async def test_agent_card_is_served(client: httpx.AsyncClient, path: str) -> None:
    response = await client.get(path)

    assert response.status_code == 200
    card = response.json()
    assert card["name"] == "Knowledge Search Agent"
    assert card["url"] == "http://127.0.0.1:8081/a2a"
    assert card["protocolVersion"] == "0.3.0"
    assert card["preferredTransport"] == "JSONRPC"
    assert card["capabilities"]["streaming"] is False
    assert card["security"] == []
    assert card["skills"][0]["id"] == "knowledge-search"


async def test_health_reports_service_and_version(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/a2a/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_delegated_agent_card_advertises_the_oauth_scheme() -> None:
    settings = Settings.from_env(
        {
            "MCP_AUTH_MODE": "delegate",
            "MCP_AUTH_SERVER_NAME": "rh-docs",
            "SSO_INTROSPECTION_CLIENT_ID": "introspection-client",
            "SSO_INTROSPECTION_CLIENT_SECRET": "introspection-secret",
        }
    )

    card = build_agent_card(settings).model_dump(by_alias=True)

    assert card["security"] == [{"redhat_sso": ["api.graphql"]}]
    scheme = card["securitySchemes"]["redhat_sso"]
    assert scheme["type"] == "oauth2"
    flow = scheme["flows"]["authorizationCode"]
    assert flow["authorizationUrl"] == (
        "https://sso.redhat.com/auth/realms/redhat-external"
        "/protocol/openid-connect/auth"
    )
    assert flow["tokenUrl"] == (
        "https://sso.redhat.com/auth/realms/redhat-external"
        "/protocol/openid-connect/token"
    )
    assert "api.graphql" in flow["scopes"]


async def test_unknown_method_returns_jsonrpc_error(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/a2a", json={"jsonrpc": "2.0", "id": "x", "method": "tasks/bogus"}
    )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == -32601


async def test_invalid_params_return_jsonrpc_error(
    client: httpx.AsyncClient,
) -> None:
    payload = {"jsonrpc": "2.0", "id": "y", "method": "message/send", "params": {}}
    response = await client.post("/a2a", json=payload)

    assert response.status_code == 200
    assert response.json()["error"]["code"] == -32602


class _CapturingSearch:
    def __init__(self) -> None:
        self.calls = 0
        self.tokens: list[str | None] = []

    async def search(self, query: str) -> LcoreResult:
        self.calls += 1
        self.tokens.append(current_request_token())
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
            parts=[ToolCallPart("search_knowledge", {"query": "routes"})]
        ),
        ModelResponse(
            parts=[
                ToolCallPart(
                    "final_result_KnowledgeAnswer",
                    {"kind": "answer", "answer": "A route maps a host.", "gaps": []},
                )
            ]
        ),
    ]

    async def run(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return steps.pop(0)

    return FunctionModel(run)


def _delegate_app(search: _CapturingSearch):
    settings = Settings.from_env(
        {
            "MCP_AUTH_MODE": "delegate",
            "MCP_AUTH_SERVER_NAME": "rh-docs",
            "SSO_INTROSPECTION_CLIENT_ID": "test-introspector",
            "SSO_INTROSPECTION_CLIENT_SECRET": "test-secret",
        }
    )
    return create_app(
        settings,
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


async def test_a2a_without_a_token_fails_before_any_search() -> None:
    search = _CapturingSearch()

    response = await _post(_delegate_app(search), "How do routes work?")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert search.calls == 0


async def test_a2a_rejects_inactive_tokens_before_any_search() -> None:
    search = _CapturingSearch()

    response = await _post(
        _delegate_app(search), "How do routes work?", token="invalid-token"
    )

    assert response.status_code == 401
    assert search.calls == 0


async def test_a2a_rejects_tokens_without_documentation_scope() -> None:
    search = _CapturingSearch()

    response = await _post(
        _delegate_app(search), "How do routes work?", token="wrong-scope-token"
    )

    assert response.status_code == 403
    assert search.calls == 0


async def test_a2a_forwards_the_http_bearer_token_to_the_search() -> None:
    search = _CapturingSearch()

    response = await _post(
        _delegate_app(search), "How do routes work?", token="caller-token"
    )

    assert response.status_code == 200
    assert search.calls == 1
    assert search.tokens == ["caller-token"]
