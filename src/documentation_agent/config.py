"""Runtime configuration for the Documentation Agent."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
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

DEFAULT_LCORE_AGENT_CARD_URL = "http://127.0.0.1:8080/.well-known/agent-card.json"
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
DEFAULT_A2A_AUTH_TIMEOUT_SECONDS = 10
DEFAULT_MCP_SERVER_NAME = "documentation"


class RetrieverKind(StrEnum):
    """The only supported upstream LCORE transport."""

    A2A = "a2a"


class EnvironmentKind(StrEnum):
    """Deployment environment affecting authentication policy."""

    DEV = "dev"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class AuthModeKind(StrEnum):
    """Caller authentication policy."""

    OAUTH = "oauth"
    NONE = "none"


class ConfigError(ValueError):
    """Raised when the environment does not provide a usable configuration."""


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


def _require_http_url(value: str, name: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{name} must be an absolute http(s) URL, got {value!r}")
    return value


def _optional_http_url(value: str, name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return ""
    return _require_http_url(cleaned.rstrip("/"), name)


def _scope_list(value: str | Sequence[str]) -> tuple[str, ...]:
    if isinstance(value, str):
        items = value.replace(",", " ").split()
    else:
        items = [item for entry in value for item in entry.split()]
    unique: dict[str, None] = {}
    for item in items:
        cleaned = item.strip()
        if cleaned:
            unique[cleaned] = None
    return tuple(unique)


def _enum_value(value: str, enum_type: type[StrEnum], name: str) -> str:
    cleaned = value.strip().lower()
    try:
        return enum_type(cleaned).value
    except ValueError as exc:
        allowed = ", ".join(repr(kind.value) for kind in enum_type)
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}") from exc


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
    timeout_seconds: int = Field(default=DEFAULT_AGENT_LLM_TIMEOUT_SECONDS, ge=1)
    request_limit: int = Field(default=DEFAULT_AGENT_LLM_REQUEST_LIMIT, ge=1)
    total_tokens_limit: int = Field(
        default=DEFAULT_AGENT_LLM_TOTAL_TOKENS_LIMIT, ge=1
    )

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        return _optional_http_url(value, "AGENT_LLM_BASE_URL")

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        return value.strip()

    @property
    def configured(self) -> bool:
        return bool(
            self.base_url and self.model and self.api_key.get_secret_value()
        )


class McpSettings(BaseModel):
    """The single MCP server selected by LCORE's administrator."""

    model_config = ConfigDict(frozen=True)

    server_name: str = DEFAULT_MCP_SERVER_NAME

    @field_validator("server_name")
    @classmethod
    def _validate_server_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("MCP_SERVER_NAME must not be empty")
        return cleaned

    @property
    def configured(self) -> bool:
        return bool(self.server_name)


class DcrSettings(BaseModel):
    """Optional, deployment-specific Agent Card DCR extension."""

    model_config = ConfigDict(frozen=True)

    enabled: bool = False
    extension_uri: str = ""
    registration_endpoint: str = ""

    @field_validator("extension_uri")
    @classmethod
    def _validate_extension_uri(cls, value: str) -> str:
        cleaned = value.strip()
        parsed = urlparse(cleaned)
        if cleaned and (not parsed.scheme or any(char.isspace() for char in cleaned)):
            raise ValueError("A2A_AUTH_DCR_EXTENSION_URI must be a URI")
        return cleaned

    @field_validator("registration_endpoint")
    @classmethod
    def _validate_registration_endpoint(cls, value: str) -> str:
        return _optional_http_url(value, "A2A_AUTH_DCR_REGISTRATION_ENDPOINT")

    @model_validator(mode="after")
    def _enabled_requires_values(self) -> Self:
        if not self.enabled:
            return self
        missing = []
        if not self.extension_uri:
            missing.append("A2A_AUTH_DCR_EXTENSION_URI")
        if not self.registration_endpoint:
            missing.append("A2A_AUTH_DCR_REGISTRATION_ENDPOINT")
        if missing:
            raise ValueError(
                "A2A_AUTH_DCR_ENABLED=true requires " + " and ".join(missing)
            )
        return self


