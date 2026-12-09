# Documentation Agent

`documentation-agent` is a platform-neutral A2A service extracted from the
Knowledge Search Agent. The agent owns clarification, query strategy,
synthesis, and output rendering. LCORE remains a retrieval-only sidecar that
queries exactly one configured MCP server.

## Runtime contract

- Upstream LCORE transport: A2A only, selected by `LCORE_RETRIEVER=a2a`.
- Deployment: one agent container and one LCORE container in the same pod.
- Kubernetes exposure: one agent Service and optional Ingress; no LCORE Service.
- Authentication: OAuth token introspection outside development.
- Development: `AGENT_ENV=dev` and `AUTH_MODE=none` with one local MCP server.
- Caller credentials: validated, bound to one A2A task, and forwarded unchanged
  in `MCP-HEADERS` only to the configured MCP server.
- Chart: `charts/documentation-agent`, with LCORE templates supplied by the
  `charts/lcore` library subchart.

The Google Marketplace integration is intentionally absent from this
repository.

## Development

```sh
uv sync --frozen
make ci
```

`make build` uses Podman when it is installed and falls back to Docker.
Override the container engine with `CONTAINER_ENGINE=<command>`.

See `docs/architecture.md`, `docs/workflow-loop.md`, and
`docs/open-questions.md` for the service boundaries and unresolved upstream
contracts.
