from __future__ import annotations

import json
import os
import secrets
import threading
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

EXAMPLE_DIR = Path(__file__).resolve().parent
DEFAULT_AGENT_BASE_URL = "http://127.0.0.1:8081"
DEFAULT_A2A_ENDPOINT = "/a2a"
DEFAULT_DCR_HANDLER_URL = "/dcr"
DEFAULT_GMA_API_URL = (
    "https://sso.stage.redhat.com/auth/realms/redhat-external/apis/beta/acs/v1"
)
DEFAULT_GMA_TOKEN_URL = (
    "https://sso.stage.redhat.com/auth/realms/redhat-external/"
    "protocol/openid-connect/token"
)
DEFAULT_GMA_AUTHORIZATION_URL = (
    "https://sso.stage.redhat.com/auth/realms/redhat-external/"
    "protocol/openid-connect/auth"
)
DEFAULT_AUTHORIZATION_SCOPE = "api.graphql"
DEFAULT_REDIRECT_URI = "https://vertexaisearch.cloud.google.com/oauth-redirect"
DEFAULT_CLIENT_NAME_PREFIX = "documentation-agent-demo-"
MAX_GMA_TENANT_NAME = 50
GMA_ADMIN_SCOPE = "api.iam.clients.gma"
LOCAL_ADDRESS = "127.0.0.1"
MAX_REQUEST_BYTES = 64 * 1024


