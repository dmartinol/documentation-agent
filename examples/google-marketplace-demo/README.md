# Google Marketplace demo UI

This is an isolated, local-only example for exercising a simulated Google
Marketplace order and Dynamic Client Registration (DCR) flow before calling a
remote A2A Documentation Agent. It does not call Google, use production
credentials, import Google-specific code, or modify the Documentation Agent
runtime.

## Run

Start the demo:

```sh
uv run python examples/google-marketplace-demo/app.py
```

Open <http://127.0.0.1:8000>. The server binds only to `127.0.0.1`.

By default, the demo expects an A2A agent base URL at
`http://127.0.0.1:8081` and sends requests to its `/a2a` endpoint. It uses the
local mock DCR endpoint at `/dcr`, so no real Google or OAuth credentials are
required. The default agent is convenient for running the runtime locally; use
any remote A2A agent by overriding the URL as described below.

The setup and cleanup flow is:

1. Fetch `/.well-known/agent.json`.
2. Create a simulated Marketplace order. This step calls the demo's local
   `/api/order` endpoint and does not contact the agent or Google.
3. Register an OAuth client through DCR. The UI shows its `client_id` and masks
   the `client_secret`, which stays in memory for token exchange.
4. In GMA mode, log in with Red Hat SSO, copy the authorization `code`, and
   exchange it for an access token through the local server.
5. Send a documentation question from the A2A workspace. This submits a
   non-blocking A2A `message/send` request and polls `tasks/get` until the task
   reaches a terminal state.
6. Cancel the simulated order and clear the order and OAuth credentials.

The larger A2A workspace contains sample queries, an in-memory transcript, and
the A2A composer. Each send starts an independent task. Submitting and polling
are separate short HTTP requests, so an ingress or route idle timeout does not
cover the agent's reasoning window. The transcript remains until the page is
reloaded, including after cleanup.

On wide screens, drag the separators to resize either sidebar or use its arrow
button to collapse it. Sample queries start expanded and can be collapsed.

The run inspector has three dedicated tabs:

- `Workflow` shows task basics and the structured `documentation_agent`
  workflow metadata when the agent returns it.
- `Evidence` shows only the structured references from that workflow metadata;
  answer text is never treated as a citation contract.
- `Raw` shows the latest A2A response and a collapsible discovered Agent Card.

The A2A workspace shows `Idle`, `Running…`, `Completed`, `Input required`, or
`Failed` while each request is executed. Sample-query buttons only prefill the
composer; sending always requires the A2A submit action.

Outside GMA mode, the bearer-token field is intended for an access token you
already have.

## Point at a remote agent

Environment variables take precedence over `config.json`:

```sh
GOOGLE_MARKETPLACE_AGENT_URL=https://agent.example \
GOOGLE_MARKETPLACE_A2A_ENDPOINT=/a2a \
uv run python examples/google-marketplace-demo/app.py
```

`GOOGLE_MARKETPLACE_AGENT_URL` is the agent base URL; the demo fetches
`<base>/.well-known/agent.json` and sends A2A requests to
`<base><GOOGLE_MARKETPLACE_A2A_ENDPOINT>`. Override the port with
`GOOGLE_MARKETPLACE_DEMO_PORT`.

To use a local file instead, copy `config.example.json` to `config.json`, edit
it, and restart the demo. `config.json` is ignored by Git.

For local convenience, the ignored `config.json` may also contain
`gma_org_id`, `gma_client_id`, and `gma_client_secret`. Environment variables
still take precedence. Never put real credentials in `config.example.json` or
commit `config.json`.

## Mock and remote DCR

The default `GOOGLE_MARKETPLACE_DCR_PROVIDER=mock` and
`GOOGLE_MARKETPLACE_DCR_URL=/dcr` enable the local mock. It returns generated
credentials without contacting an external service.

## Red Hat SSO GMA mode

The remote mode used by the Google Lightspeed demo is the Red Hat SSO GMA
tenant API, not RFC 7591 DCR. Set the provider and its server-side
administrative credentials:

```sh
GOOGLE_MARKETPLACE_AGENT_URL=https://agent.example \
GOOGLE_MARKETPLACE_DCR_PROVIDER=gma \
GOOGLE_MARKETPLACE_GMA_API_URL=<gma-tenant-api-url> \
GOOGLE_MARKETPLACE_GMA_ORG_ID=<gma-org-id> \
GOOGLE_MARKETPLACE_GMA_CLIENT_ID=<gma-client-id> \
GOOGLE_MARKETPLACE_GMA_CLIENT_SECRET=<gma-client-secret> \
uv run python examples/google-marketplace-demo/app.py
```

GMA mode defaults to the staging endpoints used by the Google Lightspeed demo:

- tenant API:
  `https://sso.stage.redhat.com/auth/realms/redhat-external/apis/beta/acs/v1`
- authorization endpoint:
  `https://sso.stage.redhat.com/auth/realms/redhat-external/protocol/openid-connect/auth`
