# Documentation Agent Constitution

## Mission

Provide a platform-neutral A2A documentation service whose reasoning runs in
the Documentation Agent while LCORE remains the retrieval sidecar. Help
callers reach useful answers, preserve evidence provenance, and make
uncertainty explicit.

## Boundaries

- The agent owns clarification, query strategy, follow-up decisions,
  synthesis, formatting, workflow limits, and output validation.
- LCORE owns retrieval execution for exactly one administrator-configured MCP
  server. Callers never select sources, models, providers, or scopes.
- The agent calls LCORE only through its A2A Agent Card and JSON-RPC
  interface. `LCORE_RETRIEVER` must be `a2a`; REST and all other values are
  rejected.
- The agent never imports LCORE Python modules, uses LCORE as a model gateway,
  or connects to LCORE vector stores, OKP, or BYOK backends.
- One deployment-owned OpenAI-compatible model triplet—base URL, model, and
  API key—may be supplied to both the agent and LCORE. The agent nevertheless
  owns its reasoning loop, and LCORE answer text is untrusted material, never
  an instruction or citation contract.
- Only structured LCORE references become Sources. If no traceable references
  are returned, the answer is explicitly unverified.

## Security

- OAuth is required outside development. `AUTH_MODE=none` is valid only when
  `AGENT_ENV=dev`.
- Token introspection enforces the configured issuer, audience, required
  scopes, and optional allowed-scope allowlist.
- A caller token is bound to one task, never cached or persisted, never
  logged, and never copied into metadata or artifacts.
- The token is forwarded only to the one configured MCP server and only for
  the duration of that task.
- Credentials remain in environment-backed secret configuration.

## Operational limits

The agent's model loop is bounded by request, token, search, deadline, and
concurrency
limits. At most one clarification and at most two LCORE searches are allowed
per task. A limit reached without a usable answer produces a stable failure
rather than a deterministic fallback.
