# Documentation Agent Chart

This chart deploys the Documentation Agent and its LCORE retrieval sidecar in
one pod. Only the Documentation Agent is exposed through a Service and optional
Ingress.

## Install

When using this chart directly from a repository checkout, materialize the
local LCORE dependency before linting, templating, packaging, or installing:

```sh
helm dependency update --skip-refresh charts/documentation-agent
```

Helm writes the generated dependency archive under `charts/`; that archive is
not committed to Git.

Create the required Secret before installing the chart. The Secret must exist
in the release namespace and must not be committed to Git.

For OAuth deployments, create all three keys:

```sh
kubectl create namespace documentation-agent
kubectl -n documentation-agent create secret generic documentation-agent-secrets \
  --from-literal=AGENT_LLM_API_KEY=replace-with-agent-model-key \
  --from-literal=A2A_AUTH_CLIENT_ID=replace-with-introspection-client-id \
  --from-literal=A2A_AUTH_CLIENT_SECRET=replace-with-introspection-client-secret
```

`A2A_AUTH_CLIENT_ID` and `A2A_AUTH_CLIENT_SECRET` identify the agent's
confidential OAuth introspection client. The agent uses them as HTTP Basic
credentials when calling `agent.oauth.introspectionUrl`; they are not caller
credentials and are not clients created through DCR.

For development with `agent.authMode=none`, the OAuth client keys are not
referenced by the deployment. The shared model key remains required:

```sh
kubectl create namespace documentation-agent
kubectl -n documentation-agent create secret generic documentation-agent-secrets \
  --from-literal=AGENT_LLM_API_KEY=replace-with-agent-model-key
```

Install the chart:

```sh
helm upgrade --install documentation-agent \
  oci://ghcr.io/dmartinol/charts/documentation-agent \
  --version 0.1.0-snapshot \
  --namespace documentation-agent \
  --values values-staging.yaml.example
```

The `AGENT_LLM_API_KEY` Secret key is passed only to the Documentation Agent
and LCORE containers. Set the non-secret parts of the same model triplet with:

```yaml
agent:
  llm:
    baseUrl: https://model.example.invalid/v1
    model: replace-with-model
```

The examples in this directory are starting points. Replace their hosts,
OAuth settings, model values, and MCP server configuration before use.

From a repository checkout, build and push the agent image before setting
`agent.image.repository` and `agent.image.tag` to a registry-reachable
reference. The convenience deployment script reads these values from the
optional `AGENT_IMAGE_REPOSITORY` and `AGENT_IMAGE_TAG` environment variables.
It also accepts `LCORE_IMAGE_REPOSITORY` and `LCORE_IMAGE_TAG` to override the
LCORE sidecar image; by default it uses the LCORE chart values
`quay.io/lightspeed-core/lightspeed-stack:latest`.

The chart automatically renders LCORE's delegated
`authorization_headers.Authorization: oauth` setting. At request time, the
Documentation Agent supplies the task-bound `Authorization: Bearer
<caller-token>` value through `MCP-HEADERS`; no static MCP credential is
configured.

## Secret selection

By default, the deployment reads the Secret named by
`secrets.existingSecret`:

```yaml
secrets:
  existingSecret: documentation-agent-secrets
```

To use an externally managed Secret, change `secrets.existingSecret` to its
name. The Secret keys can also be remapped through `secrets.keys`, but the
default keys are:

- `AGENT_LLM_API_KEY`
- `A2A_AUTH_CLIENT_ID`
- `A2A_AUTH_CLIENT_SECRET`

`values-secret.yaml.example` selects an existing Secret name; it does not
create the Secret and must not contain credential values.