- token endpoint:
  `https://sso.stage.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token`

Configure the GMA tenant API with `GOOGLE_MARKETPLACE_GMA_API_URL` or the
ignored config file's `gma_api_url`. The generic `GOOGLE_MARKETPLACE_DCR_URL`
and `dcr_handler_url` remain supported as a legacy override when no
provider-specific URL is set. Configure authorization and token endpoints with
`GOOGLE_MARKETPLACE_GMA_AUTHORIZATION_URL` and
`GOOGLE_MARKETPLACE_GMA_TOKEN_URL` when needed. The demo obtains a
client-credentials token with scope `api.iam.clients.gma`, then posts:

```json
{
  "name": "<client-name-prefix><12-character-demo-suffix>",
  "orgId": "<configured-gma-org-id>",
  "redirectUris": ["https://vertexaisearch.cloud.google.com/oauth-redirect"]
}
```

The GMA response fields `clientId` and `secret` are normalized in the UI to
`client_id` and `client_secret`. Override the redirect URI or client-name
prefix with `GOOGLE_MARKETPLACE_REDIRECT_URI` and
`GOOGLE_MARKETPLACE_CLIENT_NAME_PREFIX`. The GMA organization ID and credentials
can come from the environment or the Git-ignored local config file; the UI shows
the active DCR provider, endpoint, and whether these GMA settings are configured,
but never displays their values.

The demo uses a compact generated suffix for the GMA tenant name and rejects
names longer than 50 characters before contacting the provider. If a custom
prefix triggers that check, shorten `GOOGLE_MARKETPLACE_CLIENT_NAME_PREFIX` or
`client_name_prefix`.

If an absolute `GOOGLE_MARKETPLACE_DCR_URL` ends in
`/apis/beta/acs/v1`, the demo auto-selects GMA mode. A non-GMA absolute URL
defaults to RFC DCR for compatibility with other handlers; set
`GOOGLE_MARKETPLACE_DCR_PROVIDER` explicitly when you want no inference.

## Get an access token

After GMA registration, the UI shows a Red Hat SSO authorization URL with the
registered `client_id`, `response_type=code`, and the configured scopes. The
default scope is `api.graphql`, matching the Documentation Agent's advertised
OAuth security requirement; override it with
`GOOGLE_MARKETPLACE_AUTHORIZATION_SCOPE` or `config.json`.

The SSO redirect page may show an OAuth exchange error. Copy the entire final
browser URL and paste it into the UI; the UI extracts the `code` query parameter
for you. The local Python server exchanges the code at the configured token
endpoint, avoiding the CORS workaround used by the historical static Lightspeed
demo. The exchanged access token is held in browser memory and inserted into the
A2A request; no token or authorization code is written to disk or logged.

## Check and remove demo clients

Use `scripts/check_clients.sh` to list clients whose SSO display name starts
with `client_name_prefix` from `examples/google-marketplace-demo/config.json`
(it falls back to `config.example.json` if the local file is absent):

```sh
./scripts/check_clients.sh .env.stage
```

The script reads `gma_client_id`, `gma_client_secret`, `gma_token_url`,
`gma_api_url`, `gma_org_id`, and `client_name_prefix` from the demo config. An
optional env file may override the GMA API URL, token URL, and organization ID;
OAuth credentials always come from the config file. It requests a
client-credentials token with scope `api.iam.clients.gma` and lists only clients
whose name starts with the configured prefix. The script prompts for client
numbers to delete; press Enter or `q` to leave them untouched. Deletion requires
typing `DELETE`; credentials and access tokens are not printed.

If the remote agent returns HTTP 503 during the A2A step while Red Hat SSO
introspection returns HTTP 401, the dynamically issued caller token is not the
failure point. The agent's introspection client (`A2A_AUTH_CLIENT_ID` and
`A2A_AUTH_CLIENT_SECRET`) is being rejected by SSO and must be corrected in the
agent deployment.

## Persistence and cleanup

- The browser uses ordinary JavaScript memory only; there are no cookies,
  `localStorage`, `sessionStorage`, or files.
- The local server keeps only the active simulated order in process memory.
- Mock or remote DCR credentials stay in JavaScript memory; the client secret
  is masked as `****` in the UI and is not written to disk or logged.
- Authorization codes, access tokens, and bearer tokens are held in memory and
  sent through the local proxy only. They are not persisted or logged.
- Cleanup cancels the order and clears the order, registered-client details,
  authorization code, and bearer token. The in-memory transcript remains until
  the page is reloaded.
- In GMA mode, cleanup deletes the registered client through
  `DELETE <gma-tenant-api>/<client_id>` before clearing order and client state.
  A `204` response means the client was deleted; `404` is treated as already
  deleted.
- The local mock has no remote client, so cleanup is simulated there. RFC-only
  mode also does not delete a client because RFC 7591 registration does not
  define a standard deletion endpoint.

## Tests

Run the focused example tests with:

```sh
uv run pytest examples/google-marketplace-demo
```