@dataclass(frozen=True)
class DemoConfig:
    agent_base_url: str
    a2a_endpoint: str
    dcr_handler_url: str
    dcr_provider: str
    gma_api_url: str
    gma_token_url: str
    gma_authorization_url: str
    gma_org_id: str
    gma_client_id: str
    gma_client_secret: str = field(repr=False, compare=False)
    redirect_uri: str
    authorization_scope: str
    client_name_prefix: str
    request_timeout: float

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        config_path: Path | None = None,
    ) -> DemoConfig:
        environment = os.environ if env is None else env
        path = config_path or EXAMPLE_DIR / "config.json"
        file_config = _read_config_file(path) if path.exists() else {}

        agent_base_url = (
            environment.get("GOOGLE_MARKETPLACE_AGENT_URL")
            or file_config.get("agent_base_url")
            or DEFAULT_AGENT_BASE_URL
        )
        a2a_endpoint = (
            environment.get("GOOGLE_MARKETPLACE_A2A_ENDPOINT")
            or file_config.get("a2a_endpoint")
            or DEFAULT_A2A_ENDPOINT
        )
        dcr_handler_url = (
            environment.get("GOOGLE_MARKETPLACE_DCR_URL")
            or file_config.get("dcr_handler_url")
            or DEFAULT_DCR_HANDLER_URL
        )
        dcr_provider = (
            environment.get("GOOGLE_MARKETPLACE_DCR_PROVIDER")
            or file_config.get("dcr_provider")
            or ""
        )
        generic_gma_api_url = (
            environment.get("GOOGLE_MARKETPLACE_GMA_API_URL")
            or _config_text(file_config, "gma_api_url")
        )
        gma_token_url = (
            environment.get("GOOGLE_MARKETPLACE_GMA_TOKEN_URL")
            or file_config.get("gma_token_url")
            or DEFAULT_GMA_TOKEN_URL
        )
        gma_authorization_url = (
            environment.get("GOOGLE_MARKETPLACE_GMA_AUTHORIZATION_URL")
            or file_config.get("gma_authorization_url")
            or DEFAULT_GMA_AUTHORIZATION_URL
        )
        gma_org_id = (
            environment.get("GOOGLE_MARKETPLACE_GMA_ORG_ID")
            or _config_text(file_config, "gma_org_id")
        )
        redirect_uri = (
            environment.get("GOOGLE_MARKETPLACE_REDIRECT_URI")
            or file_config.get("redirect_uri")
            or DEFAULT_REDIRECT_URI
        )
        authorization_scope = (
            environment.get("GOOGLE_MARKETPLACE_AUTHORIZATION_SCOPE")
            or file_config.get("authorization_scope")
            or DEFAULT_AUTHORIZATION_SCOPE
        )
        client_name_prefix = (
            environment.get("GOOGLE_MARKETPLACE_CLIENT_NAME_PREFIX")
            or file_config.get("client_name_prefix")
            or DEFAULT_CLIENT_NAME_PREFIX
        )
        file_gma_client_id = _config_text(file_config, "gma_client_id")
        file_gma_client_secret = _config_text(file_config, "gma_client_secret")
        timeout = float(
            environment.get("GOOGLE_MARKETPLACE_REQUEST_TIMEOUT", "15")
        )

        agent_base_url = _normalize_url(agent_base_url)
        a2a_endpoint = _normalize_path(a2a_endpoint)
        if _is_local_dcr_url(dcr_handler_url):
            dcr_handler_url = _normalize_path(dcr_handler_url)
            gma_api_url = _normalize_url(
                generic_gma_api_url or DEFAULT_GMA_API_URL
            )
        else:
            dcr_handler_url = _normalize_url(dcr_handler_url)
            gma_api_url = _normalize_url(
                generic_gma_api_url
                or dcr_handler_url
                or DEFAULT_GMA_API_URL
            )

        if not dcr_provider:
            if _is_local_dcr_url(dcr_handler_url):
                dcr_provider = "mock"
            elif _is_gma_url(dcr_handler_url):
                dcr_provider = "gma"
            else:
                dcr_provider = "rfc"
        dcr_provider = dcr_provider.lower()
        if dcr_provider not in {"mock", "gma", "rfc"}:
            raise ValueError(
                "GOOGLE_MARKETPLACE_DCR_PROVIDER must be mock, gma, or rfc"
            )
        if dcr_provider == "mock" and not _is_local_dcr_url(dcr_handler_url):
            raise ValueError("Mock DCR requires a local path such as /dcr")
        if dcr_provider == "gma":
            dcr_handler_url = gma_api_url

        if timeout <= 0:
            raise ValueError("GOOGLE_MARKETPLACE_REQUEST_TIMEOUT must be positive")
        return cls(
            agent_base_url=agent_base_url,
            a2a_endpoint=a2a_endpoint,
            dcr_handler_url=dcr_handler_url,
            dcr_provider=dcr_provider,
            gma_api_url=gma_api_url,
            gma_token_url=_normalize_url(gma_token_url),
            gma_authorization_url=_normalize_url(gma_authorization_url),
            gma_org_id=gma_org_id,
            gma_client_id=(
                environment.get("GOOGLE_MARKETPLACE_GMA_CLIENT_ID")
                or file_gma_client_id
            ),
            gma_client_secret=environment.get(
                "GOOGLE_MARKETPLACE_GMA_CLIENT_SECRET"
            )
            or file_gma_client_secret,
            redirect_uri=_normalize_url(redirect_uri),
            authorization_scope=authorization_scope.strip(),
            client_name_prefix=client_name_prefix,
            request_timeout=timeout,
        )

    @property
    def is_mock_dcr(self) -> bool:
        return self.dcr_provider == "mock"

    @property
    def has_gma_credentials(self) -> bool:
        return bool(self.gma_client_id and self.gma_client_secret)

    @property
    def agent_card_url(self) -> str:
        return f"{self.agent_base_url}/.well-known/agent.json"

    @property
    def message_send_url(self) -> str:
        return f"{self.agent_base_url}{self.a2a_endpoint}"


