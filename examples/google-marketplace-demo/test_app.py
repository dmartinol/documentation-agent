from __future__ import annotations

import io
import json
from pathlib import Path
from urllib.error import HTTPError

import app
import pytest
from app import (
    DEFAULT_A2A_ENDPOINT,
    DEFAULT_AGENT_BASE_URL,
    DEFAULT_AUTHORIZATION_SCOPE,
    DEFAULT_GMA_API_URL,
    DEFAULT_GMA_AUTHORIZATION_URL,
    DEFAULT_GMA_TOKEN_URL,
    DEFAULT_REDIRECT_URI,
    DemoConfig,
    DemoServerError,
    DemoState,
    build_gma_authorization_url,
    build_gma_registration,
    build_gma_token_exchange_request,
    build_gma_token_request,
    build_message_send_request,
    build_mock_dcr_response,
    build_rfc_dcr_request,
    build_task_get_request,
    delete_gma_client,
    gma_delete_url,
    normalize_a2a_response,
    normalize_gma_response,
    normalize_gma_token_response,
    register_gma_client,
)


def test_demo_layout_separates_operations_and_a2a_workspace() -> None:
    html = (Path(__file__).with_name("index.html")).read_text(encoding="utf-8")
    styles = (Path(__file__).with_name("styles.css")).read_text(encoding="utf-8")

    assert 'class="operations sidebar"' in html
    assert 'class="chat-workspace"' in html
    assert 'class="inspector sidebar"' in html
    assert 'id="workflow-panel"' in html
    assert 'id="evidence-panel"' in html
    assert 'id="raw-panel"' in html
    assert html.count('data-query="') >= 5
    assert "var(--operations-track, 320px)" in styles
    assert "var(--inspector-track, 360px)" in styles


def test_default_configuration_uses_local_agent_and_mock_dcr(tmp_path: Path) -> None:
    config = DemoConfig.from_env(env={}, config_path=tmp_path / "missing.json")

    assert config.agent_base_url == DEFAULT_AGENT_BASE_URL
    assert config.a2a_endpoint == DEFAULT_A2A_ENDPOINT
    assert config.dcr_handler_url == "/dcr"
    assert config.dcr_provider == "mock"
    assert config.is_mock_dcr
    assert config.gma_api_url == DEFAULT_GMA_API_URL
    assert config.gma_token_url == DEFAULT_GMA_TOKEN_URL
    assert config.gma_authorization_url == DEFAULT_GMA_AUTHORIZATION_URL
    assert config.authorization_scope == DEFAULT_AUTHORIZATION_SCOPE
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
    assert len(order["tenantNameSuffix"]) == 12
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


def test_gma_api_url_can_be_configured_directly(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "dcr_provider": "gma",
                "dcr_handler_url": "/dcr",
                "gma_api_url": "https://gma.example/apis/beta/acs/v1/",
            }
        ),
        encoding="utf-8",
    )

    config = DemoConfig.from_env(env={}, config_path=config_path)

    assert config.gma_api_url == "https://gma.example/apis/beta/acs/v1"
    assert config.dcr_handler_url == "https://gma.example/apis/beta/acs/v1"


def test_dedicated_gma_api_url_overrides_legacy_dcr_url(
    tmp_path: Path,
) -> None:
    config = DemoConfig.from_env(
        env={
            "GOOGLE_MARKETPLACE_DCR_PROVIDER": "gma",
            "GOOGLE_MARKETPLACE_DCR_URL": "https://legacy-dcr.example/register",
            "GOOGLE_MARKETPLACE_GMA_API_URL": (
                "https://gma.example/apis/beta/acs/v1"
            ),
        },
        config_path=tmp_path / "missing.json",
    )

    assert config.gma_api_url == "https://gma.example/apis/beta/acs/v1"
    assert config.dcr_handler_url == "https://gma.example/apis/beta/acs/v1"


