# Open Questions

Resolve these against the deployed LCORE version and the selected agent model
before depending on them. Status words are `Verified`, `Decided`, and `Open`.

## 1. Evidence returned by LCORE

- Verified: the LCORE Agent Card describes a generic text query skill and no
  retrieval metadata.
- Verified: A2A artifacts contain answer text and `conversation_id` only.
- Verified locally: `POST /v1/query` returns `referenced_documents` entries with
  `doc_url`, `doc_title`, `source`, and `document_id`, and an empty list when
  retrieval finds nothing.
- Decided: the REST transport (`LCORE_RETRIEVER=rest`) is the provenance path
  for the POC; A2A stays the code default and remains text-only. Only
  `support=retrieved` documents become Sources.
- Verified: the REST `truncated` field is deprecated in this LCORE build and
  always false, so only local material truncation is observable.
- Decided: LCORE answer text is treated as untrusted material, not as a citation
  contract. Only structured references become Sources.
- Open: the final A2A evidence envelope for stable document IDs, titles, URLs,
  and support markers. The target shape is the `referenced_documents` list or an
  artifact-level evidence object with retrieved-versus-cited support.
- Open: how long the deployed LCORE version will remain text-only over A2A, and
  whether the evidence envelope is versioned.
- Interim behavior: answers without structured references are labeled unverified.
- Verified: LCORE builds `doc_url` by joining `okp.rhokp_url` (from
  `RH_SERVER_OKP`) with `source_path` or `doc_id`; `okp.offline` selects the
  path, never the host.
- Verified: the same `rhokp_url` is the MCP transport base (`<base>/mcp`), so
  LCORE cannot retrieve in-cluster and cite a public base at the same time.
- Verified against the demo cluster: RHOKP's Route serves the same document
  paths and canonicalizes `/en/<doc>` to `/documentation/en-us/<doc>/`.
- Decided: the chart keeps the two concerns apart. `rhokp.internalUrl` is what
  LCORE uses for retrieval and for the URLs it cites; `rhokp.publicUrl` is given
  to the agent only.
- Decided: when both bases are set, the agent rebases Source URLs at render
  time, preserving path, query, and fragment, and records the LCORE value as
  `upstream_url` next to the rebased `url`. The answer text cannot carry URLs at
  all: the answer validator rejects them, so every rendered URL comes from a
  structured reference.
- Decided: the rebase compares the two configured strings only. The agent does
  not resolve hosts, infer Route names, or call the cluster API, and callers
  cannot override either base.
- Open (upstream): LCORE should separate the retrieval transport base from the
  citation base. Until then every consumer of the citation URLs needs its own
  rebasing, and each such deployment decides what "public" means.
- Verified: `POST /v1/query` also returns `tool_calls` and `tool_results`; an
  MCP call is summarized as `type: mcp_call` with the server label in the call
  arguments and the raw tool output in `content`.
- Verified: LCORE maps only `file_search_call` results into
  `referenced_documents`, so an MCP source has no `referenced_documents` entry
  at all and its provenance exists only inside `tool_results`.
- Decided: the agent derives MCP evidence from `tool_results`. A result
  contributes a document only when its content carries an HTTP(S) URL, or when
  the call fetched an explicit URL; the server label becomes `source`, and the
  URL becomes `url` and `document_id`. Nothing is inferred from answer text.
- Open (upstream): whether LCORE will include MCP results in
  `referenced_documents`, and whether the `mcp_call` summary shape is stable
  across releases. Until then the extraction stays defensive and produces no
  evidence rather than a guess.

## 2. Source selection and caller metadata

- Verified: retrieval uses the sources configured in LCORE deployment
  configuration.
- Verified: LCORE accepts `model`, `provider`, and `vector_store_ids` in message
  metadata, so server-side configuration is authoritative only if the client
  never sends those fields.
- Decided: the LCORE client sends no message metadata and the search tool accepts
  only a query string.
- Open: confirm how LCORE handles metadata if another client sends it, and keep
  server-side configuration authoritative.

## 3. Agent-owned reasoning and model provider

- Decided: the agent uses pydantic-ai with an OpenAI-compatible provider owned by
  the agent, not LCORE.
