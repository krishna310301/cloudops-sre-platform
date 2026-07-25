# Prometheus Evidence And Optional Grafana Demo

This runbook is optional for an app-only demo. Prometheus collection is
required for the controlled v1.2.1 validation; Grafana screenshots remain
optional presentation aids. Run it only after the application is healthy.

Do not start this path until:

- Terraform has created the EKS cluster
- Metrics Server is installed
- The CloudOps Helm release is healthy
- A live capacity check shows enough node memory for the monitoring stack
- You are ready to capture screenshots and destroy the AWS environment the same day

The standard two-node setting is sized for the app-only demo. Check actual and
requested capacity before installing Prometheus:

```bash
kubectl top nodes
kubectl describe nodes
```

If the cluster lacks headroom, change `node_desired_size` in the local
`infra/terraform.tfvars`, review a Terraform plan that updates only the managed
node group, apply it, and wait for the new node to become `Ready`. The July 25
evidence run scaled from two to three `t3.small` nodes after observing 65-66%
memory usage; this is run evidence, not a universal sizing rule.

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

## Generate Representative Read-Only Traffic

The HPA load test targets `/api/demo/cpu`, which is deliberately excluded from
the request SLIs. Use the separate evidence profile for this run. It sends a
fixed mix of read-only requests to summary, service, incident, and deployment
endpoints for seven minutes, covering a complete five-minute SLI window.

Do not start this workload until the HPA collector has recorded three
15-second baseline observations, the collector has been stopped, and the HPA
evidence compiler has passed. Recheck stabilization:

```bash
kubectl get hpa cloudops-cloudops-sre-platform-backend \
  -n cloudops -o json |
  jq -e '
    .status.currentReplicas == 2
    and .status.desiredReplicas == 2
  '

kubectl get deployment cloudops-cloudops-sre-platform-backend \
  -n cloudops -o json |
  jq -e '
    .spec.replicas == 2
    and .status.readyReplicas == 2
    and .status.availableReplicas == 2
  '
```

Set `BASE_URL` to the deployed ALB URL:

```bash
mkdir -p docs/screenshots/aws-demo-YYYY-MM-DD

docker run --rm \
  -e BASE_URL="http://REPLACE_WITH_ALB_DNS_NAME" \
  -e EVIDENCE_DURATION="7m" \
  -e REQUEST_RATE="5" \
  -e K6_VERSION="0.54.0" \
  -e EVIDENCE_SUMMARY_PATH="/evidence/k6-sli-summary.json" \
  -v "$PWD/load-tests:/scripts:ro" \
  -v "$PWD/docs/screenshots/aws-demo-YYYY-MM-DD:/evidence" \
  grafana/k6:0.54.0 run /scripts/k6-sli-evidence.js
```

This is a measurement workload, not a performance benchmark. Keep the k6
summary JSON as evidence of the executed duration, rate, request count, response
checks, and any dropped iterations. After the run, wait for one more rule
evaluation, then run the collector within two minutes of k6 completion:

```bash
sleep 35
```

## Collect Machine-Readable SLI Evidence

Keep the Prometheus port-forward running, then collect a sanitized JSON record:

```bash
python3 scripts/collect_sli_evidence.py \
  --prometheus-url http://127.0.0.1:9090 \
  --environment aws-eks-us-east-1 \
  --application-version REPLACE_WITH_DEPLOYED_IMAGE_TAG \
  --namespace cloudops \
  --service backend \
  --traffic-profile load-tests/k6-sli-evidence.js \
  --k6-summary docs/screenshots/aws-demo-YYYY-MM-DD/k6-sli-summary.json \
  --output docs/screenshots/aws-demo-YYYY-MM-DD/sli-evidence.json
```

Use the deployed immutable image tag from the deployment summary for
`--application-version`. The collector records this operator-supplied value but
cannot independently derive it from Prometheus, so retain the rollout evidence
beside the JSON files.

The collector fails instead of writing evidence when:

- any matching backend scrape target is unhealthy
- a scoped recording rule is missing, duplicated, or unhealthy
- the configured or observed k6 run is shorter than five minutes, has dropped
  iterations, or completed more than two minutes ago
- request and response-check counts do not match
- a query returns multiple series
- traffic is idle and a ratio is `NaN`
- a ratio is outside `[0, 1]`
- the output file already exists

Failed response checks do not invalidate evidence; excluding a degraded run
would bias the result. They remain visible in both JSON files but do not map
one-to-one to backend availability: expected `4xx` responses count as available
in the SLI, while DNS, ALB, and other edge failures may never reach FastAPI.

The collector evaluates the recording series at k6 completion time and requires
the returned samples to be at least five minutes after traffic started. The JSON
records the Prometheus version, target and rule health, query
timestamps and raw values, SLI values, environment scope, executed k6 metadata,
deployed application version, and SHA-256 hashes of the profile and k6 summary.
Review both files before committing:

```bash
jq . docs/screenshots/aws-demo-YYYY-MM-DD/k6-sli-summary.json
jq . docs/screenshots/aws-demo-YYYY-MM-DD/sli-evidence.json
```

`pipeline_validated: true` means the five-minute measurement path worked for
that contemporaneous environment and recorded traffic run. The SLI metrics
aggregate all eligible traffic, so requests from other users during the same
window cannot be separated from k6 traffic. This does not mean a monthly SLO was
met.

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
- Prometheus target and recording-rule health
- k6 SLI evidence traffic summary
- Sanitized `k6-sli-summary.json`
- Sanitized `sli-evidence.json`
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
- The traffic duration, rate, and both evidence JSON filenames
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
