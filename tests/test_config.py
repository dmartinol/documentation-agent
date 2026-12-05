from __future__ import annotations

import pytest

from documentation_agent.config import ConfigError, Settings


def _oauth_env() -> dict[str, str]:
    return {
        "AGENT_ENV": "production",
        "AUTH_MODE": "oauth",
        "A2A_AUTH_ISSUER": "https://issuer.test",
        "A2A_AUTH_AUTHORIZATION_URL": "https://issuer.test/authorize",
        "A2A_AUTH_TOKEN_URL": "https://issuer.test/token",
        "A2A_AUTH_INTROSPECTION_URL": "https://issuer.test/introspect",
        "A2A_AUTH_CLIENT_ID": "client-id",
        "A2A_AUTH_CLIENT_SECRET": "client-secret",
        "A2A_AUTH_AUDIENCE": "documentation-api",
        "A2A_AUTH_REQUIRED_SCOPES": "docs:read docs:search",
        "A2A_AUTH_ALLOWED_SCOPES": "openid docs:read docs:search",
    }


def test_defaults_require_oauth_and_a2a() -> None:
    settings = Settings.from_env(_oauth_env())

    assert settings.environment.value == "production"
    assert settings.auth_mode.value == "oauth"
    assert settings.oauth_required is True
    assert settings.retriever.value == "a2a"
    assert settings.lcore_agent_card_url == (
        "http://127.0.0.1:8080/.well-known/agent-card.json"
    )
    assert settings.mcp.server_name == "documentation"
    assert settings.a2a_auth.required_scopes == (
        "docs:read",
        "docs:search",
    )
    assert settings.a2a_auth.allowed_scopes == (
        "openid",
        "docs:read",
        "docs:search",
    )


def test_dev_allows_no_auth() -> None:
    settings = Settings.from_env(
        {"AGENT_ENV": "dev", "AUTH_MODE": "none", "MCP_SERVER_NAME": "local-docs"}
    )

    assert settings.oauth_required is False
    assert settings.mcp.server_name == "local-docs"


@pytest.mark.parametrize("environment", ["test", "staging", "production"])
def test_no_auth_is_rejected_outside_dev(environment: str) -> None:
    with pytest.raises(ConfigError, match="AUTH_MODE=none"):
        Settings.from_env({"AGENT_ENV": environment, "AUTH_MODE": "none"})


def test_oauth_requires_all_configuration() -> None:
    env = _oauth_env()
    del env["A2A_AUTH_ISSUER"]
    del env["A2A_AUTH_AUDIENCE"]
    del env["A2A_AUTH_REQUIRED_SCOPES"]

    with pytest.raises(ConfigError, match="A2A_AUTH_ISSUER"):
        Settings.from_env(env)


@pytest.mark.parametrize("value", ["rest", "grpc", "a2a "])
def test_only_a2a_retriever_is_accepted(value: str) -> None:
    env = {"AGENT_ENV": "dev", "AUTH_MODE": "none", "LCORE_RETRIEVER": value}
    if value == "a2a ":
        settings = Settings.from_env(env)
        assert settings.retriever.value == "a2a"
        return
    with pytest.raises(ConfigError, match="LCORE_RETRIEVER must be 'a2a'"):
        Settings.from_env(env)


def test_allowed_scopes_must_cover_required_scopes() -> None:
    env = _oauth_env()
    env["A2A_AUTH_ALLOWED_SCOPES"] = "openid"

    with pytest.raises(ConfigError, match="A2A_AUTH_ALLOWED_SCOPES"):
        Settings.from_env(env)


def test_optional_dcr_extension_configuration() -> None:
    env = _oauth_env()
    env.update(
        {
            "A2A_AUTH_DCR_ENABLED": "true",
            "A2A_AUTH_DCR_EXTENSION_URI": "urn:agent:dcr",
            "A2A_AUTH_DCR_REGISTRATION_ENDPOINT": "https://issuer.test/register",
        }
    )

    settings = Settings.from_env(env)

    assert settings.a2a_auth.dcr.enabled is True
    assert settings.a2a_auth.dcr.extension_uri == "urn:agent:dcr"
    assert settings.a2a_auth.dcr.registration_endpoint == (
        "https://issuer.test/register"
    )


def test_partial_dcr_configuration_is_rejected() -> None:
    env = _oauth_env()
    env.update(
        {
            "A2A_AUTH_DCR_ENABLED": "true",
            "A2A_AUTH_DCR_EXTENSION_URI": "urn:agent:dcr",
        }
    )

    with pytest.raises(ConfigError, match="A2A_AUTH_DCR_REGISTRATION_ENDPOINT"):
        Settings.from_env(env)


def test_environment_and_workflow_overrides() -> None:
    env = _oauth_env()
    env.update(
        {
            "HOST": "0.0.0.0",
            "PORT": "9000",
            "PUBLIC_URL": "https://agent.example.com/",
            "LCORE_AGENT_CARD_URL": "http://lcore.internal:8080/.well-known/agent-card.json",
            "WORKFLOW_MAX_ROUNDS": "1",
            "WORKFLOW_MAX_MATERIAL_CHARS": "4000",
            "WORKFLOW_UPSTREAM_TIMEOUT_SECONDS": "45",
            "WORKFLOW_TASK_DEADLINE_SECONDS": "60",
            "WORKFLOW_MAX_CONCURRENT_TASKS": "8",
            "AGENT_LLM_BASE_URL": "https://model.example.com/v1",
            "AGENT_LLM_MODEL": "vendor/model",
            "AGENT_LLM_API_KEY": "secret",
        }
    )

    settings = Settings.from_env(env)

    assert settings.public_url == "https://agent.example.com"
    assert settings.rpc_url == "https://agent.example.com/a2a"
    assert settings.workflow.max_rounds == 1
    assert settings.workflow.max_material_chars == 4000
    assert settings.workflow.max_concurrent_tasks == 8
    assert settings.llm.configured is True