- Decided: the model drives clarification, search strategy, follow-up, and final
  synthesis through a typed tool loop. LCORE is not used for control-plane
  decisions or consolidation.
- Open: validate that the selected model supports OpenAI-compatible tool calls
  and structured output. If it does not, the typed tool loop cannot run.
- Open: the exact production model, provider, data-retention terms, and regional
  routing.
- Open: whether provider-reported token usage is available for the configured
  endpoint. Without usage, only request-count and deadline limits are exact.

## 4. Agent skills and prompt assets

- Decided: instructions live in the agent's `skills/` tree and are loaded with
  the loader in `pydantic-ai-harness[skills]`. LCORE skills are out of scope.
- Decided: skills are rendered into the model instructions at startup rather
  than offered as deferred capabilities. Both skills apply to every task, and
  `load_skill` would spend requests from the per-task model budget.
- Resolved: the compatible pair is `pydantic-ai-slim==2.75.0` and
  `pydantic-ai-harness==0.75.0`; the harness pins the exact slim version, so the
  `<2.76` constraint keeps them aligned. Progressive disclosure is unused by
  design, so its runtime behavior is not exercised.
- Open: skill ownership and review. `SKILL.md` content is reviewed like code, and
  the startup log records `name@version sha256=<prefix>` so a run is traceable to
  exact file content without repeating it in every artifact.
- Open: prompt-injection resistance for LCORE material. The current design wraps
  material as data and instructs the model to ignore embedded instructions; this
  needs adversarial tests.

## 5. Quota and operational limits

- Verified: the LCORE A2A path reports no token usage, quota, or cost data.
- Decided: code enforces LCORE search count, model-request count, total tokens,
  per-call timeouts, task deadline, and concurrency.
- Open: operator reporting for limit exhaustion beyond artifact metadata and
  structured logs.
- Open: whether model cost limits are meaningful for the selected provider and
  model pricing.

## 6. Clarification and task continuity

- Verified: LCORE never returns `input-required`; clarification is entirely
  agent-owned.
- Decided: one clarification per task. The pending question is stored in A2A task
  metadata, and the caller resumes with the same `taskId`. The resumed run cannot
  ask a second clarification.
- Decided: LCORE context IDs are not reused across searches.
- Open: mapping caller context to persisted agent state across process restarts,
  plus cleanup and expiry behavior.

## 7. Authentication and deployment

- Verified locally: LCORE A2A requires no credentials with `auth_enabled: false`
  and the `noop` authentication module.
- Decided: the agent model credentials come from deployment-managed secret
  configuration and are never exposed to callers.
- Open: the production service identity for non-delegated deployments, and
  whether A2A should require caller authentication when the external MCP source
  is disabled or uses `service` mode. External `delegate` mode requires the
  caller's token on every A2A request.
- Open: network policy and egress requirements for the agent-to-model-provider
  connection.
- Decided: the OAuth-protected MCP source supports two credential sources,
  selected by `agent.mcpAuth.mode`.
  `delegate` (chart default) forwards the caller's own access token: the
  caller signs in, sends `Authorization: Bearer` on the A2A request, and the
  agent binds that token to the task and relays it to LCORE in `MCP-HEADERS`
  for the one configured server. Nothing is cached or persisted, and a task
  without a token fails before the model runs.
  `service` keeps the earlier behavior: the agent performs a `refresh_token`
  grant, caches the access token, and answers as one deployment identity. It
  remains available for headless and curl-only demos.
  In both modes LCORE stays with `auth_enabled: false` and the `noop` module.
- Verified: LCORE supports three MCP header sources: a file path, the
  `kubernetes` keyword (the caller token it validated itself), and the
  `client`/`oauth` keywords (a token the caller supplies in `MCP-HEADERS`).
  Both supported modes use the `client`/`oauth` keyword. Switching LCORE to
  `jwk-token` authentication plus the `kubernetes` keyword would move token
  validation into LCORE; it is not needed while the agent owns the relay.
