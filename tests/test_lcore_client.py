from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from documentation_agent.config import Settings
from documentation_agent.lcore_client import (
    LcoreClient,
    LcoreError,
    LcoreErrorKind,
)
from documentation_agent.mcp_auth import reset_request_token, set_request_token


@pytest.fixture
def settings() -> Settings:
    return Settings.from_env(
        {
            "AGENT_ENV": "dev",
            "AUTH_MODE": "none",
            "LCORE_AGENT_CARD_URL": (
                "http://lcore.test/.well-known/agent-card.json"
            ),
            "WORKFLOW_UPSTREAM_TIMEOUT_SECONDS": "30",
            "WORKFLOW_TASK_DEADLINE_SECONDS": "60",
        }
    )


def _card_payload(
    *,
    protocol_version: str = "0.3.0",
    preferred_transport: str = "JSONRPC",
    url: str = "http://lcore.test/a2a",
) -> dict[str, Any]:
    return {
        "name": "Test LCORE",
        "description": "Test documentation service",
        "url": url,
        "version": "0.1.0",
        "protocolVersion": protocol_version,
        "preferredTransport": preferred_transport,
        "capabilities": {
            "streaming": True,
            "pushNotifications": False,
            "stateTransitionHistory": False,
        },
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "security": [],
        "securitySchemes": {},
        "skills": [
            {
                "id": "documentation",
                "name": "Documentation",
                "description": "Answers questions",
                "tags": ["test"],
                "inputModes": ["text/plain"],
                "outputModes": ["text/plain"],
            }
        ],
    }


def _task_result(
    *,
    state: str = "completed",
    text: str = "answer",
    artifacts: list[dict[str, Any]] | None = None,
    context_id: str = "ctx-1",
) -> dict[str, Any]:
    if artifacts is None:
        artifacts = [
            {
                "artifactId": "artifact-1",
                "parts": [{"kind": "text", "text": text}],
            }
        ]
    return {
        "id": "task-1",
        "contextId": context_id,
        "kind": "task",
        "status": {"state": state},
        "artifacts": artifacts,
    }


def _rpc_result(result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": "ignored", "result": result}


class FakeLcore:
    def __init__(
        self,
        *,
        card: dict[str, Any] | httpx.Response | None = None,
        rpc: dict[str, Any] | httpx.Response | None = None,
    ) -> None:
        self.card = card if card is not None else _card_payload()
        self.rpc = rpc if rpc is not None else _rpc_result(_task_result())
        self.card_requests = 0
        self.rpc_requests: list[dict[str, Any]] = []
        self.rpc_headers: list[httpx.Headers] = []
        self.rpc_urls: list[str] = []
        self.card_handler: Callable[[httpx.Request], httpx.Response] | None = (
            None
        )
        self.rpc_handler: Callable[[httpx.Request], httpx.Response] | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/agent-card.json":
            self.card_requests += 1
            if self.card_handler is not None:
                return self.card_handler(request)
            if isinstance(self.card, httpx.Response):
                return self.card
            return httpx.Response(200, json=self.card)
        if request.url.path == "/a2a":
            self.rpc_requests.append(json.loads(request.content))
            self.rpc_headers.append(request.headers)
            self.rpc_urls.append(str(request.url))
            if self.rpc_handler is not None:
                return self.rpc_handler(request)
            if isinstance(self.rpc, httpx.Response):
                return self.rpc
            return httpx.Response(200, json=self.rpc)
        return httpx.Response(404)


async def _search(
    settings: Settings,
    fake: FakeLcore,
    query: str = "what is a pod?",
):
    transport = httpx.MockTransport(fake.handler)
    async with httpx.AsyncClient(
        transport=transport, timeout=httpx.Timeout(5)
    ) as http:
        client = LcoreClient(settings, httpx_client=http)
        return await client.search(query)


async def test_search_discovers_card_and_sends_no_metadata(
    settings: Settings,
) -> None:
    fake = FakeLcore()

    result = await _search(settings, fake)

    assert result.text == "answer"
    assert result.task_id == "task-1"
    assert result.context_id == "ctx-1"
    assert fake.card_requests == 1
    body = fake.rpc_requests[0]
    assert body["method"] == "message/send"
    params = body["params"]
    assert "metadata" not in params
    assert "metadata" not in params["message"]
    assert params["message"]["parts"][0]["text"] == "what is a pod?"
    assert params["configuration"]["blocking"] is True
    assert params["configuration"]["acceptedOutputModes"] == ["text/plain"]
    assert "mcp-headers" not in fake.rpc_headers[0]
    encoded = json.dumps(body)
    for banned in ("model", "provider", "vector_store_ids"):
        assert banned not in encoded


async def test_mcp_headers_are_sent_on_the_a2a_call() -> None:
    settings = Settings.from_env(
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
            "LCORE_AGENT_CARD_URL": (
                "http://lcore.test/.well-known/agent-card.json"
            ),
            "MCP_SERVER_NAME": "rh-docs",
        }
    )
    fake = FakeLcore()
    transport = httpx.MockTransport(fake.handler)
    async with httpx.AsyncClient(
        transport=transport, timeout=httpx.Timeout(5)
    ) as http:
        client = LcoreClient(settings, httpx_client=http)
        binding = set_request_token("task-1", "caller-token")
        try:
            await client.search("what is a pod?", task_id="task-1")
            await client.search("what is a route?", task_id="task-1")
        finally:
            reset_request_token(binding)

    for headers in fake.rpc_headers:
        payload = json.loads(headers["MCP-HEADERS"])
        assert payload == {
            "rh-docs": {"Authorization": "Bearer caller-token"}
        }


