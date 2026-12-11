#!/usr/bin/env bash

set -euo pipefail

show_usage() {
  cat <<'USAGE'
Usage:
  scripts/check_clients.sh [env-file] [--config <path>]

List matching GMA clients, choose which to delete, then type DELETE to confirm.
Press Enter or q at the selection prompt to leave all clients untouched.

The config file contains the GMA OAuth credentials. An optional environment
file may override GOOGLE_MARKETPLACE_GMA_API_URL,
GOOGLE_MARKETPLACE_GMA_TOKEN_URL, and GOOGLE_MARKETPLACE_GMA_ORG_ID.

Examples:
  scripts/check_clients.sh
  scripts/check_clients.sh .env.stage
USAGE
}

usage() {
  show_usage >&2
  exit 2
}

if [[ $# -eq 1 && ( "$1" == "-h" || "$1" == "--help" ) ]]; then
  show_usage
  exit 0
fi

env_file=""
if [[ $# -gt 0 && "$1" != --* ]]; then
  env_file="$1"
  shift
  if [[ "$env_file" != /* ]]; then
    env_file="$PWD/$env_file"
  fi
  if [[ ! -f "$env_file" ]]; then
    printf 'Environment file not found: %s\n' "${env_file##*/}" >&2
    exit 1
  fi

  set +x
  set -a
  # shellcheck source=/dev/null
  source "$env_file"
  set +a
  set +x
fi

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
gma_api_url="${GOOGLE_MARKETPLACE_GMA_API_URL:-}"
gma_token_url="${GOOGLE_MARKETPLACE_GMA_TOKEN_URL:-}"
gma_org_id="${GOOGLE_MARKETPLACE_GMA_ORG_ID:-}"

if ! command -v python3 >/dev/null 2>&1; then
  printf 'python3 is required.\n' >&2
  exit 1
fi

# Keep unrelated env-file values, including A2A credentials, out of Python.
exec env -i "PATH=$PATH" python3 - "$repo_root" "$gma_api_url" "$gma_token_url" "$gma_org_id" "$@" <<'PY'
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_GMA_API_URL = (
    "https://sso.stage.redhat.com/auth/realms/redhat-external/apis/beta/acs/v1"
)
DEFAULT_GMA_TOKEN_URL = (
    "https://sso.stage.redhat.com/auth/realms/redhat-external/"
    "protocol/openid-connect/token"
)
GMA_ADMIN_SCOPE = "api.iam.clients.gma"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


class ClientToolError(Exception):
    pass


class HttpFailure(ClientToolError):
    def __init__(self, operation: str, status: int) -> None:
        super().__init__(f"{operation} returned HTTP {status}.")
        self.operation = operation
        self.status = status


class RefuseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = build_opener(RefuseRedirect)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="List and interactively delete demo clients through the GMA tenant API."
    )
    parser.add_argument("repo_root", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("gma_api_override", help=argparse.SUPPRESS)
    parser.add_argument("gma_token_override", help=argparse.SUPPRESS)
    parser.add_argument("gma_org_override", help=argparse.SUPPRESS)
    parser.add_argument(
        "--config",
        type=Path,
        help="demo config file (defaults to examples/google-marketplace-demo/config.json)",
    )
    args = parser.parse_args(sys.argv[1:])
    return args


def load_config(repo_root: Path, config_path: Path | None) -> dict[str, Any]:
    if config_path is not None:
        selected_path = config_path
    else:
        selected_path = repo_root / "examples/google-marketplace-demo/config.json"
        if not selected_path.is_file():
            selected_path = repo_root / "examples/google-marketplace-demo/config.example.json"
    try:
        config = json.loads(selected_path.read_text(encoding="utf-8"))
    except OSError:
        raise ClientToolError(f"Could not read demo config: {selected_path}") from None
    except json.JSONDecodeError:
        raise ClientToolError(f"Demo config is not valid JSON: {selected_path}") from None
    if not isinstance(config, dict):
        raise ClientToolError(f"Demo config must be a JSON object: {selected_path}")
    return config


def config_value(config: dict[str, Any], key: str, override: str = "") -> str:
    value = override or config.get(key) or ""
    return value.strip() if isinstance(value, str) else ""


def gma_settings(args: argparse.Namespace, config: dict[str, Any]) -> dict[str, str]:
    client_id = config_value(config, "gma_client_id")
    client_secret = config_value(config, "gma_client_secret")
    org_id = config_value(config, "gma_org_id", args.gma_org_override)
    token_url = config_value(config, "gma_token_url", args.gma_token_override)
    api_url = config_value(config, "gma_api_url", args.gma_api_override)
    if not api_url:
        dcr_url = config_value(config, "dcr_handler_url")
        api_url = dcr_url if dcr_url.startswith("https://") else DEFAULT_GMA_API_URL
    if not token_url:
        token_url = DEFAULT_GMA_TOKEN_URL
    prefix = config_value(config, "client_name_prefix")

    missing = [
        name
        for name, value in (
            ("gma_client_id", client_id),
            ("gma_client_secret", client_secret),
            ("gma_org_id", org_id),
            ("client_name_prefix", prefix),
        )
        if not value
    ]
    if missing:
        raise ClientToolError("Missing required config.json values: " + ", ".join(missing))
    validate_https_url(api_url, "gma_api_url")
    validate_https_url(token_url, "gma_token_url")
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "org_id": org_id,
        "token_url": token_url,
        "api_url": api_url.rstrip("/"),
        "prefix": prefix,
    }


def validate_https_url(value: str, name: str) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise ClientToolError(f"{name} must be an absolute HTTPS URL without embedded credentials.")


def request_json(
    url: str,
    *,
    operation: str,
    method: str = "POST",
    data: dict[str, str] | None = None,
    bearer_token: str | None = None,
) -> Any:
    headers = {"Accept": "application/json"}
    body = None
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(data).encode("utf-8")
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"

    request = Request(url, data=body, headers=headers, method=method)
    try:
        with HTTP.open(request, timeout=20) as response:
            payload = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        raise HttpFailure(operation, error.code) from None
    except URLError:
        raise ClientToolError(f"Could not reach the GMA service for {operation}.") from None
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ClientToolError(f"The GMA service returned an oversized response for {operation}.")
    try:
        return json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ClientToolError(f"The GMA service returned invalid JSON for {operation}.") from None


def get_access_token(settings: dict[str, str]) -> str:
    response = request_json(
        settings["token_url"],
        operation="GMA client-credentials token request",
        data={
            "grant_type": "client_credentials",
            "client_id": settings["client_id"],
            "client_secret": settings["client_secret"],
            "scope": GMA_ADMIN_SCOPE,
        },
    )
    token = response.get("access_token") if isinstance(response, dict) else None
    if not isinstance(token, str) or not token:
        raise ClientToolError("The GMA token response did not contain an access token.")
    return token


def unwrap_client_page(payload: Any) -> tuple[list[dict[str, Any]], str | None]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)], None
    if isinstance(payload, dict):
        if isinstance(payload.get("clientId"), str):
            return [payload], None
        next_token = payload.get("nextPageToken") or payload.get("next_page_token")
        if next_token is not None and not isinstance(next_token, str):
            raise ClientToolError("The GMA client listing returned an invalid page token.")
        for key in ("clients", "items", "results", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)], next_token
            if isinstance(value, dict):
                try:
                    rows, nested_token = unwrap_client_page(value)
                    return rows, next_token or nested_token
                except ClientToolError:
                    pass
        raise ClientToolError("The GMA client listing response did not contain a client collection.")
    raise ClientToolError("The GMA client listing response was not a JSON collection.")


def list_matching_clients(settings: dict[str, str], token: str) -> list[dict[str, str]]:
    clients: dict[str, dict[str, str]] = {}
    page_token: str | None = None
    seen_page_tokens: set[str] = set()
    while True:
        params = {"orgId": settings["org_id"]}
        if page_token:
            if page_token in seen_page_tokens:
                raise ClientToolError("The GMA client listing repeated a pagination token.")
            seen_page_tokens.add(page_token)
            params["pageToken"] = page_token
        url = f"{settings['api_url']}?{urlencode(params)}"
        payload = request_json(
            url,
            operation="GMA client listing",
            method="GET",
            bearer_token=token,
        )
        rows, next_page_token = unwrap_client_page(payload)
        for item in rows:
            name = item.get("name") or item.get("clientName")
            client_id = item.get("clientId") or item.get("client_id")
            org_id = item.get("orgId") or item.get("org_id")
            if (
                isinstance(name, str)
                and name.startswith(settings["prefix"])
                and isinstance(client_id, str)
                and client_id
                and (not isinstance(org_id, str) or org_id == settings["org_id"])
            ):
                clients[client_id] = {"client_id": client_id, "name": name}
        if not next_page_token:
            break
        page_token = next_page_token
    return sorted(clients.values(), key=lambda item: (item["name"].casefold(), item["client_id"]))


def safe_text(value: str) -> str:
    return "".join(character if character.isprintable() else " " for character in value)


def print_clients(clients: list[dict[str, str]], title: str) -> None:
    print(title)
    print(f"{'#':>3}  {'Client ID':<42}  Name")
    for index, client in enumerate(clients, start=1):
        client_id = safe_text(client["client_id"])
        name = safe_text(client["name"])
        print(f"{index:>3}  {client_id:<42}  {name}")


def read_tty(prompt: str) -> str:
    try:
        with open("/dev/tty", encoding="utf-8") as terminal:
            print(prompt, end="", file=sys.stderr, flush=True)
            return terminal.readline().strip()
    except OSError:
        raise ClientToolError("This option needs an interactive terminal or explicit CLIENT_ID values.") from None


def choose_clients(clients: list[dict[str, str]]) -> list[dict[str, str]]:
    choice = read_tty(
        "Delete client numbers separated by commas, 'all', or Enter to keep all: "
    )
    if choice.lower() in {"", "q", "quit", "cancel"}:
        return []
    if choice.lower() == "all":
        return clients
    try:
        indexes = [int(value.strip()) for value in choice.split(",") if value.strip()]
    except ValueError:
        raise ClientToolError("Enter client numbers separated by commas, 'all', or press Enter to skip.") from None
    if not indexes or any(index < 1 or index > len(clients) for index in indexes):
        raise ClientToolError("Selection contains an invalid client number.")
    return [clients[index - 1] for index in dict.fromkeys(indexes)]


def delete_client(settings: dict[str, str], token: str, client: dict[str, str]) -> str:
    url = f"{settings['api_url']}/{quote(client['client_id'], safe='')}"
    request = Request(
        url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
        method="DELETE",
    )
    try:
        with HTTP.open(request, timeout=20) as response:
            if response.status in {200, 202, 204}:
                return "deleted"
    except HTTPError as error:
        if error.code == 404:
            return "already gone"
        raise HttpFailure("GMA client deletion", error.code) from None
    except URLError:
        raise ClientToolError("Could not reach the GMA service for client deletion.") from None
    raise ClientToolError("The GMA service returned an unexpected response for client deletion.")


def friendly_error(error: Exception) -> str:
    if isinstance(error, HttpFailure) and error.status in {400, 401} and "token request" in error.operation:
        return (
            f"{error.operation} returned HTTP {error.status}. Check the GMA credentials "
            "and api.iam.clients.gma scope in config.json."
        )
    if isinstance(error, HttpFailure) and error.operation == "GMA client listing":
        if error.status == 403:
            return (
                "GMA client listing returned HTTP 403. Check that the config.json GMA "
                "credentials have the api.iam.clients.gma permission."
            )
        if error.status in {404, 405}:
            return (
                "The configured GMA endpoint does not expose client listing at its collection URL "
                "(HTTP 404/405)."
            )
    return str(error)


def main() -> int:
    args = parse_args()
    config = load_config(args.repo_root, args.config)
    settings = gma_settings(args, config)
    token = get_access_token(settings)
    clients = list_matching_clients(settings, token)

    print(f"Client name prefix: {settings['prefix']}")
    if not clients:
        print("No matching clients found.")
        return 0
    print_clients(clients, f"Found {len(clients)} matching client(s):")

    selected = choose_clients(clients)
    if not selected:
        print("No clients deleted.")
        return 0
    print_clients(selected, "Selected client(s):")

    confirmation = read_tty("Type DELETE to remove the selected clients: ")
    if confirmation != "DELETE":
        print("Deletion canceled.")
        return 0
    for client in selected:
        result = delete_client(settings, token, client)
        print(f"{result}: {client['client_id']}  {client['name']}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nCanceled.", file=sys.stderr)
        raise SystemExit(130)
    except ClientToolError as error:
        print(f"Error: {friendly_error(error)}", file=sys.stderr)
        raise SystemExit(1)
PY
