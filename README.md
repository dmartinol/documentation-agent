# Documentation Agent

`documentation-agent` is a platform-neutral A2A service extracted from the
Knowledge Search Agent. The agent owns clarification, query strategy,
synthesis, and output rendering. LCORE remains the retrieval sidecar and
uses the same deployment-configured model provider for its sidecar processing.

## Runtime contract

- Upstream LCORE transport: A2A only, selected by `LCORE_RETRIEVER=a2a`.
- Deployment: one agent container and one LCORE container in the same pod.
- Kubernetes exposure: one agent Service and optional Ingress; no LCORE Service.
- Authentication: OAuth token introspection outside development.
- Development: `AGENT_ENV=dev` and `AUTH_MODE=none` with one local MCP server.
- Model: one administrator-configured OpenAI-compatible `model`, base URL, and
  API key are shared by the Documentation Agent and LCORE.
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

To deploy the chart to `knowledge-agent-demo`, provide a populated environment
file:

```sh
scripts/deploy.sh .env.stage
```

The namespace must already exist; the deployment script does not create it.

For temporary local access, set `PUBLIC_URL=http://localhost:8888`. The script
disables the external Ingress for local URLs; use:

```sh
kubectl -n knowledge-agent-demo port-forward svc/documentation-agent 8888:80
```

When the real external URL is known, update `PUBLIC_URL` in the environment
file and rerun the deployment script. The chart uses a ConfigMap checksum and
automatically restarts the agent when `PUBLIC_URL` changes.

Build and push the agent image with:

```sh
make push-image
```

Images default to the `linux/amd64` platform expected by the deployment
cluster. Override the platform with `IMAGE_PLATFORM` when needed, the
repository and tag with `IMAGE_REPOSITORY` and `IMAGE_TAG`, or set the matching
`AGENT_IMAGE_REPOSITORY` and `AGENT_IMAGE_TAG` values in the deployment
environment file. Override the LCORE sidecar image at deployment with
`LCORE_IMAGE_REPOSITORY` and `LCORE_IMAGE_TAG`; the defaults are
`quay.io/lightspeed-core/lightspeed-stack:latest`. Build and push use Podman
when it is installed and fall back to Docker. Override the container engine
with `CONTAINER_ENGINE=<command>`.

## Helm chart publication

CI packages `charts/documentation-agent` on every build. Every successful push
to `main` publishes two chart versions to GHCR:

- `<chart-version>-ci.<run-number>.<run-attempt>` is immutable and traceable to
  a CI run.
- `<chart-version>-snapshot` is mutable and always identifies the latest main
  build.

Consumers can depend on the chart through:

```yaml
repository: oci://ghcr.io/dmartinol/charts
```

The GHCR package is private. Consumers must authenticate with a token that has
`read:packages` access to the package.

See `docs/architecture.md`, `docs/workflow-loop.md`, and
`docs/open-questions.md` for the service boundaries and unresolved upstream
contracts.
