{{- define "documentation-agent.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "documentation-agent.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := include "documentation-agent.name" . -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "documentation-agent.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "documentation-agent.labels" -}}
helm.sh/chart: {{ include "documentation-agent.chart" . }}
app.kubernetes.io/name: {{ include "documentation-agent.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/component: agent
{{- end -}}

{{- define "documentation-agent.selectorLabels" -}}
app.kubernetes.io/name: {{ include "documentation-agent.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: agent
{{- end -}}

{{- define "documentation-agent.publicUrl" -}}
{{- .Values.agent.publicUrl | default (printf "http://%s" .Values.ingress.host) | trimSuffix "/" -}}
{{- end -}}

{{- define "documentation-agent.authMode" -}}
{{- if not (has .Values.agent.authMode (list "oauth" "none")) -}}
{{- fail (printf "agent.authMode must be 'oauth' or 'none', got %q" .Values.agent.authMode) -}}
{{- end -}}
{{- if and (eq .Values.agent.authMode "none") (ne .Values.agent.environment "dev") -}}
{{- fail "agent.authMode=none is allowed only when agent.environment=dev" -}}
{{- end -}}
{{- .Values.agent.authMode -}}
{{- end -}}

{{- define "documentation-agent.securityContext" -}}
allowPrivilegeEscalation: false
capabilities:
  drop:
    - ALL
runAsNonRoot: true
seccompProfile:
  type: RuntimeDefault
{{- end -}}
