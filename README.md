# Documentation Agent

`documentation-agent` is the platform-neutral A2A service extracted from the
Knowledge Search Agent. It owns clarification, search strategy, synthesis, and
output rendering. LCORE remains a retrieval-only sidecar that queries exactly
one configured MCP server.

## Current target

- LCORE upstream transport: A2A only, with `LCORE_RETRIEVER=a2a`.
- Runtime: one agent container plus one LCORE sidecar container.
- Kubernetes exposure: only the agent Service and Ingress/Gateway.
- Authentication: OAuth token introspection outside development.
- Development mode: one local no-auth MCP server.
- Chart: `charts/documentation-agent`, with LCORE templates supplied by
  `charts/lcore`.

The Google Marketplace integration is intentionally absent from this
repository. It belongs in `google-documentation-agent`.

## Development

```sh
uv sync --frozen
make ci
```

See `docs/architecture.md`, `docs/workflow-loop.md`, and
`docs/open-questions.md` for the current boundaries and unresolved upstream
contracts.