async def test_card_discovery_logs_the_reference_used(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeLcore()
    transport = httpx.MockTransport(fake.handler)

    with caplog.at_level(logging.INFO, logger="documentation_agent.lcore_client"):
        async with httpx.AsyncClient(transport=transport) as http:
            await LcoreClient(settings, httpx_client=http).search("what is a pod?")

    text = caplog.text
    assert "name=Test LCORE" in text
    assert "version=0.1.0" in text
    assert "url=http://lcore.test/a2a" in text


async def test_loopback_card_endpoint_is_reached_through_the_configured_host(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeLcore(card=_card_payload(url="http://localhost:8080/a2a"))
    transport = httpx.MockTransport(fake.handler)

    with caplog.at_level(logging.INFO, logger="documentation_agent.lcore_client"):
        async with httpx.AsyncClient(transport=transport) as http:
            await LcoreClient(settings, httpx_client=http).search("what is a pod?")

    assert fake.rpc_urls == ["http://lcore.test/a2a"]
    assert "url=http://localhost:8080/a2a" in caplog.text
    assert "url=http://lcore.test/a2a" in caplog.text


async def test_published_card_endpoint_is_used_unchanged(
    settings: Settings,
) -> None:
    fake = FakeLcore(card=_card_payload(url="http://other-host:9000/a2a"))

    await _search(settings, fake)

    assert fake.rpc_urls == ["http://other-host:9000/a2a"]


async def test_each_search_starts_a_fresh_context(
    settings: Settings,
) -> None:
    fake = FakeLcore()
    transport = httpx.MockTransport(fake.handler)
    async with httpx.AsyncClient(transport=transport) as http:
        client = LcoreClient(settings, httpx_client=http)
        await client.search("first")
        await client.search("second")

    assert fake.card_requests == 1
    assert "contextId" not in fake.rpc_requests[0]["params"]["message"]
    assert "contextId" not in fake.rpc_requests[1]["params"]["message"]
    assert "metadata" not in fake.rpc_requests[1]["params"]


@pytest.mark.parametrize(
    ("card", "expected_kind"),
    [
        (_card_payload(protocol_version="0.2.0"), LcoreErrorKind.PROTOCOL_UNSUPPORTED),
        (_card_payload(preferred_transport="GRPC"), LcoreErrorKind.PROTOCOL_UNSUPPORTED),
    ],
)
async def test_incompatible_card_is_rejected_before_rpc(
    settings: Settings,
    card: dict[str, Any],
    expected_kind: LcoreErrorKind,
) -> None:
    fake = FakeLcore(card=card)

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is expected_kind
    assert fake.rpc_requests == []


async def test_jsonrpc_error_is_normalized(settings: Settings) -> None:
    fake = FakeLcore(
        rpc={
            "jsonrpc": "2.0",
            "id": "ignored",
            "error": {"code": -32603, "message": "Model not found"},
        }
    )

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.JSONRPC_ERROR
    assert exc_info.value.rpc_code == -32603


async def test_http_error_is_normalized(settings: Settings) -> None:
    fake = FakeLcore(rpc=httpx.Response(500, json={"detail": "boom"}))

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.HTTP_ERROR
    assert exc_info.value.status_code == 500


async def test_timeout_is_normalized(settings: Settings) -> None:
    fake = FakeLcore()

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow upstream", request=request)

    fake.rpc_handler = timeout

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.TIMEOUT


async def test_failed_task_is_normalized(settings: Settings) -> None:
    fake = FakeLcore(
        rpc=_rpc_result(_task_result(state="failed", artifacts=[]))
    )

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.TASK_NOT_COMPLETED
    assert exc_info.value.task_state == "failed"


async def test_auth_required_task_is_normalized_as_authorization_failure(
    settings: Settings,
) -> None:
    fake = FakeLcore(
        rpc=_rpc_result(_task_result(state="auth-required", artifacts=[]))
    )

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.AUTH_ERROR
    assert exc_info.value.task_state == "auth-required"


async def test_completed_task_without_text_is_invalid(
    settings: Settings,
) -> None:
    fake = FakeLcore(
        rpc=_rpc_result(
            _task_result(
                artifacts=[
                    {
                        "artifactId": "artifact-1",
                        "parts": [{"kind": "text", "text": "   "}],
                    }
                ]
            )
        )
    )

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.INVALID_RESPONSE


async def test_direct_message_response_is_normalized(settings: Settings) -> None:
    fake = FakeLcore(
        rpc=_rpc_result(
            {
                "kind": "message",
                "role": "agent",
                "messageId": "message-1",
                "contextId": "ctx-message",
                "parts": [{"kind": "text", "text": "direct answer"}],
            }
        )
    )

    result = await _search(settings, fake)

    assert result.text == "direct answer"
    assert result.task_id is None
    assert result.context_id == "ctx-message"
    assert result.evidence_status == "unavailable"


async def test_evidence_is_normalized_and_deduplicated(
    settings: Settings,
) -> None:
    chunk = {
        "content": "chunk text",
        "score": 0.42,
        "source": "okp",
        "attributes": {
            "chunk_id": "chunk-1",
            "document_id": "doc-1",
            "source": "okp",
            "title": "Document One",
        },
    }
    artifacts = [
        {
            "artifactId": "artifact-1",
            "parts": [{"kind": "text", "text": "answer"}],
            "metadata": {
                "referenced_documents": [
                    {
                        "doc_url": "https://docs.example/one",
                        "doc_title": "Document One",
                        "source": "okp",
                        "document_id": "doc-1",
                    }
                ],
                "rag_chunks": [chunk, chunk],
            },
        }
    ]
    fake = FakeLcore(rpc=_rpc_result(_task_result(artifacts=artifacts)))

    result = await _search(settings, fake)

    assert result.evidence_status == "available"
    assert len(result.evidence) == 2
    document = result.evidence[0]
    assert document.kind == "document"
    assert document.document_id == "doc-1"
    assert document.url == "https://docs.example/one"
    chunk_evidence = result.evidence[1]
    assert chunk_evidence.kind == "chunk"
    assert chunk_evidence.chunk_id == "chunk-1"
    assert chunk_evidence.score == pytest.approx(0.42)


async def test_empty_evidence_payload_is_none(settings: Settings) -> None:
    artifacts = [
        {
            "artifactId": "artifact-1",
            "parts": [{"kind": "text", "text": "answer"}],
            "metadata": {"referenced_documents": []},
        }
    ]
    fake = FakeLcore(rpc=_rpc_result(_task_result(artifacts=artifacts)))

    result = await _search(settings, fake)

    assert result.evidence == ()
    assert result.evidence_status == "none"


async def test_malformed_evidence_payload_is_unavailable(
    settings: Settings,
) -> None:
    artifacts = [
        {
            "artifactId": "artifact-1",
            "parts": [{"kind": "text", "text": "answer"}],
            "metadata": {"referenced_documents": [{"unexpected": "value"}]},
        }
    ]
    fake = FakeLcore(rpc=_rpc_result(_task_result(artifacts=artifacts)))

    result = await _search(settings, fake)

    assert result.evidence == ()
    assert result.evidence_status == "unavailable"


async def test_missing_evidence_and_inline_markers_are_preserved(
    settings: Settings,
) -> None:
    marker_text = "Answer <|/documentation/example|>"
    fake = FakeLcore(rpc=_rpc_result(_task_result(text=marker_text)))

    result = await _search(settings, fake)

    assert result.text == marker_text
    assert result.evidence == ()
    assert result.evidence_status == "unavailable"


async def test_card_http_error_is_card_unavailable(
    settings: Settings,
) -> None:
    fake = FakeLcore(card=httpx.Response(503, json={"detail": "down"}))

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.CARD_UNAVAILABLE
    assert exc_info.value.status_code == 503


async def test_malformed_card_is_invalid_response(
    settings: Settings,
) -> None:
    fake = FakeLcore(card=httpx.Response(200, text="not json"))

    with pytest.raises(LcoreError) as exc_info:
        await _search(settings, fake)

    assert exc_info.value.kind is LcoreErrorKind.INVALID_RESPONSE


def _envelope_artifacts(
    envelope: dict[str, Any], *, text: str = "answer"
) -> list[dict[str, Any]]:
    return [
        {
            "artifactId": "artifact-1",
            "parts": [{"kind": "text", "text": text}],
            "metadata": {"evidence": envelope},
        }
    ]


async def test_evidence_envelope_is_parsed(settings: Settings) -> None:
    envelope = {
        "schema_version": "1",
        "status": "available",
        "retrieved_by": "lcore",
        "documents": [
            {
                "source": "okp",
                "document_id": "doc-1",
                "title": "Document One",
                "url": "https://docs.example/one",
                "support": "retrieved",
            },
            {
                "source": "okp",
                "document_id": "doc-2",
                "title": "Document Two",
                "url": "https://docs.example/two",
                "support": "cited",
            },
        ],
    }
    fake = FakeLcore(
        rpc=_rpc_result(_task_result(artifacts=_envelope_artifacts(envelope)))
    )

    result = await _search(settings, fake)

    assert result.evidence_status == "available"
    assert [item.support for item in result.evidence] == ["retrieved", "cited"]
    first = result.evidence[0]
    assert first.source == "okp"
    assert first.document_id == "doc-1"
    assert first.title == "Document One"
    assert first.url == "https://docs.example/one"


@pytest.mark.parametrize("status", ["none", "unavailable", "not_configured"])
async def test_evidence_envelope_statuses_are_preserved(
    settings: Settings, status: str
) -> None:
    envelope = {
        "schema_version": "1",
        "status": status,
        "retrieved_by": "lcore",
        "documents": [],
    }
    fake = FakeLcore(
        rpc=_rpc_result(_task_result(artifacts=_envelope_artifacts(envelope)))
    )

    result = await _search(settings, fake)

    assert result.evidence == ()
    assert result.evidence_status == status


async def test_documents_deduplicate_on_source_and_document_id(
    settings: Settings,
) -> None:
    envelope = {
        "status": "available",
        "documents": [
            {
                "source": "okp",
                "document_id": "doc-1",
                "title": "Document One",
                "support": "retrieved",
            },
            {
                "source": "okp",
                "document_id": "doc-1",
                "title": "Document One (duplicate)",
                "support": "retrieved",
            },
            {
                "source": "other",
                "document_id": "doc-1",
                "title": "Same id, other source",
                "support": "retrieved",
            },
        ],
    }
    fake = FakeLcore(
        rpc=_rpc_result(_task_result(artifacts=_envelope_artifacts(envelope)))
    )

    result = await _search(settings, fake)

    assert len(result.evidence) == 2
    assert [(item.source, item.document_id) for item in result.evidence] == [
        ("okp", "doc-1"),
        ("other", "doc-1"),
    ]


async def test_legacy_references_have_no_support_marker(
    settings: Settings,
) -> None:
    artifacts = [
        {
            "artifactId": "artifact-1",
            "parts": [{"kind": "text", "text": "answer"}],
            "metadata": {
                "referenced_documents": [
                    {
                        "doc_url": "https://docs.example/one",
                        "doc_title": "Document One",
                        "source": "okp",
                        "document_id": "doc-1",
                    }
                ]
            },
        }
    ]
    fake = FakeLcore(rpc=_rpc_result(_task_result(artifacts=artifacts)))

    result = await _search(settings, fake)

    assert result.evidence_status == "available"
    assert result.evidence[0].support is None


async def test_material_is_truncated_to_the_configured_limit() -> None:
    settings = Settings.from_env(
        {
            "AGENT_ENV": "dev",
            "AUTH_MODE": "none",
            "LCORE_AGENT_CARD_URL": (
                "http://lcore.test/.well-known/agent-card.json"
            ),
            "WORKFLOW_MAX_MATERIAL_CHARS": "10",
        }
    )
    fake = FakeLcore(rpc=_rpc_result(_task_result(text="x" * 40)))

    result = await _search(settings, fake)

    assert result.text == "x" * 10
    assert result.truncated is True


async def test_material_within_the_limit_is_not_truncated(
    settings: Settings,
) -> None:
    fake = FakeLcore(rpc=_rpc_result(_task_result(text="short answer")))

    result = await _search(settings, fake)

    assert result.text == "short answer"
    assert result.truncated is False
