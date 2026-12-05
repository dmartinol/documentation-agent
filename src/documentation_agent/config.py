"""Runtime configuration for the knowledge search agent."""

from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum
from typing import Self
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

DEFAULT_LCORE_AGENT_CARD_URL = "http://localhost:8080/.well-known/agent-card.json"
DEFAULT_LCORE_REST_URL = "http://localhost:8080"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8081
DEFAULT_MAX_ROUNDS = 2
DEFAULT_MAX_MATERIAL_CHARS = 12_000
DEFAULT_UPSTREAM_TIMEOUT_SECONDS = 90
DEFAULT_TASK_DEADLINE_SECONDS = 180
DEFAULT_MAX_CONCURRENT_TASKS = 4
DEFAULT_AGENT_LLM_TIMEOUT_SECONDS = 60
DEFAULT_AGENT_LLM_REQUEST_LIMIT = 6
DEFAULT_AGENT_LLM_TOTAL_TOKENS_LIMIT = 60_000
DEFAULT_AGENT_SKILLS_DIR = "skills"
DEFAULT_MCP_AUTH_TOKEN_URL = "https://mcp-auth.api.redhat.com/token"
DEFAULT_MCP_AUTH_RESOURCE = "https://docs-mcp.api.redhat.com/mcp"
DEFAULT_MCP_AUTH_TIMEOUT_SECONDS = 30
DEFAULT_MCP_AUTH_EXPIRY_SKEW_SECONDS = 60
DEFAULT_A2A_AUTH_INTROSPECTION_URL = (
    "https://sso.redhat.com/auth/realms/redhat-external"
    "/protocol/openid-connect/token/introspect"
)
DEFAULT_A2A_AUTH_AUTHORIZATION_URL = (
    "https://sso.redhat.com/auth/realms/redhat-external"
    "/protocol/openid-connect/auth"
)
DEFAULT_A2A_AUTH_TOKEN_URL = (
    "https://sso.redhat.com/auth/realms/redhat-external"
    "/protocol/openid-connect/token"
)
DEFAULT_A2A_AUTH_AUDIENCE = "api.graphql"
DEFAULT_A2A_AUTH_REQUIRED_SCOPE = "api.graphql"
DEFAULT_A2A_AUTH_TIMEOUT_SECONDS = 10


class RetrieverKind(StrEnum):
    """Configured retrieval transport for upstream LCORE calls."""

    A2A = "a2a"
    REST = "rest"


RETRIEVER_VALUES: frozenset[str] = frozenset(kind.value for kind in RetrieverKind)


class McpAuthMode(StrEnum):
    """Where the MCP access token comes from."""

    SERVICE = "service"
    DELEGATE = "delegate"


MCP_AUTH_MODES: frozenset[str] = frozenset(mode.value for mode in McpAuthMode)


def _normalize_mcp_auth_mode(value: object) -> McpAuthMode:
    cleaned = str(value).strip().lower()
    if cleaned not in MCP_AUTH_MODES:
        raise ValueError(
            f"MCP_AUTH_MODE must be 'service' or 'delegate', got {value!r}"
        )
    return McpAuthMode(cleaned)

_SOURCE_BASE_ENV_NAMES = {
    "source_base_internal": "SOURCE_BASE_INTERNAL_URL",
    "source_base_public": "SOURCE_BASE_PUBLIC_URL",
}


def _normalize_retriever(value: object) -> str:
    cleaned = str(value).strip().lower()
    if cleaned not in RETRIEVER_VALUES:
        raise ValueError(
            f"LCORE_RETRIEVER must be 'a2a' or 'rest', got {value!r}"
        )
    return cleaned


class ConfigError(ValueError):
    """Raised when the environment does not provide a usable configuration."""