class A2ACallerAuthSettings(BaseModel):
    """OAuth token introspection and Agent Card advertisement settings."""

    model_config = ConfigDict(frozen=True)

    issuer: str = ""
    authorization_url: str = ""
    token_url: str = ""
    introspection_url: str = ""
    client_id: str = ""
    client_secret: SecretStr = SecretStr("")
    audience: str = ""
    required_scopes: tuple[str, ...] = ()
    allowed_scopes: tuple[str, ...] = ()
    timeout_seconds: int = Field(default=DEFAULT_A2A_AUTH_TIMEOUT_SECONDS, ge=1)
    dcr: DcrSettings = Field(default_factory=DcrSettings)

    @field_validator(
        "issuer",
        "authorization_url",
        "token_url",
        "introspection_url",
    )
    @classmethod
    def _validate_optional_oauth_url(
        cls, value: str, info: ValidationInfo
    ) -> str:
        names = {
            "issuer": "A2A_AUTH_ISSUER",
            "authorization_url": "A2A_AUTH_AUTHORIZATION_URL",
            "token_url": "A2A_AUTH_TOKEN_URL",
            "introspection_url": "A2A_AUTH_INTROSPECTION_URL",
        }
        return _optional_http_url(value, names[info.field_name or ""])

    @field_validator("client_id", "audience")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("required_scopes", "allowed_scopes", mode="before")
    @classmethod
    def _normalize_scopes(cls, value: str | Sequence[str]) -> tuple[str, ...]:
        return _scope_list(value)

    @model_validator(mode="after")
    def _allowed_scopes_cover_required(self) -> Self:
        if self.allowed_scopes and not set(self.required_scopes).issubset(
            set(self.allowed_scopes)
        ):
            raise ValueError(
                "A2A_AUTH_ALLOWED_SCOPES must include every scope in "
                "A2A_AUTH_REQUIRED_SCOPES"
            )
        return self

    @property
    def configured(self) -> bool:
        return bool(
            self.issuer
            and self.authorization_url
            and self.token_url
            and self.introspection_url
            and self.client_id
            and self.client_secret.get_secret_value()
            and self.audience
            and self.required_scopes
        )


