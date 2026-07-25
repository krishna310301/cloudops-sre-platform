# Observability

This document covers the CloudOps SRE Platform observability checks for AWS EKS.

Do not run the AWS commands until the short-lived demo environment is created.

## Observability Components

- CloudWatch Logs through the Amazon CloudWatch Observability EKS add-on
- Metrics Server for HPA CPU metrics
- Kubernetes events and rollout status through `kubectl`
- Prometheus-compatible FastAPI request telemetry
- Optional Prometheus and Grafana dashboards through `kube-prometheus-stack`

## CloudWatch Logs

The Amazon CloudWatch Observability EKS add-on installs CloudWatch Agent and Fluent Bit. AWS documents that it can collect infrastructure metrics, application telemetry, and container logs, and that container logs are collected by default.

Backend application logs are emitted as JSON by default. Each request log includes:

- `service`
- `environment`
- `level`
- `message`
- `request_id`
- `http.method`
- `http.path`
- `http.status_code`
- `http.duration_ms`
- `http.client_ip`

State-changing API actions also emit event logs with resource context where applicable:

- `event`
- `service_id`
- `incident_id`
- `deployment_id`
- `incident_status`
- `deployment_status`
- `severity`
- `commit_sha`

The API accepts an incoming `X-Request-ID` header and echoes the same value in the response. If the caller does not send one, the backend generates a request ID and includes it in both the response header and request log.

Runtime knobs:

```text
LOG_LEVEL=INFO
LOG_FORMAT=json
```

## Application Metrics

FastAPI exposes cluster-local Prometheus telemetry at `/metrics`:

- `cloudops_http_requests_total`
  - labels: `method`, route-template `route`, and `status_code`
- `cloudops_http_request_duration_seconds`
  - labels: `method` and route-template `route`
- `cloudops_app_info`
  - label: application `version`

Route templates such as `/incidents/{incident_id}` are used instead of raw
request paths. This prevents resource identifiers from creating unbounded
Prometheus label cardinality. Standard HTTP methods are allowlisted and
unexpected method values are recorded as `OTHER`.

The React dashboard reads catalog data from `/summary` and scoped request SLIs
from `/sli`. The endpoints have different responsibilities:

```text
/summary  dashboard data from PostgreSQL
/sli      scoped recording-rule values and Prometheus source state
/metrics  Prometheus exposition for an internal scraper
```

The production Nginx image returns `404` for public `/api/metrics` requests.
Prometheus should scrape the backend ClusterIP directly:

```bash
kubectl port-forward -n cloudops svc/backend 8000:8000
curl http://127.0.0.1:8000/metrics
```

The Metrics view separates Prometheus request SLIs from catalog status-derived
SLO and error-budget proxies. The proxies remain useful for workflow
demonstration but are labeled so they cannot be mistaken for measured traffic.

## Request-Based SLIs

The optional Helm observability overlay creates a ServiceMonitor and a
PrometheusRule. The first recording rules use a five-minute operational window:

```text
cloudops:sli_eligible_requests:rate5m
cloudops:sli_availability:ratio_rate5m
cloudops:sli_availability:ratio_rate30m
cloudops:sli_availability:ratio_rate1h
cloudops:sli_availability:ratio_rate6h
cloudops:sli_latency_le_500ms:ratio_rate5m
```

Eligible traffic includes only the user-facing `/summary`, `/services*`,
`/incidents*`, and `/deployments*` route templates. It excludes health checks,
Prometheus scrapes, API documentation, unmatched routes, and `/demo/cpu`
because those requests do not represent normal platform use.

Helm scopes each rule expression and output series to the release namespace and
backend Service labels. Multiple chart releases scraped by one Prometheus
therefore do not merge their SLI traffic.

Availability treats HTTP `5xx` responses as service failures. Expected `4xx`
responses remain successful availability events because the API was reachable
and returned a defined client-error response. The latency SLI measures the
proportion of eligible requests completed within 500 milliseconds.

These are short-window SLIs, not evidence of a monthly SLO. Before any eligible
series exist, Prometheus emits no result. If counters exist but remain idle for
the full window, request rate is zero and the ratios are `NaN`; neither state
should be interpreted as an outage or as 100% availability.

### Availability Burn-Rate Alerts

The declared availability objective is 99.9%. Two alerts require both windows
in their pair to exceed the same burn threshold:

| Alert | Windows | Threshold | Hold time | Severity |
|---|---|---:|---:|---|
| `CloudOpsAvailabilityBudgetBurnFast` | 5m and 1h | 14.4x | 2m | page |
| `CloudOpsAvailabilityBudgetBurnSlow` | 30m and 6h | 6x | 15m | ticket |

Both alerts require eligible traffic above zero. Prometheus rule tests prove
their firing behavior from synthetic counters. Response steps and closure
criteria are in
[availability-burn-rate-runbook.md](availability-burn-rate-runbook.md).

### Dashboard Query Contract

Set `PROMETHEUS_URL` to enable `/sli`. Helm's observability overlay uses the
cluster-local kube-prometheus-stack service and scopes queries to the Helm
release namespace and backend Service. `/sli` returns HTTP `200` with one of
four source states:

- `available`: all three five-minute recording rules returned one finite series
- `no_data`: Prometheus answered, but at least one eligible series is absent
- `unconfigured`: no Prometheus URL is configured
- `unavailable`: Prometheus could not complete a trustworthy query or returned
  a non-finite, negative-rate, or out-of-range ratio value

