# LCORE Library Chart

`lcore` supplies the LCORE sidecar templates used by the Documentation Agent
chart. It is a library chart and is not intended to be installed by itself.

LCORE does not expose separate model settings. It reuses the deployment-owned
`agent.llm.baseUrl` and `agent.llm.model` values, and reads the same
`AGENT_LLM_API_KEY` secret key as the Documentation Agent container.

## Red Hat Documentation MCP

LCORE requires exactly one administrator-configured MCP server. To use the
Red Hat Documentation MCP, set `lcore.mcpServers` to its name and URL:

```yaml
lcore:
  mcpServers:
    - name: docs-mcp
      url: https://docs-mcp.api.redhat.com/mcp
```

The chart automatically renders LCORE's
`authorization_headers.Authorization: oauth` setting. At request time, the
Documentation Agent supplies the task-bound
`Authorization: Bearer <caller-token>` value through `MCP-HEADERS`. Do not
configure a static credential for the MCP server.

For staging, use:

```yaml
lcore:
  mcpServers:
    - name: docs-mcp
      url: https://docs-mcp.stage.api.redhat.com/mcp
```

When the parent Documentation Agent chart enables OAuth delegation, set
`agent.mcpServerName` to the same value as `lcore.mcpServers[0].name`
(`docs-mcp` in the examples above). The agent uses that name to forward the
caller's task-bound token to the configured MCP server through LCORE.

Do not add additional MCP servers, source selectors, or caller-selectable
retrieval providers. The chart intentionally rejects every configuration with
more than one MCP server.