class Settings(BaseModel):
    """Environment-backed service configuration."""

    model_config = ConfigDict(frozen=True)

    host: str = DEFAULT_HOST
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535)
    public_url: str = ""
    environment: EnvironmentKind = EnvironmentKind.PRODUCTION
    auth_mode: AuthModeKind = AuthModeKind.OAUTH
    lcore_agent_card_url: str = DEFAULT_LCORE_AGENT_CARD_URL
    source_base_internal: str = ""
    source_base_public: str = ""
    retriever: RetrieverKind = RetrieverKind.A2A
    skills_dir: str = DEFAULT_AGENT_SKILLS_DIR
    mcp: McpSettings = Field(default_factory=McpSettings)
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

    @field_validator("source_base_internal", "source_base_public")
    @classmethod
    def _validate_source_base(cls, value: str, info: ValidationInfo) -> str:
        return _optional_http_url(value, str(info.field_name or "").upper())

    @field_validator("retriever", mode="before")
    @classmethod
    def _validate_retriever(cls, value: object) -> RetrieverKind:
        if isinstance(value, RetrieverKind):
            return value
        cleaned = str(value).strip().lower()
        if cleaned != RetrieverKind.A2A.value:
            raise ValueError(
                "LCORE_RETRIEVER must be 'a2a'; REST and every other "
                "transport are rejected"
            )
        return RetrieverKind.A2A

    @field_validator("skills_dir")
    @classmethod
    def _validate_skills_dir(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("AGENT_SKILLS_DIR must not be empty")
        return cleaned

    @model_validator(mode="after")
    def _source_base_needs_internal_base(self) -> Self:
        if self.source_base_public and not self.source_base_internal:
            raise ValueError(
                "SOURCE_BASE_PUBLIC_URL requires SOURCE_BASE_INTERNAL_URL: "
                "the agent can only rewrite URLs from a known base"
            )
        return self

    @model_validator(mode="after")
    def _validate_authentication_policy(self) -> Self:
        if (
            self.auth_mode is AuthModeKind.NONE
            and self.environment is not EnvironmentKind.DEV
        ):
            raise ValueError("AUTH_MODE=none is allowed only when AGENT_ENV=dev")
        if self.auth_mode is AuthModeKind.OAUTH and not self.a2a_auth.configured:
            missing = []
            if not self.a2a_auth.issuer:
                missing.append("A2A_AUTH_ISSUER")
            if not self.a2a_auth.authorization_url:
                missing.append("A2A_AUTH_AUTHORIZATION_URL")
            if not self.a2a_auth.token_url:
                missing.append("A2A_AUTH_TOKEN_URL")
            if not self.a2a_auth.introspection_url:
                missing.append("A2A_AUTH_INTROSPECTION_URL")
            if not self.a2a_auth.client_id:
                missing.append("A2A_AUTH_CLIENT_ID")
            if not self.a2a_auth.client_secret.get_secret_value():
                missing.append("A2A_AUTH_CLIENT_SECRET")
            if not self.a2a_auth.audience:
                missing.append("A2A_AUTH_AUDIENCE")
            if not self.a2a_auth.required_scopes:
                missing.append("A2A_AUTH_REQUIRED_SCOPES")
            raise ValueError("AUTH_MODE=oauth requires " + " and ".join(missing))
        return self

    @property
    def rpc_url(self) -> str:
        return f"{self.public_url}/a2a"

    @property
    def oauth_required(self) -> bool:
        return self.auth_mode is AuthModeKind.OAUTH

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
        retriever_raw = source.get("LCORE_RETRIEVER")
        if (
            retriever_raw is not None
            and str(retriever_raw).strip().lower() != RetrieverKind.A2A.value
        ):
            raise ConfigError(
                "LCORE_RETRIEVER must be 'a2a'; REST and every other "
                "transport are rejected"
            )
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
            return cls(
                host=resolved_host,
                port=resolved_port,
                public_url=public_url,
                environment=EnvironmentKind(
                    _enum_value(
                        source.get("AGENT_ENV")
                        or EnvironmentKind.PRODUCTION.value,
                        EnvironmentKind,
                        "AGENT_ENV",
                    )
                ),
                auth_mode=AuthModeKind(
                    _enum_value(
                        source.get("AUTH_MODE") or AuthModeKind.OAUTH.value,
                        AuthModeKind,
                        "AUTH_MODE",
                    )
                ),
                lcore_agent_card_url=source.get("LCORE_AGENT_CARD_URL")
                or DEFAULT_LCORE_AGENT_CARD_URL,
                source_base_internal=source.get("SOURCE_BASE_INTERNAL_URL") or "",
                source_base_public=source.get("SOURCE_BASE_PUBLIC_URL") or "",
                retriever=RetrieverKind.A2A,
                skills_dir=source.get("AGENT_SKILLS_DIR")
                or DEFAULT_AGENT_SKILLS_DIR,
                mcp=McpSettings(
                    server_name=source.get("MCP_SERVER_NAME")
                    or DEFAULT_MCP_SERVER_NAME
                ),
                a2a_auth=A2ACallerAuthSettings(
                    issuer=source.get("A2A_AUTH_ISSUER") or "",
                    authorization_url=source.get("A2A_AUTH_AUTHORIZATION_URL") or "",
                    token_url=source.get("A2A_AUTH_TOKEN_URL") or "",
                    introspection_url=source.get("A2A_AUTH_INTROSPECTION_URL") or "",
                    client_id=source.get("A2A_AUTH_CLIENT_ID") or "",
                    client_secret=SecretStr(
                        source.get("A2A_AUTH_CLIENT_SECRET") or ""
                    ),
                    audience=source.get("A2A_AUTH_AUDIENCE") or "",
                    required_scopes=_scope_list(
                        source.get("A2A_AUTH_REQUIRED_SCOPES") or ""
                    ),
                    allowed_scopes=_scope_list(
                        source.get("A2A_AUTH_ALLOWED_SCOPES") or ""
                    ),
                    timeout_seconds=_parse_int(
                        source,
                        "A2A_AUTH_TIMEOUT_SECONDS",
                        DEFAULT_A2A_AUTH_TIMEOUT_SECONDS,
                    ),
                    dcr=DcrSettings(
                        enabled=(source.get("A2A_AUTH_DCR_ENABLED") or "").lower()
                        in {"1", "true", "yes"},
                        extension_uri=source.get("A2A_AUTH_DCR_EXTENSION_URI") or "",
                        registration_endpoint=source.get(
                            "A2A_AUTH_DCR_REGISTRATION_ENDPOINT"
                        )
                        or "",
                    ),
                ),
                workflow=WorkflowLimits(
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
                ),
                llm=AgentModelSettings(
                    base_url=source.get("AGENT_LLM_BASE_URL") or "",
                    model=source.get("AGENT_LLM_MODEL") or "",
                    api_key=SecretStr(source.get("AGENT_LLM_API_KEY") or ""),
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
                ),
            )
        except ValidationError as exc:
            raise ConfigError(_describe_errors(exc)) from exc
