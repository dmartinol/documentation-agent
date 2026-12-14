#!/usr/bin/env bash

set -euo pipefail

usage() {
  printf 'Usage: %s <env-file>\n' "${0##*/}" >&2
  exit 2
}

if [[ $# -ne 1 ]]; then
  usage
fi

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
env_file="$1"

if [[ "$env_file" != /* ]]; then
  env_file="$PWD/$env_file"
fi

if [[ ! -f "$env_file" ]]; then
  printf 'Environment file not found: %s\n' "${env_file##*/}" >&2
  exit 1
fi

set -a
# shellcheck source=/dev/null
source "$env_file"
set +a

required=(
  AGENT_ENV
  AUTH_MODE
  PUBLIC_URL
  AGENT_LLM_BASE_URL
  AGENT_LLM_MODEL
  AGENT_LLM_API_KEY
  MCP_SERVER_NAME
  A2A_AUTH_ISSUER
  A2A_AUTH_AUTHORIZATION_URL
  A2A_AUTH_TOKEN_URL
  A2A_AUTH_INTROSPECTION_URL
  A2A_AUTH_CLIENT_ID
  A2A_AUTH_CLIENT_SECRET
  A2A_AUTH_AUDIENCE
  A2A_AUTH_REQUIRED_SCOPES
)

for variable in "${required[@]}"; do
  if [[ -z "${!variable:-}" ]]; then
    printf 'Missing required configuration: %s\n' "$variable" >&2
    exit 1
  fi
done

if [[ "$AGENT_ENV" != "staging" ]]; then
  printf 'AGENT_ENV must be staging.\n' >&2
  exit 1
fi

if [[ "$AUTH_MODE" != "oauth" ]]; then
  printf 'AUTH_MODE must be oauth.\n' >&2
  exit 1
fi

if [[ "$MCP_SERVER_NAME" != "docs-mcp" ]]; then
  printf 'MCP_SERVER_NAME must be docs-mcp.\n' >&2
  exit 1
fi

case "$PUBLIC_URL" in
  http://*|https://*) ;;
  *)
    printf 'PUBLIC_URL must be an absolute http or https URL.\n' >&2
    exit 1
    ;;
esac

ingress_enabled="true"
case "$PUBLIC_URL" in
  http://localhost:*|http://localhost|http://127.0.0.1:*|http://127.0.0.1)
    ingress_enabled="false"
    ;;
esac

namespace="knowledge-agent-demo"
release="documentation-agent"

if ! namespace_ref="$(kubectl get namespace "$namespace" --ignore-not-found -o name 2>/dev/null)"; then
  printf 'Unable to verify namespace: %s\n' "$namespace" >&2
  exit 1
fi

if [[ -z "$namespace_ref" ]]; then
  printf 'Namespace does not exist: %s\n' "$namespace" >&2
  exit 1
fi

kubectl -n "$namespace" create secret generic documentation-agent-secrets \
  --from-literal=AGENT_LLM_API_KEY="$AGENT_LLM_API_KEY" \
  --from-literal=A2A_AUTH_CLIENT_ID="$A2A_AUTH_CLIENT_ID" \
  --from-literal=A2A_AUTH_CLIENT_SECRET="$A2A_AUTH_CLIENT_SECRET" \
  --dry-run=client -o yaml | kubectl apply -f -

ingress_host="${PUBLIC_URL#http://}"
ingress_host="${ingress_host#https://}"
ingress_host="${ingress_host%%/*}"
ingress_host="${ingress_host%%:*}"

tls_enabled="false"
if [[ "$PUBLIC_URL" == https://* ]]; then
  if [[ "$ingress_enabled" == "true" ]]; then
    if ! kubectl -n "$namespace" get secret documentation-agent-tls >/dev/null 2>&1; then
      printf 'HTTPS requires the documentation-agent-tls Secret.\n' >&2
      exit 1
    fi
    tls_enabled="true"
  fi
fi

deployment_values="$(mktemp)"
chmod 600 "$deployment_values"
trap 'rm -f "$deployment_values"' EXIT

{
  printf '%s\n' \
    'agent:' \
    '  image:' \
    "    repository: \"${AGENT_IMAGE_REPOSITORY:-quay.io/dmartino/documentation-agent}\"" \
    "    tag: \"${AGENT_IMAGE_TAG:-dev}\"" \
    "  environment: \"$AGENT_ENV\"" \
    "  authMode: \"$AUTH_MODE\"" \
    "  publicUrl: \"$PUBLIC_URL\"" \
    "  mcpServerName: \"$MCP_SERVER_NAME\"" \
    '  llm:' \
    "    baseUrl: \"$AGENT_LLM_BASE_URL\"" \
    "    model: \"$AGENT_LLM_MODEL\"" \
    '  oauth:' \
    "    issuer: \"$A2A_AUTH_ISSUER\"" \
    "    authorizationUrl: \"$A2A_AUTH_AUTHORIZATION_URL\"" \
    "    tokenUrl: \"$A2A_AUTH_TOKEN_URL\"" \
    "    introspectionUrl: \"$A2A_AUTH_INTROSPECTION_URL\"" \
    "    audience: \"$A2A_AUTH_AUDIENCE\"" \
    '    requiredScopes:'

  read -r -a scopes <<< "$A2A_AUTH_REQUIRED_SCOPES"
  for scope in "${scopes[@]}"; do
    printf '      - "%s"\n' "$scope"
  done

  printf '%s\n' '    allowedScopes:'
  for scope in "${scopes[@]}"; do
    printf '      - "%s"\n' "$scope"
  done

  printf '%s\n' \
    'lcore:' \
    '  image:' \
    "    repository: \"${LCORE_IMAGE_REPOSITORY:-quay.io/lightspeed-core/lightspeed-stack}\"" \
    "    tag: \"${LCORE_IMAGE_TAG:-latest}\""

  printf '%s\n' \
    'ingress:' \
    "  enabled: $ingress_enabled" \
    "  host: \"$ingress_host\"" \
    '  tls:' \
    "    enabled: $tls_enabled" \
    '    secretName: documentation-agent-tls'
} > "$deployment_values"

helm dependency update --skip-refresh "$repo_root/charts/documentation-agent"

helm template "$release" "$repo_root/charts/documentation-agent" \
  --namespace "$namespace" \
  --values "$repo_root/charts/documentation-agent/values-staging.yaml.example" \
  --values "$deployment_values" >/dev/null

helm upgrade --install "$release" "$repo_root/charts/documentation-agent" \
  --namespace "$namespace" \
  --values "$repo_root/charts/documentation-agent/values-staging.yaml.example" \
  --values "$deployment_values" \
  --wait \
  --timeout 10m

kubectl -n "$namespace" rollout status deployment/"$release"
kubectl -n "$namespace" get pods \
  -l app.kubernetes.io/instance="$release"
