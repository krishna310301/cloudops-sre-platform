# Optional Grafana Demo

This runbook is for an expanded observability pass after the main AWS demo is already working. Keep it optional so the standard run stays short and cost-controlled.

Do not start this path until:

- Terraform has created the EKS cluster
- Metrics Server is installed
- The CloudOps Helm release is healthy
- You are ready to capture screenshots and destroy the AWS environment the same day

## Install kube-prometheus-stack

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update prometheus-community

kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --version 86.1.0 \
  --set alertmanager.enabled=false \
  --set prometheus.prometheusSpec.retention=6h \
  --set prometheus.prometheusSpec.retentionSize=4GB \
  --set grafana.service.type=ClusterIP
```

Verify:

```bash
kubectl get pods,svc -n monitoring
kubectl rollout status deployment/kube-prometheus-stack-grafana -n monitoring --timeout=180s
```

Expected:

- Prometheus Operator pods are `Running`
- Prometheus pod is `Running`
- Grafana deployment is available

## Enable CloudOps Scraping And SLI Rules

Prometheus Operator CRDs must exist before enabling the CloudOps observability
overlay:

```bash
kubectl wait --for=condition=Established \
  crd/servicemonitors.monitoring.coreos.com \
  crd/prometheusrules.monitoring.coreos.com \
  --timeout=120s

helm upgrade cloudops charts/cloudops-sre-platform \
  --namespace cloudops \
  --reuse-values \
  -f charts/cloudops-sre-platform/values-observability.yaml

kubectl get servicemonitor,prometheusrule -n cloudops
```

Expected:

- `cloudops-cloudops-sre-platform-backend` ServiceMonitor exists
- `cloudops-cloudops-sre-platform-backend-sli` PrometheusRule exists

Verify target and rule discovery:

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090
```

Open:

```text
http://localhost:9090/targets
http://localhost:9090/rules
```

The backend target should be `UP`, and the `cloudops-sli` rule group should be
healthy before using its recording series.

## Open Grafana

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Open:

```text
http://localhost:3000
```

Get the admin password:

```bash
kubectl get secret -n monitoring kube-prometheus-stack-grafana \
  -o jsonpath="{.data.admin-password}" | base64 --decode
```

## Dashboard Targets

Use the built-in Kubernetes dashboards first:

- Kubernetes / Compute Resources / Namespace Pods
- Kubernetes / Compute Resources / Pod
- Kubernetes / Kubelet
- Kubernetes / API server

Useful PromQL checks:

```promql
cloudops:sli_eligible_requests:rate5m
```

```promql
cloudops:sli_availability:ratio_rate5m
```

```promql
cloudops:sli_latency_le_500ms:ratio_rate5m
```

```promql
sum(rate(container_cpu_usage_seconds_total{namespace="cloudops", pod=~"cloudops-cloudops-sre-platform-backend.*", container="backend"}[2m])) by (pod)
```

```promql
sum(container_memory_working_set_bytes{namespace="cloudops", pod=~"cloudops-cloudops-sre-platform-backend.*"}) by (pod)
```

```promql
kube_horizontalpodautoscaler_status_current_replicas{namespace="cloudops", horizontalpodautoscaler="cloudops-cloudops-sre-platform-backend"}
```

```promql
kube_horizontalpodautoscaler_status_desired_replicas{namespace="cloudops", horizontalpodautoscaler="cloudops-cloudops-sre-platform-backend"}
```

## Screenshot Checklist

Capture:

- `kubectl get pods,svc -n monitoring`
- Grafana login screen
- Backend pod CPU during k6 load
- Backend pod memory during k6 load
- HPA current replicas and desired replicas
- Eligible request rate
- Five-minute availability ratio
- Five-minute proportion of requests completed within 500 ms
- CloudOps namespace pod restart count
- Scale-in view after load stops

Store screenshots under:

```text
docs/screenshots/aws-demo-YYYY-MM-DD/
```

Update that folder's `README.md` with:

- What was installed
- Which dashboard or PromQL query each screenshot shows
- When the add-on was uninstalled

## Cleanup

If the CloudOps release will remain installed, remove its Prometheus Operator
resources before uninstalling kube-prometheus-stack:

```bash
helm upgrade cloudops charts/cloudops-sre-platform \
  --namespace cloudops \
  --reuse-values \
  --set backend.metrics.serviceMonitor.enabled=false \
  --set backend.metrics.prometheusRule.enabled=false
```

Then remove kube-prometheus-stack:

```bash
helm uninstall kube-prometheus-stack -n monitoring
kubectl delete namespace monitoring
```

Verify no monitoring pods remain:

```bash
kubectl get pods -n monitoring
```

Helm charts commonly retain installed CRDs. The monitoring workloads are gone
after the commands above, but the Prometheus Operator CRDs may remain until the
EKS cluster is destroyed. Do not delete those cluster-scoped CRDs while another
release depends on them.

Then continue with the normal AWS cleanup flow in `docs/cost-control.md`.