### Evidence Contract

The repository includes two separate workloads because they answer different
questions:

- `load-tests/k6-load-test.js` stresses the excluded `/demo/cpu` route to
  demonstrate HPA behavior.
- `load-tests/k6-sli-evidence.js` sends a fixed, read-only mix to eligible API
  routes so the request SLIs can be observed without changing application data.

After the evidence traffic completes, `scripts/collect_sli_evidence.py` queries
the Prometheus HTTP API and ingests the sanitized k6 run summary. It requires
all matching backend targets to be healthy, exactly one healthy scoped
definition of each recording rule, at least five minutes of traffic with no
response-count mismatch or dropped iterations, one finite result per SLI, and
ratios within `[0, 1]`. Failed response checks are retained rather than rejected
so degraded runs are not selected out. The collector evaluates each recording
series at k6 completion and requires a sample backed by a full five-minute
traffic window. Its JSON output records the traffic timing/configuration,
deployed application version, Prometheus version, query timestamps/raw values,
and hashes of the traffic profile and k6 summary.

This verifies the measurement pipeline for one declared run. It does not turn
the sample into a production workload or prove a long-window objective. The
SLIs aggregate concurrent eligible traffic from the service; they do not carry
a load-run identifier that can isolate k6 requests. The complete execution and
cleanup procedure is in
[grafana-demo.md](grafana-demo.md).

The Prometheus Operator resources remain disabled by default so the base chart
does not depend on external CRDs. Enable them only after kube-prometheus-stack
is healthy:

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

Install instructions are in:

```text
docs/aws-addons.md
```

After installing the add-on and deploying the app, verify CloudWatch log groups:

```bash
CLUSTER_NAME="$(terraform -chdir=infra output -raw cluster_name)"

aws logs describe-log-groups \
  --log-group-name-prefix "/aws/containerinsights/${CLUSTER_NAME}" \
  --query "logGroups[].logGroupName" \
  --output table
```

Expected log groups:

```text
/aws/containerinsights/<cluster-name>/application
/aws/containerinsights/<cluster-name>/dataplane
/aws/containerinsights/<cluster-name>/host
```

Find recent backend logs:

```bash
CLUSTER_NAME="$(terraform -chdir=infra output -raw cluster_name)"

aws logs filter-log-events \
  --log-group-name "/aws/containerinsights/${CLUSTER_NAME}/application" \
  --filter-pattern "backend" \
  --max-items 20
```

Generate backend log traffic:

```bash
ALB_URL="http://$(kubectl get ingress -n cloudops cloudops-cloudops-sre-platform -o jsonpath='{.status.loadBalancer.ingress[0].hostname}')"

curl -i -H "X-Request-ID: demo-health-001" "$ALB_URL/api/health"
curl "$ALB_URL/api/summary"
curl "$ALB_URL/api/demo/cpu?duration_ms=100"
```

Capture screenshots:

- CloudWatch log group list
- Backend pod log events showing JSON request logs and `request_id`
- Frontend/Nginx log events if visible

## Optional Prometheus And Grafana

The June 6 AWS run captured CloudWatch logs, Kubernetes status, and HPA
scale-out. The July 25 evidence run installed the optional Prometheus and
Grafana path and validated target discovery plus request-based SLI rules.

Install commands are in:

```text
docs/grafana-demo.md
```

Verify monitoring pods:

```bash
kubectl get pods -n monitoring
kubectl get svc -n monitoring
```

Open Grafana:

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Useful dashboards and views:

- Kubernetes / Compute Resources / Namespace Pods
- Kubernetes / Compute Resources / Pod
- Kubernetes / Kubelet
- Kubernetes / API server

Useful PromQL:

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
sum(rate(container_cpu_usage_seconds_total{namespace="cloudops"}[2m])) by (pod)
```

```promql
sum(container_memory_working_set_bytes{namespace="cloudops"}) by (pod)
```

```promql
kube_pod_container_status_restarts_total{namespace="cloudops"}
```

```promql
kube_horizontalpodautoscaler_status_current_replicas{namespace="cloudops"}
```

Capture screenshots:

- Backend CPU during k6 load
- Backend memory
- Pod restart count
- HPA current replicas

## Kubernetes Operational Checks

```bash
kubectl get pods,svc,ingress,hpa -n cloudops -o wide
kubectl describe hpa -n cloudops cloudops-cloudops-sre-platform-backend
kubectl logs -n cloudops deploy/cloudops-cloudops-sre-platform-backend --tail=100
kubectl logs -n cloudops deploy/cloudops-cloudops-sre-platform-frontend --tail=100
kubectl get events -n cloudops --sort-by=.lastTimestamp
```

Capture screenshots:

- Pods/services/ingress/HPA overview
- HPA describe output
- Backend logs
- Recent Kubernetes events

## Validation Checklist

- CloudWatch application log group
- Backend logs in CloudWatch
- Frontend logs in CloudWatch
- Kubernetes `kubectl get pods,svc,ingress,hpa`
- HPA scale-out from `kubectl get hpa`, `kubectl top pods`, and pod replica changes
- Optional Grafana pod CPU/memory dashboard
- Optional Grafana HPA scale-out graph
- Optional Grafana request availability and latency SLI graphs
