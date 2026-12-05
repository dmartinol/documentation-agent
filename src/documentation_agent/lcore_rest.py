"""REST transport for LCORE retrieval with provenance documents.

LCORE's ``POST /v1/query`` returns ``referenced_documents``, which the A2A
path does not, and ``tool_results``, which is the only place MCP answers
expose their documents. The transport is selected once at startup and never
merged with the A2A client. Requests carry the query plus, when the deployment
configures an external MCP source, an opaque ``MCP-HEADERS`` credential that
LCORE relays to that one server. No conversation ID, model, provider,
vector-store, or source-selection field is ever sent.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Sequence
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from knowledge_agent.config import Settings
from knowledge_agent.lcore_client import (
    EvidenceKey,
    LcoreError,
    LcoreErrorKind,
    LcoreEvidence,
    LcoreResult,
    evidence_key,
)
from knowledge_agent.mcp_auth import build_credentials

logger = logging.getLogger(__name__)

QUERY_PATH = "/v1/query"
EMPTY_ANSWER_MESSAGE = "LCORE returned an empty answer"
MCP_EVIDENCE_PER_CALL = 10
EVIDENCE_LIMIT = 50
MCP_CONTENT_DEPTH = 6
MAX_URL_CHARS = 2048
MAX_TITLE_CHARS = 300
_URL_KEYS = ("url", "doc_url", "link", "href")
_TITLE_KEYS = ("title", "doc_title", "name")


class _ReferencedDocument(BaseModel):
    """One document reference from the LCORE query response."""

    model_config = ConfigDict(extra="ignore")

    doc_url: str | None = None
    doc_title: str | None = None
    source: str | None = None
    document_id: str | None = None


class _ToolCall(BaseModel):
    """One summarized tool call from the LCORE query response."""

    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    name: str | None = None
    args: dict[str, Any] | None = None
    type: str | None = None


class _ToolResult(BaseModel):
    """One summarized tool result from the LCORE query response."""

    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    status: str | None = None
    content: str | None = None
    type: str | None = None


class _QueryResponse(BaseModel):
    """Bounded view of the LCORE query response."""

    model_config = ConfigDict(extra="ignore")

    response: str
    referenced_documents: list[_ReferencedDocument] | None = None
    tool_calls: list[_ToolCall] | None = None
    tool_results: list[_ToolResult] | None = None
    truncated: bool = False


class RestLcoreClient:
    """Query LCORE's REST endpoint for answer text and referenced documents."""

    def __init__(
        self,
        settings: Settings,
        *,
        httpx_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._owns_http_client = httpx_client is None
        self._http = httpx_client or httpx.AsyncClient(
            timeout=httpx.Timeout(settings.workflow.upstream_timeout_seconds)
        )
        self._mcp_auth = build_credentials(
            settings.mcp_auth, httpx_client=self._http
        )

    async def search(self, query: str) -> LcoreResult:
        """Send one query to LCORE and normalize its referenced documents."""
        text = query.strip()
        if not text:
            raise ValueError("query must not be empty")

        url = f"{self._settings.lcore_rest_url}{QUERY_PATH}"
        headers = await self._mcp_auth.headers() if self._mcp_auth else {}
        if headers:
            _validate_credential_destination(url)
        try:
            response = await self._http.post(
                url, json={"query": text}, headers=headers
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise LcoreError(
                LcoreErrorKind.TIMEOUT, "LCORE request timed out"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise LcoreError(
                LcoreErrorKind.HTTP_ERROR,
                f"LCORE HTTP error {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from exc
        except httpx.RequestError as exc:
            raise LcoreError(
                LcoreErrorKind.HTTP_ERROR, "LCORE request failed"
            ) from exc

        body = _parse_body(response)
        answer = body.response.strip()
        if not answer:
            raise LcoreError(
                LcoreErrorKind.INVALID_RESPONSE, EMPTY_ANSWER_MESSAGE
            )

        evidence = _merge_evidence(
            _documents_to_evidence(body.referenced_documents or ()),
            _mcp_to_evidence(body.tool_calls or (), body.tool_results or ()),
        )
        status = "available" if evidence else "none"
        truncated = body.truncated
        limit = self._settings.workflow.max_material_chars
        if len(answer) > limit:
            answer = answer[:limit].rstrip()
            truncated = True
        logger.info(
            "LCORE REST retrieval: url=%s documents=%d evidence_status=%s "
            "truncated=%s mcp_auth=%s",
            url,
            len(evidence),
            status,
            truncated,
            self._settings.mcp_auth.server_name
            if self._settings.mcp_auth.configured
            else "unset",
        )
        return LcoreResult(
            text=answer,
            task_id=None,
            context_id=None,
            evidence=evidence,
            evidence_status=status,
            truncated=truncated,
        )

    async def aclose(self) -> None:
        """Close the HTTP client when this instance created it."""
        if self._mcp_auth is not None:
            await self._mcp_auth.aclose()
        if self._owns_http_client:
            await self._http.aclose()


def _parse_body(response: httpx.Response) -> _QueryResponse:
    try:
        payload = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LcoreError(
            LcoreErrorKind.INVALID_RESPONSE,
            "LCORE returned an invalid JSON response",
        ) from exc
    try:
        return _QueryResponse.model_validate(payload)
    except ValidationError as exc:
        raise LcoreError(
            LcoreErrorKind.INVALID_RESPONSE,
            "LCORE returned an invalid query response",
        ) from exc


def _documents_to_evidence(
    documents: Sequence[_ReferencedDocument] | Iterable[_ReferencedDocument],
) -> tuple[LcoreEvidence, ...]:
    items: list[LcoreEvidence] = []
    seen: set[EvidenceKey] = set()
    for document in documents:
        evidence = LcoreEvidence(
            kind="document",
            source=_clean(document.source),
            document_id=_clean(document.document_id),
            url=_clean(document.doc_url),
            title=_clean(document.doc_title),
            support="retrieved",
        )
        if not any((evidence.document_id, evidence.url, evidence.title)):
            continue
        key = evidence_key(evidence)
        if key in seen:
            continue
        seen.add(key)
        items.append(evidence)
    return tuple(items)


def _clean(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _merge_evidence(
    *groups: Iterable[LcoreEvidence],
) -> tuple[LcoreEvidence, ...]:
    """Union evidence from several sources without losing one MCP document."""
    items: list[LcoreEvidence] = []
    seen: set[EvidenceKey] = set()
    for group in groups:
        for evidence in group:
            key = evidence_key(evidence)
            if key in seen:
                continue
            seen.add(key)
            items.append(evidence)
            if len(items) >= EVIDENCE_LIMIT:
                return tuple(items)
    return tuple(items)


def _mcp_to_evidence(
    calls: Sequence[_ToolCall],
    results: Sequence[_ToolResult],
) -> tuple[LcoreEvidence, ...]:
    """Derive traceable documents from LCORE's summarized MCP tool output.

    Nothing is invented: a result becomes evidence only when its content
    carries a document URL, or when the call fetched an explicit URL.
    """
    calls_by_id = {
        call.id: call for call in calls if isinstance(call.id, str) and call.id
    }
    items: list[LcoreEvidence] = []
    for result in results:
        if (result.type or "") != "mcp_call":
            continue
        if (result.status or "").lower() not in {"success", "completed"}:
            continue
        call = calls_by_id.get(result.id or "")
        source = _clean(str((call.args or {}).get("server_label") or "")) if call else None
        harvested = _documents_for_result(call, result.content)
        for url, title in harvested[:MCP_EVIDENCE_PER_CALL]:
            items.append(
                LcoreEvidence(
                    kind="document",
                    source=source,
                    document_id=url,
                    url=url,
                    title=title,
                    support="retrieved",
                )
            )
    return tuple(items)


def _documents_for_result(
    call: _ToolCall | None, content: str | None
) -> list[tuple[str, str | None]]:
    """Return the documents a single MCP tool result proves was retrieved."""
    if call is not None:
        args = call.args or {}
        fetched = args.get("url")
        name = (call.name or "").lower()
        if "fetch" in name and isinstance(fetched, str):
            url = _clean_url(fetched)
            if url:
                return [(url, _markdown_title(content))]
    payload = _load_json(content)
    if payload is None:
        return []
    documents: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    _collect_documents(payload, documents, seen, depth=0)
    return documents


def _load_json(content: str | None) -> Any:
    if not isinstance(content, str) or not content.strip():
        return None
    try:
        return json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _collect_documents(
    node: Any,
    documents: list[tuple[str, str | None]],
    seen: set[str],
    *,
    depth: int,
) -> None:
    if depth > MCP_CONTENT_DEPTH or len(documents) >= MCP_EVIDENCE_PER_CALL:
        return
    if isinstance(node, dict):
        url = _clean_url(_first_text(node, _URL_KEYS))
        if url and url not in seen:
            seen.add(url)
            documents.append((url, _first_text(node, _TITLE_KEYS)))
        for value in node.values():
            _collect_documents(value, documents, seen, depth=depth + 1)
        return
    if isinstance(node, list):
        for item in node:
            _collect_documents(item, documents, seen, depth=depth + 1)


def _first_text(node: dict[str, Any], keys: Sequence[str]) -> str | None:
    for key in keys:
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            cleaned = value.strip()
            return cleaned[:MAX_TITLE_CHARS] if key in _TITLE_KEYS else cleaned
    return None


def _clean_url(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > MAX_URL_CHARS:
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    return cleaned


def _validate_credential_destination(url: str) -> None:
    """Require TLS when sending an MCP bearer to a non-loopback LCORE URL."""
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
    except ValueError:
        hostname = None
        parsed = None

    if not hostname or parsed is None:
        raise LcoreError(
            LcoreErrorKind.AUTH_ERROR,
            "refusing to send MCP credentials to an invalid LCORE URL",
        )

    normalized_host = hostname.rstrip(".").lower()
    loopback = normalized_host == "localhost"
    if not loopback:
        try:
            loopback = ip_address(normalized_host).is_loopback
        except ValueError:
            loopback = False
    if parsed.scheme.lower() != "https" and not (
        parsed.scheme.lower() == "http" and loopback
    ):
        raise LcoreError(
            LcoreErrorKind.AUTH_ERROR,
            "refusing to send MCP credentials over a non-HTTPS LCORE URL",
        )


def _markdown_title(content: str | None) -> str | None:
    """Use a fetched page's first Markdown heading as its title."""
    if not isinstance(content, str):
        return None
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped[2:].strip()
            if title:
                return title[:MAX_TITLE_CHARS]
    return None
