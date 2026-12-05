{{- define "lcore.validate" -}}
{{- if not .Values.lcore.mcpServers -}}
{{- fail "lcore.mcpServers must contain exactly one MCP server" -}}
{{- end -}}
{{- if ne (len .Values.lcore.mcpServers) 1 -}}
{{- fail (printf "lcore.mcpServers must contain exactly one MCP server, got %d" (len .Values.lcore.mcpServers)) -}}
{{- end -}}
{{- $server := index .Values.lcore.mcpServers 0 -}}
{{- if not $server.name -}}
{{- fail "lcore.mcpServers[0].name is required" -}}
{{- end -}}
{{- if not $server.url -}}
{{- fail "lcore.mcpServers[0].url is required" -}}
{{- end -}}
{{- end -}}
