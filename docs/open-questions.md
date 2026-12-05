# Open Questions

- LCORE's A2A response evidence envelope is still an upstream contract under
  development. The agent accepts multiple documented reference shapes, but
  answer text without structured references is always rendered as unverified.
- Confirm whether failed A2A tasks may be retried with the same task ID or
  require a new task.
- Confirm the deployment's OAuth audience policy. The agent is generic, but a
  deployment may choose an agent-specific audience rather than reusing the
  downstream MCP audience.
- Confirm whether dynamically registered OAuth clients require a
  deployment-specific DCR extension URI. The Agent Card extension is optional
  and carries no provider-specific default.