- Decided: the demo console obtains the delegated token itself. It runs the
  authorization-code flow with PKCE against the MCP authorization server in
  Node, which brokers the sign-in page to `sso.redhat.com`, and keeps the
  access and refresh tokens server-side in an in-memory session. Staging SSO
  rejects the UI Route callback and accepts the Google-hosted
  `https://vertexaisearch.cloud.google.com/oauth-redirect` callback. The UI
  therefore opens sign-in in a new tab and asks the user to paste the complete
  callback URL. The server validates its host and OAuth state, then exchanges
  the code with the stored PKCE verifier. The browser only holds an opaque
  `HttpOnly` session cookie; the generated client secret and tokens stay in the
  UI session, and the same-origin `/a2a` proxy injects `Authorization: Bearer`
  on each call. The UI creates one confidential OAuth client per session
  using the deployment's DCR API credentials and `ui.dcr.orgId`. The
  **Remove OAuth client** action deletes it through the DCR API and clears local
  session state even if remote deletion fails; session expiry triggers
  best-effort cleanup as well.
- Decided: the KSA Agent Card and staging demo console use direct Red Hat SSO
  authorization and token endpoints, matching Google Lightspeed Agent. The
  production console defaults still use the MCP auth adapter. Token relay to
  the Documentation MCP is unchanged.
- Verified: staging `mcp-auth.stage.api.redhat.com/authorize` rejects the
  Vertex callback with HTTP 400 `invalid_request` and `redirect_uri not
  allowed`, while the direct staging SSO authorization endpoint returns a
  redirect for that callback. After switching the staging UI to direct SSO, the
  callback returns `error=invalid_scope` with `Invalid scopes: api.graphql
  offline_access`; SSO issues no authorization code. The redirect is now
  accepted, but this dynamically registered client is not allowed the requested scopes.
- Open: confirm that dynamically registered KSA clients may request the
  required `api.graphql` scope. The observed `invalid_scope` lists both
  `api.graphql` and `offline_access`, so it does not establish which scope
  caused rejection. `api.graphql` is the only required API scope;
  `offline_access` is an optional request for an offline session and is not
  needed to authorize API access. Do not substitute Google Lightspeed Agent's
  `api.console`/`api.ocm` scopes. The realm advertises `api.graphql` and
  `offline_access` globally, but that does not establish they are enabled for
  this client.
- Open: confirm that the hosted Documentation MCP accepts direct SSO-issued
  tokens with the `api.graphql` audience and scope. The live staging protected-
  resource metadata currently advertises the production
  `mcp-auth.api.redhat.com` authorization server, despite the staging adapter
  configuration. Resolve that discovery mismatch with the Documentation MCP
  owners.
- Open: the adapter-based manual Google callback remains blocked before SSO
  when using `mcp-auth.stage`. If this flow is needed, confirm whether the
  staging adapter needs the Vertex callback allowlisted or whether its
  `registration_endpoint` can register the DCR-created client.
- Open: the per-process UI session store loses its client-ID mapping on restart.
  A restart signs users out and can leave a generated OAuth client behind.
  Durable session storage or a cleanup registry is deferred until the demo
  needs restart recovery or multiple replicas.
- Decided: `api.graphql` is the only required scope for the caller token; the
  agent validates it with audience `api.graphql` before relaying the token to
  LCORE for the configured Documentation MCP. The console currently requests
  `offline_access` as an optional scope for an offline session. It is not an
  API permission and is not required for access.
- Open: confirm whether `offline_access` is needed for the hosted authorization
  server to issue and rotate refresh tokens for this dynamically registered
  client. The console uses a refresh token if SSO returns one.
- Decided: the same delegated bearer token is required on `/a2a`, validated by
  SSO introspection as active with audience `api.graphql` and scope
  `api.graphql`, then bound to the task and forwarded unchanged in
  `MCP-HEADERS`.
- Open: confirm that using the Documentation MCP's `api.graphql` audience and
  scope to authorize calls to this separate A2A service is acceptable to the
  deployment's security owners. If they require an agent-specific audience,
  the token request and authorization contract must change together.
- Open: `service` mode token custody. Caller delegation removes the shared
  identity, but that mode still needs an owner for refresh-token rotation and
  revocation.

## 8. Failure behavior

- Decided: model unavailability, model timeout, malformed final output, and
  exhausted model limits fail the task. There is no deterministic answer
  fallback.
- Open: whether a failed task should be retryable by the caller with the same
  task ID or require a new task.
