# Documentation Agent Chart

This chart deploys the Documentation Agent and its LCORE retrieval sidecar in
one pod. Only the Documentation Agent is exposed through a Service and optional
Ingress.

## Install

Create the required Secret before installing the chart. The Secret must exist
in the release namespace and must not be committed to Git.

For OAuth deployments, create all five keys:

```sh
kubectl create namespace documentation-agent
kubectl -n documentation-agent create secret generic documentation-agent-secrets \
  --from-literal=AGENT_LLM_API_KEY=replace-with-agent-model-key \
  --from-literal=A2A_AUTH_CLIENT_ID=replace-with-introspection-client-id \
  --from-literal=A2A_AUTH_CLIENT_SECRET=replace-with-introspection-client-secret \
  --from-literal=LCORE_MODEL_API_KEY=replace-with-lcore-model-key \
  --from-literal=LCORE_MODEL_BASE_URL=replace-with-lcore-model-base-url
```

`A2A_AUTH_CLIENT_ID` and `A2A_AUTH_CLIENT_SECRET` identify the agent's
confidential OAuth introspection client. The agent uses them as HTTP Basic
credentials when calling `agent.oauth.introspectionUrl`; they are not caller
credentials and are not clients created through DCR.

For development with `agent.authMode=none`, the OAuth client keys are not
referenced by the deployment. The agent-model and LCORE-model keys remain
required:

```sh
kubectl create namespace documentation-agent
kubectl -n documentation-agent create secret generic documentation-agent-secrets \
  --from-literal=AGENT_LLM_API_KEY=replace-with-agent-model-key \
  --from-literal=LCORE_MODEL_API_KEY=replace-with-lcore-model-key \
  --from-literal=LCORE_MODEL_BASE_URL=replace-with-lcore-model-base-url
```

Install the chart:

```sh
helm upgrade --install documentation-agent \
  oci://ghcr.io/dmartinol/charts/documentation-agent \
  --version 0.1.0-snapshot \
  --namespace documentation-agent \
  --values values-staging.yaml.example
```

The examples in this directory are starting points. Replace their hosts,
OAuth settings, model endpoints, and MCP server configuration before use.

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
- `LCORE_MODEL_API_KEY`
- `LCORE_MODEL_BASE_URL`

`values-secret.yaml.example` selects an existing Secret name; it does not
create the Secret and must not contain credential values.
