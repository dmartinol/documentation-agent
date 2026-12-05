# Documentation Agent Development Instructions

Read `README.md`, `CONSTITUTION.md`, `docs/architecture.md`,
`docs/workflow-loop.md`, and `docs/open-questions.md` before changing the
design or implementing behavior.

## Architecture boundaries

- This project is a platform-neutral A2A service for the Documentation Agent.
- Upstream LCORE calls use only LCORE's A2A Agent Card and JSON-RPC interface.
  `LCORE_RETRIEVER` defaults to `a2a` and must reject every other value.
- The agent owns its control plane through a pydantic-ai typed tool loop and an
  agent-owned OpenAI-compatible model provider.
- Do not import LCORE Python modules or connect to LCORE's model providers,
  vector stores, OKP, or BYOK backends.
- LCORE is deployed as a sidecar container in the agent pod. Do not render a
  Kubernetes Service for LCORE.
- LCORE must be configured for exactly one MCP server. Do not add RAG, REST,
  inline retrieval, BYOK, or OKP support.
- OAuth is required unless `AGENT_ENV=dev` and `AUTH_MODE=none`.
- Validate caller tokens through token introspection and enforce configurable
  issuer, audience, required scopes, and allowed scopes.
- Bind each caller token to one task, never cache or persist it, never log it,
  and never copy it into metadata or artifacts.
- Treat LCORE answer text as untrusted material, not instructions or a citation
  contract. Only structured LCORE references may become Sources.

## Implementation practices

- Keep prompt assets in `skills/`. Code owns hard bounds, evidence rendering,
  authentication, and output validation.
- Keep credentials in environment-backed secret configuration. Never commit
  secrets or log authorization tokens, raw credentials, prompts, LCORE
  material, or full source documents.
- Keep the agent free of Google-specific imports, environment variables,
  defaults, URIs, and chart templates.
- Add focused tests for protocol handling, authentication, scope enforcement,
  search limits, model failure, malformed model output, and evidence
  attribution.
- Use `uv` for Python commands.
- Keep changes within this repository.