@dataclass
class DemoState:
    order: dict[str, Any] | None = None
    registered_client: dict[str, str] | None = None
    lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False, compare=False
    )

    def create_order(self) -> dict[str, Any]:
        order_id = f"gmarket-order-{uuid.uuid4()}"
        order = {
            "orderId": order_id,
            "tenantNameSuffix": secrets.token_hex(6),
            "planId": "documentation-agent-demo-plan",
            "entitlementId": f"entitlement-{uuid.uuid4()}",
            "status": "active",
            "createdAt": _utc_timestamp(),
        }
        with self.lock:
            self.order = order
        return dict(order)

    def set_registered_client(
        self, order_id: str, client_id: str, provider: str
    ) -> bool:
        with self.lock:
            if self.order is None or self.order.get("orderId") != order_id:
                return False
            self.registered_client = {
                "orderId": order_id,
                "clientId": client_id,
                "provider": provider,
            }
        return True

    def registered_client_for(self, order_id: str) -> dict[str, str] | None:
        with self.lock:
            if self.order is None or self.order.get("orderId") != order_id:
                return None
            client = self.registered_client
            if client is None or client.get("orderId") != order_id:
                return None
            return dict(client)

    def clear_registered_client(self, order_id: str) -> None:
        with self.lock:
            if (
                self.registered_client is not None
                and self.registered_client.get("orderId") == order_id
            ):
                self.registered_client = None

    def cancel_order(self, order_id: str | None = None) -> dict[str, Any] | None:
        with self.lock:
            order = self.order
            if order is None:
                return None
            if order_id is not None and order.get("orderId") != order_id:
                return None
            canceled = dict(order)
            canceled["status"] = "canceled"
            canceled["canceledAt"] = _utc_timestamp()
            self.order = None
        return canceled


class DemoServerError(Exception):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


def build_rfc_dcr_request(order: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "client_name": "Documentation Agent Google Marketplace Demo",
        "redirect_uris": ["http://127.0.0.1:8000/oauth/callback"],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_basic",
        "scope": "docs:read",
        "marketplace_order_id": order["orderId"],
    }


def build_gma_registration(
    order: Mapping[str, Any],
    *,
    org_id: str,
    redirect_uri: str,
    client_name_prefix: str,
) -> dict[str, Any]:
    tenant_name = f"{client_name_prefix}{order['tenantNameSuffix']}"
    if len(tenant_name) > MAX_GMA_TENANT_NAME:
        raise DemoServerError(
            "GMA tenant name exceeds 50 characters; shorten "
            "GOOGLE_MARKETPLACE_CLIENT_NAME_PREFIX",
            status=400,
        )
    return {
        "name": tenant_name,
        "orgId": org_id,
        "redirectUris": [redirect_uri],
    }


def build_gma_token_request(
    *, client_id: str, client_secret: str
) -> dict[str, str]:
    return {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": GMA_ADMIN_SCOPE,
    }


def build_gma_authorization_url(
    *,
    authorization_url: str,
    client_id: str,
    scope: str,
) -> str:
    return f"{authorization_url}?{urlencode(
        {"client_id": client_id, "response_type": "code", "scope": scope},
        quote_via=quote,
    )}"


def build_gma_token_exchange_request(
    *, code: str, client_id: str, client_secret: str
) -> dict[str, str]:
    return {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
    }


def normalize_gma_token_response(
    response: Mapping[str, Any],
) -> dict[str, str | int | None]:
    access_token = response.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise DemoServerError("SSO token response did not contain access_token")
    expires_in = response.get("expires_in")
    return {
        "accessToken": access_token,
        "expiresIn": expires_in if isinstance(expires_in, int) else None,
    }


def build_mock_dcr_response(order: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "client_id": f"demo-client-{uuid.uuid4()}",
        "client_secret": secrets.token_urlsafe(32),
        "client_id_issued_at": int(time.time()),
        "client_secret_expires_at": 0,
        "client_name": "Documentation Agent Google Marketplace Demo",
        "marketplace_order_id": order["orderId"],
        "registration_access_token": None,
    }


def build_message_send_request(query: str) -> dict[str, Any]:
    message_id = str(uuid.uuid4())
    request_id = str(uuid.uuid4())
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "message/send",
        "params": {
            "message": {
                "kind": "message",
                "role": "user",
                "messageId": message_id,
                "parts": [{"kind": "text", "text": query}],
            },
            "configuration": {
                "blocking": False,
                "acceptedOutputModes": ["text/plain"],
            },
        },
    }


def build_task_get_request(task_id: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "tasks/get",
        "params": {"id": task_id},
    }