def test_gma_credentials_can_use_ignored_local_config_file(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "dcr_provider": "gma",
                "gma_org_id": "file-org-id",
                "gma_client_id": "file-client-id",
                "gma_client_secret": "file-client-secret",
            }
        ),
        encoding="utf-8",
    )

    config = DemoConfig.from_env(env={}, config_path=config_path)

    assert config.gma_client_id == "file-client-id"
    assert config.gma_client_secret == "file-client-secret"
    assert config.gma_org_id == "file-org-id"
    assert config.has_gma_credentials


def test_environment_gma_credentials_override_local_config_file(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "dcr_provider": "gma",
                "gma_org_id": "file-org-id",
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
            "GOOGLE_MARKETPLACE_GMA_ORG_ID": "environment-org-id",
        },
        config_path=config_path,
    )

    assert config.gma_client_id == "environment-client-id"
    assert config.gma_client_secret == "environment-client-secret"
    assert config.gma_org_id == "environment-org-id"


def test_gma_registration_and_response_use_provider_protocol() -> None:
    order = {"orderId": "order-1", "tenantNameSuffix": "suffix-1"}

    registration = build_gma_registration(
        order,
        org_id="example-org-id",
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
        "name": "documentation-agent-demo-suffix-1",
        "orgId": "example-org-id",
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


def test_gma_authorization_url_and_token_exchange_use_oauth_code_flow() -> None:
    authorization_url = build_gma_authorization_url(
        authorization_url="https://sso.example/protocol/openid-connect/auth",
        client_id="client-1",
        scope="docs:read docs:search",
    )
    token_request = build_gma_token_exchange_request(
        code="auth-code-1",
        client_id="client-1",
        client_secret="client-secret-1",
    )

    assert authorization_url == (
        "https://sso.example/protocol/openid-connect/auth"
        "?client_id=client-1&response_type=code&scope=docs%3Aread%20docs%3Asearch"
    )
    assert token_request == {
        "grant_type": "authorization_code",
        "code": "auth-code-1",
        "client_id": "client-1",
        "client_secret": "client-secret-1",
    }


def test_gma_token_response_is_normalized_without_refresh_token() -> None:
    response = normalize_gma_token_response(
        {
            "access_token": "access-token-1",
            "expires_in": 300,
            "refresh_token": "refresh-token-1",
        }
    )

    assert response == {"accessToken": "access-token-1", "expiresIn": 300}


def test_gma_token_response_requires_access_token() -> None:
    with pytest.raises(DemoServerError, match="did not contain access_token"):
        normalize_gma_token_response({"refresh_token": "refresh-token-1"})


def test_gma_tenant_name_is_rejected_before_network_call_when_too_long() -> None:
    order = {"orderId": "order-1", "tenantNameSuffix": "0123456789abcdef"}

    with pytest.raises(
        DemoServerError, match="GMA tenant name exceeds 50 characters"
    ):
        build_gma_registration(
            order,
            org_id="example-org-id",
            redirect_uri=DEFAULT_REDIRECT_URI,
            client_name_prefix="a-prefix-longer-than-the-gma-limit-",
        )


def test_gma_mode_requires_org_id_and_credentials_before_network_call(
    tmp_path: Path,
) -> None:
    config = DemoConfig.from_env(
        env={"GOOGLE_MARKETPLACE_DCR_PROVIDER": "gma"},
        config_path=tmp_path / "missing.json",
    )

    with pytest.raises(DemoServerError, match="GMA mode requires"):
        register_gma_client(config, {"orderId": "order-1"})


def test_gma_mode_reports_each_missing_required_setting(
    tmp_path: Path,
) -> None:
    config = DemoConfig.from_env(
        env={"GOOGLE_MARKETPLACE_DCR_PROVIDER": "gma"},
        config_path=tmp_path / "missing.json",
    )

    with pytest.raises(
        DemoServerError,
        match=(
            r"GOOGLE_MARKETPLACE_GMA_ORG_ID, "
            r"GOOGLE_MARKETPLACE_GMA_CLIENT_ID, "
            r"GOOGLE_MARKETPLACE_GMA_CLIENT_SECRET"
        ),
    ):
        register_gma_client(config, {"orderId": "order-1"})


def test_registered_client_state_is_bound_to_active_order() -> None:
    state = DemoState()
    order = state.create_order()

    assert state.registered_client_for(order["orderId"]) is None
    assert state.set_registered_client(order["orderId"], "client-1", "gma")
    assert state.registered_client_for(order["orderId"]) == {
        "orderId": order["orderId"],
        "clientId": "client-1",
        "provider": "gma",
    }
    state.clear_registered_client(order["orderId"])
    assert state.registered_client_for(order["orderId"]) is None


def test_gma_delete_url_encodes_client_id(tmp_path: Path) -> None:
    config = _gma_config(tmp_path)

    assert (
        gma_delete_url(config, "client/id one")
        == f"{DEFAULT_GMA_API_URL}/client%2Fid%20one"
    )


def test_gma_delete_client_sends_authorized_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _gma_config(tmp_path)
    requests = []

    class SuccessfulResponse:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def read(self, _size):
            return b""

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return SuccessfulResponse()

    monkeypatch.setattr(app, "get_gma_access_token", lambda _config: "token-1")
    monkeypatch.setattr(app, "urlopen", fake_urlopen)

    assert delete_gma_client(config, "client-1") == "deleted"
    request, timeout = requests[0]
    assert request.get_method() == "DELETE"
    assert request.full_url == f"{DEFAULT_GMA_API_URL}/client-1"
    assert request.get_header("Authorization") == "Bearer token-1"
    assert timeout == config.request_timeout


def test_gma_delete_client_treats_404_as_already_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _gma_config(tmp_path)

    def fake_urlopen(*_args, **_kwargs):
        raise HTTPError(
            config.dcr_handler_url,
            404,
            "Not Found",
            {"Content-Type": "application/json"},
            io.BytesIO(b'{"error":"not_found"}'),
        )

    monkeypatch.setattr(app, "get_gma_access_token", lambda _config: "token-1")
    monkeypatch.setattr(app, "urlopen", fake_urlopen)

    assert delete_gma_client(config, "client-1") == "already_deleted"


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
    assert request["params"]["configuration"] == {
        "blocking": False,
        "acceptedOutputModes": ["text/plain"],
    }
    assert request["params"]["message"]["parts"] == [
        {"kind": "text", "text": "How do routes work?"}
    ]


def test_task_get_request_uses_a2a_jsonrpc_shape() -> None:
    request = build_task_get_request("task-1")

    assert request["jsonrpc"] == "2.0"
    assert request["method"] == "tasks/get"
    assert request["params"] == {"id": "task-1"}


def test_a2a_response_envelope_is_unwrapped() -> None:
    task = {
        "kind": "task",
        "id": "task-1",
        "status": {"state": "submitted"},
    }

    assert normalize_a2a_response(
        {"jsonrpc": "2.0", "id": "request-1", "result": task}
    ) == task


def test_a2a_jsonrpc_error_is_normalized() -> None:
    response = {
        "jsonrpc": "2.0",
        "id": "request-1",
        "error": {"code": -32001, "message": "Task not found"},
    }

    with pytest.raises(
        DemoServerError, match="JSON-RPC error: Task not found"
    ):
        normalize_a2a_response(response)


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


def _gma_config(tmp_path: Path) -> DemoConfig:
    return DemoConfig.from_env(
        env={
            "GOOGLE_MARKETPLACE_DCR_PROVIDER": "gma",
            "GOOGLE_MARKETPLACE_GMA_ORG_ID": "org-id",
            "GOOGLE_MARKETPLACE_GMA_CLIENT_ID": "admin-client",
            "GOOGLE_MARKETPLACE_GMA_CLIENT_SECRET": "admin-secret",
        },
        config_path=tmp_path / "missing.json",
    )
