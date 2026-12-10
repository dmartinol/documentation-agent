# Workflow Loop

1. The A2A executor extracts the user question and clarification state.
2. In OAuth mode, the middleware introspects the bearer token before the model
   runs. The executor then binds that token to the current task ID.
3. The pydantic-ai typed loop receives the composed skill instructions and may
   return one clarification request.
4. The only retrieval tool is `search_documentation`. It passes the query and
   task ID to the LCORE A2A client.
5. LCORE receives the query, plus `MCP-HEADERS` naming the one configured MCP
   server when OAuth delegation is active. It returns answer text and any
   structured evidence envelope.
6. The model may request one follow-up search. Code enforces the maximum of
   two searches.
7. The final model decision is a `DocumentationAnswer` with prose and gaps.
   Code, not the model, renders Sources and limitations.
8. The executor resets the task-token context and returns the A2A artifact.

## Failure categories

Model unavailability, model timeout, malformed model output, and exhausted
model limits fail the task. LCORE card, protocol, transport, response, and
authorization failures are normalized into stable categories. LCORE
`auth-required` tasks become `auth_error`; LCORE `failed` and `rejected` tasks
remain `task_not_completed` unless a more specific protocol error is present.
There is no deterministic answer fallback.
