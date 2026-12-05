{{- define "lcore.configMapName" -}}
{{- printf "%s-lcore" .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "lcore.configMap" -}}
{{- include "lcore.validate" . -}}
{{- $server := index .Values.lcore.mcpServers 0 -}}
apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ include "lcore.configMapName" . }}
  labels:
    app.kubernetes.io/name: lcore
    app.kubernetes.io/instance: {{ .Release.Name }}
    app.kubernetes.io/managed-by: {{ .Release.Service }}
    app.kubernetes.io/component: retrieval-sidecar
data:
  lightspeed-stack.yaml: |
    name: Lightspeed Core Service
    service:
      host: 0.0.0.0
      port: {{ .Values.lcore.port }}
      base_url: {{ printf "http://127.0.0.1:%v" .Values.lcore.port | quote }}
      auth_enabled: false
      workers: 1
      color_log: true
      access_log: true
    ogx:
      use_as_library_client: true
      config:
        baseline: byo-llm
    user_data_collection:
      feedback_enabled: false
      feedback_storage: /tmp/data/feedback
      transcripts_enabled: false
      transcripts_storage: /tmp/data/transcripts
    conversation_cache:
      type: sqlite
      sqlite:
        db_path: /tmp/data/conversation-cache.db
    authentication:
      module: noop
    inference:
      default_provider: openai
      default_model: {{ .Values.lcore.inference.defaultModel | quote }}
      max_infer_iters: {{ .Values.lcore.inference.maxInferIterations }}
      max_tool_calls: {{ .Values.lcore.inference.maxToolCalls }}
      providers:
        - type: openai
          id: openai
          config:
            api_key: ${env.LCORE_MODEL_API_KEY}
            base_url: ${env.LCORE_MODEL_BASE_URL}
          api_key_env: LCORE_MODEL_API_KEY
          extra:
            base_url: ${env.LCORE_MODEL_BASE_URL}
          allowed_models:
            - {{ .Values.lcore.inference.defaultModel | quote }}
    mcp_servers:
      - name: {{ $server.name | quote }}
        url: {{ $server.url | quote }}
        authorization_headers:
          Authorization: oauth
    customization:
      agent_card_config:
        name: Documentation Retrieval
        description: Retrieves documentation through one configured MCP server.
        provider:
          organization: Documentation Agent deployment
{{- end -}}