def _require_http_url(value: str, name: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{name} must be an absolute http(s) URL, got {value!r}")
    return value


def _parse_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc


def _describe_errors(exc: ValidationError) -> str:
    details = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "configuration"
        details.append(f"{location}: {error['msg']}")
    return "; ".join(details)


class WorkflowLimits(BaseModel):
    """Bounded-workflow limits."""

    model_config = ConfigDict(frozen=True)

    max_rounds: int = Field(default=DEFAULT_MAX_ROUNDS)
    max_material_chars: int = Field(default=DEFAULT_MAX_MATERIAL_CHARS, ge=1)
    upstream_timeout_seconds: int = Field(default=DEFAULT_UPSTREAM_TIMEOUT_SECONDS, ge=1)
    task_deadline_seconds: int = Field(default=DEFAULT_TASK_DEADLINE_SECONDS, ge=1)
    max_concurrent_tasks: int = Field(default=DEFAULT_MAX_CONCURRENT_TASKS, ge=1)

    @model_validator(mode="after")
    def _rounds_allow_one_follow_up(self) -> Self:
        if not 1 <= self.max_rounds <= 2:
            raise ValueError(
                "WORKFLOW_MAX_ROUNDS must be 1 or 2: one initial search "
                "plus at most one follow-up"
            )
        return self

    @model_validator(mode="after")
    def _timeout_fits_deadline(self) -> Self:
        if self.upstream_timeout_seconds > self.task_deadline_seconds:
            raise ValueError(
                "WORKFLOW_UPSTREAM_TIMEOUT_SECONDS must not exceed "
                "WORKFLOW_TASK_DEADLINE_SECONDS"
            )
        return self


class AgentModelSettings(BaseModel):
    """Agent-owned OpenAI-compatible reasoning model configuration."""

    model_config = ConfigDict(frozen=True)

    base_url: str = ""
    model: str = ""
    api_key: SecretStr = SecretStr("")
    timeout_seconds: int = Field(
        default=DEFAULT_AGENT_LLM_TIMEOUT_SECONDS, ge=1
    )
    request_limit: int = Field(default=DEFAULT_AGENT_LLM_REQUEST_LIMIT, ge=1)
    total_tokens_limit: int = Field(
        default=DEFAULT_AGENT_LLM_TOTAL_TOKENS_LIMIT, ge=1
    )

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        return _require_http_url(cleaned.rstrip("/"), "AGENT_LLM_BASE_URL")

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        return value.strip()

    @property
    def configured(self) -> bool:
        return bool(
            self.base_url and self.model and self.api_key.get_secret_value()
        )


class McpAuthSettings(BaseModel):
    """Deployment-managed OAuth credentials for one MCP server behind LCORE.

    LCORE relays the header this agent supplies for exactly one configured MCP
    server, so the token never becomes part of the caller contract. An empty
    ``server_name`` disables the feature.
    """

    model_config = ConfigDict(frozen=True)

    mode: McpAuthMode = McpAuthMode.SERVICE
    server_name: str = ""
    token_url: str = DEFAULT_MCP_AUTH_TOKEN_URL
    client_id: str = ""
    resource: str = DEFAULT_MCP_AUTH_RESOURCE
    scope: str = ""
    refresh_token: SecretStr = SecretStr("")
    timeout_seconds: int = Field(default=DEFAULT_MCP_AUTH_TIMEOUT_SECONDS, ge=1)
    expiry_skew_seconds: int = Field(
        default=DEFAULT_MCP_AUTH_EXPIRY_SKEW_SECONDS, ge=0
    )

    @field_validator("server_name", "client_id", "scope")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("token_url")
    @classmethod
    def _validate_token_url(cls, value: str) -> str:
        return _require_http_url(value.strip().rstrip("/"), "MCP_AUTH_TOKEN_URL")

    @field_validator("resource")
    @classmethod
    def _validate_resource(cls, value: str) -> str:
        return _require_http_url(value.strip(), "MCP_AUTH_RESOURCE")

    @model_validator(mode="before")
    @classmethod
    def _normalize_mode(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        raw = data.get("mode")
        if raw is None:
            return data
        return {**data, "mode": _normalize_mcp_auth_mode(raw)}

    @model_validator(mode="after")
    def _server_name_requires_credentials(self) -> Self:
        if not self.server_name:
            return self
        if self.mode is McpAuthMode.DELEGATE:
            return self
        missing = [
            name
            for name, value in (
                ("MCP_AUTH_CLIENT_ID", self.client_id),
                ("MCP_AUTH_REFRESH_TOKEN", self.refresh_token.get_secret_value()),
            )
            if not value
        ]
        if missing:
            raise ValueError(
                f"MCP_AUTH_SERVER_NAME requires {', '.join(missing)}"
            )
        return self

    @property
    def configured(self) -> bool:
        return bool(self.server_name)

    @property
    def requires_caller_token(self) -> bool:
        """Whether every task must carry the caller's own access token."""
        return self.configured and self.mode is McpAuthMode.DELEGATE


class A2ACallerAuthSettings(BaseModel):
    """Red Hat SSO OAuth and introspection settings for delegated A2A."""

    model_config = ConfigDict(frozen=True)

    authorization_url: str = DEFAULT_A2A_AUTH_AUTHORIZATION_URL
    token_url: str = DEFAULT_A2A_AUTH_TOKEN_URL
    introspection_url: str = DEFAULT_A2A_AUTH_INTROSPECTION_URL
    client_id: str = ""
    client_secret: SecretStr = SecretStr("")
    audience: str = DEFAULT_A2A_AUTH_AUDIENCE
    required_scope: str = DEFAULT_A2A_AUTH_REQUIRED_SCOPE
    timeout_seconds: int = Field(default=DEFAULT_A2A_AUTH_TIMEOUT_SECONDS, ge=1)

    @field_validator("authorization_url", "token_url", "introspection_url")
    @classmethod
    def _validate_oauth_url(cls, value: str, info: ValidationInfo) -> str:
        env_names = {
            "authorization_url": "A2A_AUTH_AUTHORIZATION_URL",
            "token_url": "A2A_AUTH_TOKEN_URL",
            "introspection_url": "A2A_AUTH_INTROSPECTION_URL",
        }
        return _require_http_url(
            value.strip().rstrip("/"), env_names[info.field_name or ""]
        )

    @field_validator("client_id", "audience", "required_scope")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret.get_secret_value())


class Settings(BaseModel):
    """Environment-backed service configuration."""

    model_config = ConfigDict(frozen=True)

    host: str = DEFAULT_HOST
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)
    public_url: str = ""
    lcore_agent_card_url: str = DEFAULT_LCORE_AGENT_CARD_URL
    lcore_rest_url: str = DEFAULT_LCORE_REST_URL
    source_base_internal: str = ""
    source_base_public: str = ""
    retriever: RetrieverKind = RetrieverKind.A2A
    skills_dir: str = DEFAULT_AGENT_SKILLS_DIR
    mcp_auth: McpAuthSettings = Field(default_factory=McpAuthSettings)
    a2a_auth: A2ACallerAuthSettings = Field(default_factory=A2ACallerAuthSettings)
    workflow: WorkflowLimits = Field(default_factory=WorkflowLimits)
    llm: AgentModelSettings = Field(default_factory=AgentModelSettings)

    @field_validator("public_url")
    @classmethod
    def _normalize_public_url(cls, value: str) -> str:
        return _require_http_url(value.rstrip("/"), "PUBLIC_URL")

    @field_validator("lcore_agent_card_url")
    @classmethod
    def _validate_lcore_agent_card_url(cls, value: str) -> str:
        return _require_http_url(value, "LCORE_AGENT_CARD_URL")

    @field_validator("lcore_rest_url")
    @classmethod
    def _validate_lcore_rest_url(cls, value: str) -> str:
        return _require_http_url(value.strip().rstrip("/"), "LCORE_REST_URL")

    @field_validator("source_base_internal", "source_base_public")
    @classmethod
    def _validate_source_base(cls, value: str, info: ValidationInfo) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        name = _SOURCE_BASE_ENV_NAMES.get(info.field_name or "", "SOURCE_BASE_URL")
        return _require_http_url(cleaned.rstrip("/"), name)

    @model_validator(mode="after")
    def _public_base_needs_an_internal_base(self) -> Self:
        if self.source_base_public and not self.source_base_internal:
            raise ValueError(
                "SOURCE_BASE_PUBLIC_URL requires SOURCE_BASE_INTERNAL_URL: the "
                "agent can only rewrite URLs from a known base"
            )
        return self

    @model_validator(mode="after")
    def _delegated_mcp_requires_a2a_auth(self) -> Self:
        if self.mcp_auth.requires_caller_token and not self.a2a_auth.configured:
            missing = []
            if not self.a2a_auth.client_id:
                missing.append("SSO_INTROSPECTION_CLIENT_ID")
            if not self.a2a_auth.client_secret.get_secret_value():
                missing.append("SSO_INTROSPECTION_CLIENT_SECRET")
            raise ValueError(
                "MCP_AUTH_MODE=delegate requires " + " and ".join(missing)
            )
        return self

    @field_validator("retriever", mode="before")
    @classmethod
    def _validate_retriever(cls, value: object) -> object:
        if isinstance(value, RetrieverKind):
            return value
        return _normalize_retriever(value)

    @field_validator("skills_dir")
    @classmethod
    def _validate_skills_dir(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("AGENT_SKILLS_DIR must not be empty")
        return cleaned

    @property
    def rpc_url(self) -> str:
        return f"{self.public_url}/a2a"

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        host: str | None = None,
        port: int | None = None,
    ) -> Self:
        source = os.environ if env is None else env
        resolved_host = host or source.get("HOST") or DEFAULT_HOST
        resolved_port = (
            port if port is not None else _parse_int(source, "PORT", DEFAULT_PORT)
        )
        public_url = source.get("PUBLIC_URL") or f"http://{resolved_host}:{resolved_port}"
        explicit_model = [
            (source.get(name) or "").strip()
            for name in (
                "AGENT_LLM_BASE_URL",
                "AGENT_LLM_MODEL",
                "AGENT_LLM_API_KEY",
            )
        ]
        if any(explicit_model) and not all(explicit_model):
            raise ConfigError(
                "AGENT_LLM_BASE_URL, AGENT_LLM_MODEL, and AGENT_LLM_API_KEY "
                "must be set together"
            )
        try:
            retriever = RetrieverKind(
                _normalize_retriever(
                    source.get("LCORE_RETRIEVER") or RetrieverKind.A2A.value
                )
            )
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
        try:
            workflow = WorkflowLimits(
                max_rounds=_parse_int(
                    source, "WORKFLOW_MAX_ROUNDS", DEFAULT_MAX_ROUNDS
                ),
                max_material_chars=_parse_int(
                    source,
                    "WORKFLOW_MAX_MATERIAL_CHARS",
                    DEFAULT_MAX_MATERIAL_CHARS,
                ),
                upstream_timeout_seconds=_parse_int(
                    source,
                    "WORKFLOW_UPSTREAM_TIMEOUT_SECONDS",
                    DEFAULT_UPSTREAM_TIMEOUT_SECONDS,
                ),
                task_deadline_seconds=_parse_int(
                    source,
                    "WORKFLOW_TASK_DEADLINE_SECONDS",
                    DEFAULT_TASK_DEADLINE_SECONDS,
                ),
                max_concurrent_tasks=_parse_int(
                    source,
                    "WORKFLOW_MAX_CONCURRENT_TASKS",
                    DEFAULT_MAX_CONCURRENT_TASKS,
                ),
            )
            llm = AgentModelSettings(
                base_url=source.get("AGENT_LLM_BASE_URL")
                or source.get("OPENAI_BASE_URL")
                or "",
                model=source.get("AGENT_LLM_MODEL")
                or source.get("E2E_OPENAI_MODEL")
                or "",
                api_key=SecretStr(
                    source.get("AGENT_LLM_API_KEY")
                    or source.get("OPENAI_API_KEY")
                    or ""
                ),
                timeout_seconds=_parse_int(
                    source,
                    "AGENT_LLM_TIMEOUT_SECONDS",
                    DEFAULT_AGENT_LLM_TIMEOUT_SECONDS,
                ),
                request_limit=_parse_int(
                    source,
                    "AGENT_LLM_REQUEST_LIMIT",
                    DEFAULT_AGENT_LLM_REQUEST_LIMIT,
                ),
                total_tokens_limit=_parse_int(
                    source,
                    "AGENT_LLM_TOTAL_TOKENS_LIMIT",
                    DEFAULT_AGENT_LLM_TOTAL_TOKENS_LIMIT,
                ),
            )
            mcp_auth = McpAuthSettings(
                mode=_normalize_mcp_auth_mode(
                    source.get("MCP_AUTH_MODE") or McpAuthMode.SERVICE.value
                ),
                server_name=source.get("MCP_AUTH_SERVER_NAME") or "",
                token_url=source.get("MCP_AUTH_TOKEN_URL")
                or DEFAULT_MCP_AUTH_TOKEN_URL,
                client_id=source.get("MCP_AUTH_CLIENT_ID") or "",
                resource=source.get("MCP_AUTH_RESOURCE")
                or DEFAULT_MCP_AUTH_RESOURCE,
                scope=source.get("MCP_AUTH_SCOPE") or "",
                refresh_token=SecretStr(
                    source.get("MCP_AUTH_REFRESH_TOKEN") or ""
                ),
                timeout_seconds=_parse_int(
                    source,
                    "MCP_AUTH_TIMEOUT_SECONDS",
                    DEFAULT_MCP_AUTH_TIMEOUT_SECONDS,
                ),
                expiry_skew_seconds=_parse_int(
                    source,
                    "MCP_AUTH_EXPIRY_SKEW_SECONDS",
                    DEFAULT_MCP_AUTH_EXPIRY_SKEW_SECONDS,
                ),
            )
            a2a_auth = A2ACallerAuthSettings(
                authorization_url=source.get("A2A_AUTH_AUTHORIZATION_URL")
                or DEFAULT_A2A_AUTH_AUTHORIZATION_URL,
                token_url=source.get("A2A_AUTH_TOKEN_URL")
                or DEFAULT_A2A_AUTH_TOKEN_URL,
                introspection_url=source.get("A2A_AUTH_INTROSPECTION_URL")
                or DEFAULT_A2A_AUTH_INTROSPECTION_URL,
                client_id=source.get("SSO_INTROSPECTION_CLIENT_ID") or "",
                client_secret=SecretStr(
                    source.get("SSO_INTROSPECTION_CLIENT_SECRET") or ""
                ),
                audience=source.get("A2A_AUTH_AUDIENCE")
                or DEFAULT_A2A_AUTH_AUDIENCE,
                required_scope=source.get("A2A_AUTH_REQUIRED_SCOPE")
                or DEFAULT_A2A_AUTH_REQUIRED_SCOPE,
                timeout_seconds=_parse_int(
                    source,
                    "A2A_AUTH_TIMEOUT_SECONDS",
                    DEFAULT_A2A_AUTH_TIMEOUT_SECONDS,
                ),
            )
            return cls(
                host=resolved_host,
                port=resolved_port,
                public_url=public_url,
                lcore_agent_card_url=source.get("LCORE_AGENT_CARD_URL")
                or DEFAULT_LCORE_AGENT_CARD_URL,
                lcore_rest_url=source.get("LCORE_REST_URL")
                or DEFAULT_LCORE_REST_URL,
                source_base_internal=source.get("SOURCE_BASE_INTERNAL_URL") or "",
                source_base_public=source.get("SOURCE_BASE_PUBLIC_URL") or "",
                retriever=retriever,
                skills_dir=source.get("AGENT_SKILLS_DIR")
                or DEFAULT_AGENT_SKILLS_DIR,
                mcp_auth=mcp_auth,
                a2a_auth=a2a_auth,
                workflow=workflow,
                llm=llm,
            )
        except ValidationError as exc:
            raise ConfigError(_describe_errors(exc)) from exc
