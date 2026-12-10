from __future__ import annotations

import json
from pathlib import Path

import pytest
from app import (
    DEFAULT_A2A_ENDPOINT,
    DEFAULT_AGENT_BASE_URL,
    DEFAULT_GMA_API_URL,
    DEFAULT_GMA_TOKEN_URL,
    DEFAULT_REDIRECT_URI,
    DemoConfig,
    DemoServerError,
    DemoState,
    build_gma_registration,
    build_gma_token_request,
    build_message_send_request,
    build_mock_dcr_response,
    build_rfc_dcr_request,
    normalize_gma_response,
    register_gma_client,
)


def test_default_configuration_uses_local_agent_and_mock_dcr(tmp_path: Path) -> None:
    config = DemoConfig.from_env(env={}, config_path=tmp_path / "missing.json")

    assert config.agent_base_url == DEFAULT_AGENT_BASE_URL
    assert config.a2a_endpoint == DEFAULT_A2A_ENDPOINT
    assert config.dcr_handler_url == "/dcr"
    assert config.dcr_provider == "mock"
    assert config.is_mock_dcr
    assert config.gma_token_url == DEFAULT_GMA_TOKEN_URL
    assert config.redirect_uri == DEFAULT_REDIRECT_URI
    assert config.agent_card_url == "http://127.0.0.1:8081/.well-known/agent.json"
    assert config.message_send_url == "http://127.0.0.1:8081/a2a"


def test_environment_overrides_local_config_file(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "agent_base_url": "http://from-file.example",
                "a2a_endpoint": "/file-a2a",
                "dcr_handler_url": "http://dcr-file.example/register",
            }
        ),
        encoding="utf-8",
    )

    config = DemoConfig.from_env(
        env={
            "GOOGLE_MARKETPLACE_AGENT_URL": "https://agent.example/",
            "GOOGLE_MARKETPLACE_DCR_URL": "https://dcr.example/register",
        },
        config_path=config_path,
    )

    assert config.agent_base_url == "https://agent.example"
    assert config.a2a_endpoint == "/file-a2a"
    assert config.dcr_handler_url == "https://dcr.example/register"
    assert config.dcr_provider == "rfc"
    assert not config.is_mock_dcr
    assert config.agent_card_url == "https://agent.example/.well-known/agent.json"
    assert config.message_send_url == "https://agent.example/file-a2a"


def test_order_state_is_created_and_cancelled_in_memory() -> None:
    state = DemoState()

    order = state.create_order()
    canceled = state.cancel_order(order["orderId"])

    assert order["status"] == "active"
    assert canceled is not None
    assert canceled["status"] == "canceled"
    assert state.cancel_order(order["orderId"]) is None


def test_gma_endpoint_is_detected_and_defaults_match_lightspeed_demo(
    tmp_path: Path,
) -> None:
    config = DemoConfig.from_env(
        env={
            "GOOGLE_MARKETPLACE_DCR_URL": (
                "https://sso.stage.redhat.com/auth/realms/redhat-external/"
                "apis/beta/acs/v1/"
            )
        },
        config_path=tmp_path / "missing.json",
    )

    assert config.dcr_provider == "gma"
    assert config.dcr_handler_url == DEFAULT_GMA_API_URL
    assert config.gma_token_url == DEFAULT_GMA_TOKEN_URL
    assert not config.is_mock_dcr


def test_gma_mode_uses_default_endpoint_without_url_override(
    tmp_path: Path,
) -> None:
    config = DemoConfig.from_env(
        env={"GOOGLE_MARKETPLACE_DCR_PROVIDER": "gma"},
        config_path=tmp_path / "missing.json",
    )

    assert config.dcr_provider == "gma"
    assert config.dcr_handler_url == DEFAULT_GMA_API_URL


def test_gma_credentials_can_use_ignored_local_config_file(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "dcr_provider": "gma",
                "gma_client_id": "file-client-id",
                "gma_client_secret": "file-client-secret",
            }
        ),
        encoding="utf-8",
    )

    config = DemoConfig.from_env(env={}, config_path=config_path)

    assert config.gma_client_id == "file-client-id"
    assert config.gma_client_secret == "file-client-secret"
    assert config.has_gma_credentials


def test_environment_gma_credentials_override_local_config_file(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "dcr_provider": "gma",
                "gma_client_id": "file-client-id",
                "gma_client_secret": "file-client-secret",
            }
        ),
        encoding="utf-8",
    )

    config = DemoConfig.from_env(
        env={
            "GOOGLE_MARKETPLACE_GMA_CLIENT_ID": "environment-client-id",
            "GOOGLE_MARKETPLACE_GMA_CLIENT_SECRET": "environment-client-secret",
        },
        config_path=config_path,
    )

    assert config.gma_client_id == "environment-client-id"
    assert config.gma_client_secret == "environment-client-secret"


def test_gma_registration_and_response_use_provider_protocol() -> None:
    order = {"orderId": "order-1"}

    registration = build_gma_registration(
        order,
        redirect_uri=DEFAULT_REDIRECT_URI,
        client_name_prefix="documentation-agent-demo-",
    )
    token_request = build_gma_token_request(
        client_id="admin-client", client_secret="admin-secret"
    )
    response = normalize_gma_response(
        {"clientId": "client-1", "secret": "secret-1", "name": "tenant-1"},
        order,
    )

    assert registration == {
        "name": "documentation-agent-demo-order-1",
        "orgId": "order-1",
        "redirectUris": [DEFAULT_REDIRECT_URI],
    }
    assert token_request == {
        "grant_type": "client_credentials",
        "client_id": "admin-client",
        "client_secret": "admin-secret",
        "scope": "api.iam.clients.gma",
    }
    assert response == {
        "provider": "gma",
        "client_id": "client-1",
        "client_secret": "secret-1",
        "name": "tenant-1",
        "marketplace_order_id": "order-1",
    }


def test_gma_mode_requires_credentials_before_network_call(
    tmp_path: Path,
) -> None:
    config = DemoConfig.from_env(
        env={"GOOGLE_MARKETPLACE_DCR_PROVIDER": "gma"},
        config_path=tmp_path / "missing.json",
    )

    with pytest.raises(DemoServerError, match="GMA mode requires"):
        register_gma_client(config, {"orderId": "order-1"})


def test_rfc_request_and_mock_response_contain_credentials() -> None:
    order = {"orderId": "order-1"}

    registration = build_rfc_dcr_request(order)
    response = build_mock_dcr_response(order)

    assert registration["marketplace_order_id"] == "order-1"
    assert registration["grant_types"] == ["authorization_code", "refresh_token"]
    assert response["marketplace_order_id"] == "order-1"
    assert response["client_id"].startswith("demo-client-")
    assert len(response["client_secret"]) >= 32


def test_message_send_request_uses_a2a_jsonrpc_shape() -> None:
    request = build_message_send_request("How do routes work?")

    assert request["jsonrpc"] == "2.0"
    assert request["method"] == "message/send"
    assert request["id"] == request["params"]["message"]["messageId"]
    assert request["params"]["message"]["parts"] == [
        {"kind": "text", "text": "How do routes work?"}
    ]


@pytest.mark.parametrize(
    "field",
    ["GOOGLE_MARKETPLACE_AGENT_URL", "GOOGLE_MARKETPLACE_DCR_URL"],
)
def test_invalid_upstream_urls_are_rejected(
    tmp_path: Path, field: str
) -> None:
    with pytest.raises(ValueError, match="Invalid HTTP"):
        DemoConfig.from_env(
            env={field: "ftp://invalid.example"},
            config_path=tmp_path / "missing.json",
        )