def normalize_a2a_response(response: Mapping[str, Any]) -> dict[str, Any]:
    if response.get("jsonrpc") != "2.0":
        raise DemoServerError("The agent returned an invalid JSON-RPC response")
    error = response.get("error")
    if error is not None:
        message = (
            error.get("message")
            if isinstance(error, Mapping) and error.get("message")
            else "unspecified error"
        )
        raise DemoServerError(
            f"The agent returned a JSON-RPC error: {message}", status=502
        )
    result = response.get("result")
    if not isinstance(result, dict):
        raise DemoServerError("The agent returned no JSON-RPC result")
    return result


def upstream_json(
    url: str,
    *,
    method: str,
    payload: Mapping[str, Any] | None = None,
    authorization: str | None = None,
    timeout: float,
) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if authorization:
        headers["Authorization"] = authorization

    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            response_body = response.read(MAX_REQUEST_BYTES + 1)
            if len(response_body) > MAX_REQUEST_BYTES:
                raise DemoServerError("Upstream response is too large")
            content_type = response.headers.get_content_type()
            if content_type != "application/json":
                raise DemoServerError("Upstream did not return JSON")
            return _decode_json(response_body)
    except HTTPError as error:
        detail = _upstream_error_detail(error)
        raise DemoServerError(
            f"Upstream returned HTTP {error.code}: {detail}", status=502
        ) from error
    except (URLError, TimeoutError) as error:
        raise DemoServerError(f"Could not reach upstream: {error}") from error


def register_gma_client(
    config: DemoConfig, order: Mapping[str, Any]
) -> dict[str, Any]:
    missing_settings = []
    if not config.gma_org_id:
        missing_settings.append("GOOGLE_MARKETPLACE_GMA_ORG_ID")
    if not config.gma_client_id:
        missing_settings.append("GOOGLE_MARKETPLACE_GMA_CLIENT_ID")
    if not config.gma_client_secret:
        missing_settings.append("GOOGLE_MARKETPLACE_GMA_CLIENT_SECRET")
    if missing_settings:
        raise DemoServerError(
            "GMA mode requires: " + ", ".join(missing_settings),
            status=400,
        )

    access_token = get_gma_access_token(config)

    registration = build_gma_registration(
        order,
        org_id=config.gma_org_id,
        redirect_uri=config.redirect_uri,
        client_name_prefix=config.client_name_prefix,
    )
    response = upstream_json(
        config.dcr_handler_url,
        method="POST",
        payload=registration,
        authorization=f"Bearer {access_token}",
        timeout=config.request_timeout,
    )
    return normalize_gma_response(response, order)


def get_gma_access_token(config: DemoConfig) -> str:
    token_payload = build_gma_token_request(
        client_id=config.gma_client_id,
        client_secret=config.gma_client_secret,
    )
    token_response = upstream_form_json(
        config.gma_token_url,
        payload=token_payload,
        timeout=config.request_timeout,
    )
    access_token = token_response.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise DemoServerError("GMA token response did not contain an access token")
    return access_token


def gma_delete_url(config: DemoConfig, client_id: str) -> str:
    return f"{config.dcr_handler_url}/{quote(client_id, safe='')}"


def delete_gma_client(config: DemoConfig, client_id: str) -> str:
    access_token = get_gma_access_token(config)
    request = Request(
        gma_delete_url(config, client_id),
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {access_token}",
        },
        method="DELETE",
    )
    try:
        with urlopen(request, timeout=config.request_timeout) as response:
            if response.status == 204:
                return "deleted"
            response.read(MAX_REQUEST_BYTES + 1)
            raise DemoServerError(
                f"GMA client deletion returned HTTP {response.status}"
            )
    except HTTPError as error:
        if error.code == 404:
            return "already_deleted"
        detail = _upstream_error_detail(error)
        raise DemoServerError(
            f"GMA client deletion returned HTTP {error.code}: {detail}"
        ) from error
    except (URLError, TimeoutError) as error:
        raise DemoServerError(f"Could not reach GMA: {error}") from error


