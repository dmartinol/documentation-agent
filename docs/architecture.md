# Architecture

## Selected deployment shape

The Documentation Agent is a separate A2A service. It accepts A2A requests and
uses an LCORE sidecar in the same Kubernetes pod. LCORE retrieves through
exactly one configured MCP server. Both containers may use one
deployment-owned OpenAI-compatible model triplet. The agent and LCORE
communicate over loopback; only the agent is exposed by a Service and Ingress.

~~~mermaid
sequenceDiagram
    participant Caller as Calling agent
    participant Agent as Documentation Agent
    participant LLM as Shared deployment-owned model
    participant LCORE as LCORE sidecar
    participant MCP as One configured MCP server

    Caller->>Agent: A2A message/send and bearer token
    Agent->>Agent: introspect issuer, audience, scopes
    Agent->>LLM: typed tool-loop turn
    LLM-->>Agent: clarify or search_documentation(query)
    Agent->>LCORE: A2A JSON-RPC query and MCP-HEADERS
    LCORE->>LLM: process retrieval with shared model triplet
    LCORE->>MCP: retrieve with task-bound caller token
    MCP-->>LCORE: results
    LCORE-->>Agent: answer text and structured references
    Agent->>LLM: bounded observation
    LLM-->>Agent: structured answer
    Agent-->>Caller: Sources, Gaps, and limitations
~~~

## Control and data planes

| Plane | Owner | Responsibilities |
| --- | --- | --- |
| Control | Documentation Agent | Clarification, query strategy, follow-up decisions, synthesis, formatting, output validation, workflow limits |
| Data | LCORE | Retrieval execution for one configured MCP server |

The agent controls its reasoning through a deployment-owned OpenAI-compatible
provider, and the same administrator-configured base URL, model, and API key
may be configured in both containers. LCORE is not the agent's model gateway.
The agent never sends its decision prompts, consolidation requests, caller
tokens, or metadata to LCORE except the documented `MCP-HEADERS` credential
envelope for the configured MCP server.

## Authentication

`AGENT_ENV` selects the deployment environment. `AUTH_MODE` is `oauth` or
`none`; `none` is accepted only in `dev`.

OAuth-protected deployments require:

- `A2A_AUTH_ISSUER`
- `A2A_AUTH_AUTHORIZATION_URL`
- `A2A_AUTH_TOKEN_URL`
- `A2A_AUTH_INTROSPECTION_URL`
- `A2A_AUTH_CLIENT_ID`
- `A2A_AUTH_CLIENT_SECRET`
- `A2A_AUTH_AUDIENCE`
- one or more `A2A_AUTH_REQUIRED_SCOPES`
- optional `A2A_AUTH_ALLOWED_SCOPES`

The server validates each bearer token by introspection. It rejects inactive
tokens, wrong issuers, wrong audiences, missing required scopes, and scopes
outside the optional allowlist. The validated token is bound to the A2A task
and forwarded unchanged only to the MCP server named by `MCP_SERVER_NAME`.

`A2A_AUTH_CLIENT_ID` and `A2A_AUTH_CLIENT_SECRET` identify the Documentation
Agent's confidential introspection client. The agent sends them as HTTP Basic
credentials when calling `A2A_AUTH_INTROSPECTION_URL`; they are not the
caller's bearer token and are not the client credentials created through DCR.

The Agent Card advertises an OAuth 2.0 authorization-code scheme. An optional,
deployment-configurable DCR extension can advertise a generic registration
endpoint through `A2A_AUTH_DCR_*`; no provider-specific DCR defaults exist.

## Chart

`charts/documentation-agent` deploys:

- one Deployment containing the Documentation Agent and LCORE containers;
- one agent Service;
- one optional Ingress;
- one agent ConfigMap;
- one LCORE ConfigMap rendered by `charts/lcore`.

There is no demo UI, LCORE Service, LCORE Deployment, RAG, BYOK, OKP, REST, or
inline-retrieval option. `charts/lcore` is a library subchart that validates
that `lcore.mcpServers` has exactly one entry and supplies the LCORE ConfigMap
and sidecar templates.

Staging overrides are available in
`charts/documentation-agent/values-staging.yaml.example`. They configure
`sso.stage.redhat.com` and `docs-mcp.stage.api.redhat.com`.
