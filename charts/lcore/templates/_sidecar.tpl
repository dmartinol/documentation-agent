{{- define "lcore.sidecar" -}}
{{- include "lcore.validate" . -}}
name: lcore
image: {{ printf "%s:%s" .Values.lcore.image.repository .Values.lcore.image.tag }}
imagePullPolicy: {{ .Values.lcore.image.pullPolicy }}
command:
  - /bin/sh
  - -c
  - mkdir -p /tmp/data && exec /app-root/entrypoint.sh
ports:
  - name: lcore-http
    containerPort: {{ .Values.lcore.port }}
    protocol: TCP
env:
  - name: HOME
    value: /tmp
  - name: OTEL_SDK_DISABLED
    value: "true"
  - name: LCORE_MODEL_API_KEY
    valueFrom:
      secretKeyRef:
        name: {{ .Values.secrets.existingSecret }}
        key: {{ .Values.secrets.keys.lcoreModelApiKey }}
  - name: LCORE_MODEL_BASE_URL
    valueFrom:
      secretKeyRef:
        name: {{ .Values.secrets.existingSecret }}
        key: {{ .Values.secrets.keys.lcoreModelBaseUrl }}
readinessProbe:
  tcpSocket:
    port: lcore-http
  initialDelaySeconds: {{ .Values.lcore.probes.readiness.initialDelaySeconds }}
  periodSeconds: {{ .Values.lcore.probes.readiness.periodSeconds }}
  failureThreshold: {{ .Values.lcore.probes.readiness.failureThreshold }}
livenessProbe:
  tcpSocket:
    port: lcore-http
  initialDelaySeconds: {{ .Values.lcore.probes.liveness.initialDelaySeconds }}
  periodSeconds: {{ .Values.lcore.probes.liveness.periodSeconds }}
  failureThreshold: {{ .Values.lcore.probes.liveness.failureThreshold }}
resources:
  {{- toYaml .Values.lcore.resources | nindent 2 }}
securityContext:
  allowPrivilegeEscalation: false
  capabilities:
    drop:
      - ALL
  runAsNonRoot: true
  seccompProfile:
    type: RuntimeDefault
volumeMounts:
  - name: lcore-config
    mountPath: /app-root/lightspeed-stack.yaml
    subPath: lightspeed-stack.yaml
    readOnly: true
  - name: lcore-data
    mountPath: /tmp/data
  - name: lcore-generated
    mountPath: /app-root/.generated
{{- end -}}