def normalize_gma_response(
    response: Mapping[str, Any], order: Mapping[str, Any]
) -> dict[str, Any]:
    client_id = response.get("clientId")
    client_secret = response.get("secret")
    if not isinstance(client_id, str) or not client_id:
        raise DemoServerError("GMA response did not contain clientId")
    if not isinstance(client_secret, str) or not client_secret:
        raise DemoServerError("GMA response did not contain secret")
    return {
        "provider": "gma",
        "client_id": client_id,
        "client_secret": client_secret,
        "name": response.get("name", f"documentation-agent-demo-{order['orderId']}"),
        "marketplace_order_id": order["orderId"],
    }


def upstream_form_json(
    url: str,
    *,
    payload: Mapping[str, str],
    timeout: float,
) -> dict[str, Any]:
    body = urlencode(payload).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            response_body = response.read(MAX_REQUEST_BYTES + 1)
            if len(response_body) > MAX_REQUEST_BYTES:
                raise DemoServerError("Upstream response is too large")
            if response.headers.get_content_type() != "application/json":
                raise DemoServerError("Upstream did not return JSON")
            return _decode_json(response_body)
    except HTTPError as error:
        detail = _upstream_error_detail(error)
        raise DemoServerError(
            f"Upstream returned HTTP {error.code}: {detail}", status=502
        ) from error
    except (URLError, TimeoutError) as error:
        raise DemoServerError(f"Could not reach upstream: {error}") from error


class DemoRequestHandler(BaseHTTPRequestHandler):
    server_version = "GoogleMarketplaceDemo/1.0"

    @property
    def demo_state(self) -> DemoState:
        return self.server.demo_state

    @property
    def demo_config(self) -> DemoConfig:
        return self.server.demo_config

    def do_GET(self) -> None:
        if self.path in {"", "/", "/index.html"}:
            self._serve_file("index.html", "text/html; charset=utf-8")
        elif self.path == "/styles.css":
            self._serve_file("styles.css", "text/css; charset=utf-8")
        elif self.path == "/config":
            self._send_json(
                {
                    "agentBaseURL": self.demo_config.agent_base_url,
                    "a2aEndpoint": self.demo_config.a2a_endpoint,
                    "dcrProvider": self.demo_config.dcr_provider,
                    "dcrEndpoint": self.demo_config.dcr_handler_url,
                    "gmaAuthorizationUrl": (
                        self.demo_config.gma_authorization_url
                    ),
                    "authorizationScope": self.demo_config.authorization_scope,
                    "dcrMode": {
                        "mock": "local mock",
                        "gma": "Red Hat SSO GMA",
                        "rfc": "remote RFC DCR",
                    }[self.demo_config.dcr_provider],
                    "gmaCredentialsConfigured": (
                        self.demo_config.has_gma_credentials
                    ),
                    "gmaOrgIdConfigured": bool(self.demo_config.gma_org_id),
                }
            )
        elif self.path == "/health":
            self._send_json({"status": "healthy"})
        else:
            self._send_json({"error": "not found"}, status=404)

    def do_POST(self) -> None:
        routes = {
            "/api/discover": self._handle_discover,
            "/api/order": self._handle_order,
            "/api/dcr": self._handle_dcr,
            "/api/token": self._handle_token_exchange,
            "/api/message/send": self._handle_message_send,
            "/api/task": self._handle_task,
            "/api/cleanup": self._handle_cleanup,
            "/dcr": self._handle_local_dcr,
        }
        handler = routes.get(urlparse(self.path).path)
        if handler is None:
            self._send_json({"error": "not found"}, status=404)
            return
        try:
            handler()
        except DemoServerError as error:
            self._send_json({"error": str(error)}, status=error.status)
        except (KeyError, TypeError, ValueError) as error:
            self._send_json({"error": f"Invalid request: {error}"}, status=400)

    def log_message(self, format: str, *args: Any) -> None:
        print(f"{self.address_string()} {self.command} {self.path}", flush=True)

    def _handle_discover(self) -> None:
        card = upstream_json(
            self.demo_config.agent_card_url,
            method="GET",
            timeout=self.demo_config.request_timeout,
        )
        self._send_json({"agentCard": card})

    def _handle_order(self) -> None:
        self._read_json(require_empty=True)
        self._send_json({"order": self.demo_state.create_order()})

    def _handle_dcr(self) -> None:
        payload = self._read_json()
        order_id = payload.get("orderId")
        with self.demo_state.lock:
            order = self.demo_state.order
            if order is None or order.get("orderId") != order_id:
                raise DemoServerError("Create and select an order first", status=400)
            order_copy = dict(order)

        if self.demo_config.is_mock_dcr:
            response = build_mock_dcr_response(order_copy)
        elif self.demo_config.dcr_provider == "gma":
            response = register_gma_client(self.demo_config, order_copy)
        else:
            response = upstream_json(
                self.demo_config.dcr_handler_url,
                method="POST",
                payload=build_rfc_dcr_request(order_copy),
                timeout=self.demo_config.request_timeout,
            )
        client_id = response.get("client_id")
        if not isinstance(client_id, str) or not client_id:
            raise DemoServerError("DCR response did not contain client_id")
        if not self.demo_state.set_registered_client(
            order_id, client_id, self.demo_config.dcr_provider
        ):
            raise DemoServerError("The active order changed; retry the flow", status=409)
        self._send_json({"client": response})

    def _handle_local_dcr(self) -> None:
        registration = self._read_json()
        order_id = registration.get("marketplace_order_id")
        if not isinstance(order_id, str) or not order_id:
            raise ValueError("marketplace_order_id is required")
        response = build_mock_dcr_response({"orderId": order_id})
        self._send_json(response, status=201)

    def _handle_token_exchange(self) -> None:
        payload = self._read_json()
        order_id = payload.get("orderId")
        code = payload.get("code")
        client_id = payload.get("client_id")
        client_secret = payload.get("client_secret")
        if not isinstance(order_id, str) or not order_id:
            raise ValueError("orderId must be a non-empty string")
        if not isinstance(code, str) or not code.strip():
            raise ValueError("code must be a non-empty string")
        if not isinstance(client_id, str) or not client_id:
            raise ValueError("client_id must be a non-empty string")
        if not isinstance(client_secret, str) or not client_secret:
            raise ValueError("client_secret must be a non-empty string")
        if self.demo_config.dcr_provider != "gma":
            raise DemoServerError(
                "Authorization-code exchange requires GMA mode", status=400
            )

        registered_client = self.demo_state.registered_client_for(order_id)
        if registered_client is None:
            raise DemoServerError("Register a client first", status=400)
        if registered_client["clientId"] != client_id:
            raise DemoServerError(
                "client_id does not match the registered client", status=400
            )

        token_response = upstream_form_json(
            self.demo_config.gma_token_url,
            payload=build_gma_token_exchange_request(
                code=code.strip(),
                client_id=client_id,
                client_secret=client_secret,
            ),
            timeout=self.demo_config.request_timeout,
        )
        self._send_json(normalize_gma_token_response(token_response))

    def _handle_message_send(self) -> None:
        payload = self._read_json()
        query = payload.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string")
        authorization = None
        authorization_header = self.headers.get("Authorization")
        if authorization_header:
            authorization = authorization_header

        response = self._a2a_json(
            build_message_send_request(query.strip()),
            authorization=authorization,
        )
        self._send_json({"a2aResponse": response})

    def _handle_task(self) -> None:
        payload = self._read_json()
        task_id = payload.get("taskId")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError("taskId must be a non-empty string")
        authorization = self.headers.get("Authorization")
        response = self._a2a_json(
            build_task_get_request(task_id),
            authorization=authorization,
        )
        self._send_json({"a2aResponse": response})

    def _a2a_json(
        self, payload: Mapping[str, Any], *, authorization: str | None
    ) -> dict[str, Any]:
        response = upstream_json(
            self.demo_config.message_send_url,
            method="POST",
            payload=payload,
            authorization=authorization,
            timeout=self.demo_config.request_timeout,
        )
        return normalize_a2a_response(response)

    def _handle_cleanup(self) -> None:
        payload = self._read_json()
        order_id = payload.get("orderId")
        registered_client = self.demo_state.registered_client_for(order_id)

        if self.demo_config.dcr_provider == "gma":
            if registered_client is None:
                deletion_status = "not_registered"
            else:
                deletion_status = delete_gma_client(
                    self.demo_config, registered_client["clientId"]
                )
        elif self.demo_config.dcr_provider == "mock":
            deletion_status = "simulated"
        else:
            deletion_status = "not_supported_by_rfc_config"

        canceled = self.demo_state.cancel_order(order_id)
        self.demo_state.clear_registered_client(order_id)
        self._send_json(
            {
                "canceledOrder": canceled,
                "clientDeletion": {
                    "provider": self.demo_config.dcr_provider,
                    "status": deletion_status,
                },
            }
        )

    def _read_json(
        self, require_empty: bool = False
    ) -> dict[str, Any] | Mapping[str, Any]:
        content_length = int(self.headers.get("Content-Length", "0"))
        if content_length > MAX_REQUEST_BYTES:
            raise DemoServerError("request body is too large", status=413)
        if require_empty and content_length:
            raise ValueError("request body must be empty")
        if content_length == 0:
            return {}
        body = self.rfile.read(content_length)
        value = _decode_json(body)
        if not isinstance(value, dict):
            raise TypeError("JSON body must be an object")
        return value

    def _serve_file(self, filename: str, content_type: str) -> None:
        file_path = EXAMPLE_DIR / filename
        try:
            content = file_path.read_bytes()
        except OSError as error:
            self._send_json({"error": "UI file is unavailable"}, status=500)
            raise DemoServerError("UI file is unavailable", status=500) from error
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _send_json(self, payload: Mapping[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def _read_config_file(path: Path) -> dict[str, Any]:
    try:
        value = _decode_json(path.read_text(encoding="utf-8").encode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid config file {path}: {error}") from error
    if not isinstance(value, dict):
        raise TypeError(f"Config file {path} must contain a JSON object")
    return value


def _config_text(config: Mapping[str, Any], key: str) -> str:
    value = config.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(f"Config value {key} must be a string")
    return value.strip()


def _decode_json(body: bytes | str) -> Any:
    try:
        return json.loads(body)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise DemoServerError("Response is not valid JSON", status=502) from error


def _normalize_url(value: str) -> str:
    if not value:
        raise ValueError("URL cannot be empty")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid HTTP(S) URL: {value}")
    if parsed.username or parsed.password:
        raise ValueError("URLs may not contain credentials")
    return value.rstrip("/")


def _normalize_path(value: str) -> str:
    if not value.startswith("/"):
        raise ValueError(f"Endpoint must start with /: {value}")
    if value != "/" and value.endswith("/"):
        value = value.rstrip("/")
    return value


def _is_local_dcr_url(value: str) -> bool:
    return not value or value.startswith("/")


def _is_gma_url(value: str) -> bool:
    return urlparse(value).path.rstrip("/").endswith("/apis/beta/acs/v1")


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _upstream_error_detail(error: HTTPError) -> str:
    try:
        body = error.read(MAX_REQUEST_BYTES)
        detail = json.loads(body)
        if isinstance(detail, dict):
            safe_fields: list[str] = []
            for key in (
                "error",
                "error_description",
                "detail",
                "message",
                "field",
            ):
                value = detail.get(key)
                if (
                    isinstance(value, str)
                    and value
                    and value not in safe_fields
                ):
                    safe_fields.append(value)
            if safe_fields:
                return ": ".join(safe_fields)
    except (OSError, UnicodeError, json.JSONDecodeError):
        pass
    return error.reason or "no details"


def main() -> None:
    config = DemoConfig.from_env()
    port = int(os.environ.get("GOOGLE_MARKETPLACE_DEMO_PORT", "8000"))
    server = ThreadingHTTPServer((LOCAL_ADDRESS, port), DemoRequestHandler)
    server.demo_config = config
    server.demo_state = DemoState()
    print(f"Google Marketplace demo UI: http://{LOCAL_ADDRESS}:{port}")
    print(f"A2A agent base URL: {config.agent_base_url}")
    print(
        "DCR mode: "
        + ("local mock (/dcr)" if config.is_mock_dcr else config.dcr_handler_url)
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
