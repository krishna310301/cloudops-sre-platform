# HPA Demo

This runbook captures how the backend scales under CPU load on EKS.

Do not run this until:

- Terraform has created EKS
- AWS Load Balancer Controller is installed
- Metrics Server is installed
- CloudOps app is deployed with Helm
- The ALB URL is reachable
- You are ready to capture screenshots and destroy the AWS environment the same day

## 1. Verify HPA Baseline

```bash
kubectl get hpa -n cloudops
kubectl get pods -n cloudops -o wide
kubectl top pods -n cloudops
```

Expected baseline:

- HPA exists for `cloudops-cloudops-sre-platform-backend`
- Backend starts near `2` replicas
- CPU usage is low before load

Capture screenshot:

```text
kubectl get hpa -n cloudops
kubectl get pods -n cloudops -o wide
```

## 2. Find The ALB URL

Enable the bounded CPU endpoint only for the controlled HPA exercise:

```bash
helm upgrade cloudops charts/cloudops-sre-platform \
  --namespace cloudops \
  --reuse-values \
  --set backend.env.demoMode=true
```

```bash
ALB_URL="http://$(kubectl get ingress -n cloudops cloudops-cloudops-sre-platform -o jsonpath='{.status.loadBalancer.ingress[0].hostname}')"
echo "$ALB_URL"
```

Verify the app:

```bash
curl -I "$ALB_URL"
curl "$ALB_URL/api/health"
curl "$ALB_URL/api/demo/cpu?duration_ms=100"
```

Expected:

- App returns HTTP 200
- `/api/health` returns `status: ok`
- `/api/demo/cpu` returns `purpose: hpa-demo`

## 3. Run k6 Load Test

Smoke-test the k6 script locally before running the full HPA demo:

```bash
docker run --rm \
  -e BASE_URL="http://host.docker.internal:8080" \
  -e TARGET_PATH="/api/demo/cpu" \
  -e CPU_DURATION_MS="10" \
  -e SMOKE_TEST="true" \
  -v "$PWD/load-tests:/scripts" \
  grafana/k6:0.54.0 run /scripts/k6-load-test.js
```

Expected:

- `status is 200`
- `hpa demo response`
- `checks: 100%`

Run the collector and load generator from one shell so they share one run ID.
The collector must record the baseline before k6 starts.

```bash
EVIDENCE_DIR="/absolute/path/to/private/run-artifacts"
EVIDENCE_RUN_ID="aws-v1.2.1-$(date -u +%Y%m%dT%H%M%SZ)"
K6_VERSION="$(docker run --rm grafana/k6:0.54.0 version | head -n 1)"
K6_IMAGE_DIGEST="$(
  docker image inspect \
    --format='{{index .RepoDigests 0}}' grafana/k6:0.54.0 |
    cut -d@ -f2
)"
export EVIDENCE_DIR EVIDENCE_RUN_ID K6_VERSION K6_IMAGE_DIGEST

test -n "$EVIDENCE_RUN_ID"
test ! -e "$EVIDENCE_DIR/hpa-timeline.json"
test ! -e "$EVIDENCE_DIR/hpa-timeline-live.log"
test ! -e "$EVIDENCE_DIR/hpa-k6-summary.json"
test ! -e "$EVIDENCE_DIR/hpa-failures.jsonl"

python3 scripts/capture_hpa_timeline.py \
  --run-id "$EVIDENCE_RUN_ID" \
  --namespace cloudops \
  --hpa cloudops-cloudops-sre-platform-backend \
  --deployment cloudops-cloudops-sre-platform-backend \
  --pod-selector \
    app.kubernetes.io/instance=cloudops,app.kubernetes.io/component=backend \
  --interval-seconds 15 \
  --output "$EVIDENCE_DIR/hpa-timeline.json" \
  >"$EVIDENCE_DIR/hpa-timeline-live.log" 2>&1 &
TIMELINE_PID=$!

echo "collector PID: $TIMELINE_PID"
tail -f "$EVIDENCE_DIR/hpa-timeline-live.log"
```

Wait until the live log shows a healthy two-replica baseline, then stop
`tail -f` with `Ctrl-C`. Confirm the collector itself is still running:

```bash
kill -0 "$TIMELINE_PID"
```

Run k6 in the same shell:

```bash
docker run --rm \
  -e BASE_URL="$ALB_URL" \
  -e TARGET_PATH="/api/demo/cpu" \
  -e CPU_DURATION_MS="350" \
  -e EVIDENCE_RUN_ID="$EVIDENCE_RUN_ID" \
  -e EVIDENCE_SUMMARY_PATH="/evidence/hpa-k6-summary.json" \
  -e K6_VERSION="$K6_VERSION" \
  -v "$PWD/load-tests:/scripts:ro" \
  -v "$EVIDENCE_DIR:/evidence" \
  grafana/k6:0.54.0 \
  --log-format=json \
  --log-output=file=/evidence/hpa-failures.jsonl \
  run /scripts/k6-load-test.js
```

Use the pinned container for controlled evidence; a local k6 binary does not
provide the required immutable image identity. The summary partitions every
request into HTTP `200`, unexpected HTTP status, or transport error. It also
counts a `200` response with an invalid HPA payload as a functional failure.
Every failed request emits a sanitized JSON event with its reason, status, k6
error code, virtual user, iteration, and returned request ID. Retain the raw
JSONL privately even when it is empty. Do not commit it: k6 may add unrelated
runtime lines. The compiler extracts the allowed fields into the sanitized
compiled evidence and retains only the raw file's SHA-256.

After the backend has returned to two ready replicas for at least three
timeline samples, stop and reap the background collector. It publishes the
timeline without overwriting an existing artifact:

```bash
kill -INT "$TIMELINE_PID"
wait "$TIMELINE_PID"
```

## 4. Watch Scale-Out

In separate terminals:

```bash
kubectl get hpa -n cloudops -w
```

```bash
kubectl get pods -n cloudops -w
```

```bash
kubectl top pods -n cloudops
```

Expected during load:

- HPA CPU target rises above `60%`
- Backend replicas increase above baseline
- New backend pods move to `Running`

Capture screenshots:

- `kubectl get hpa -n cloudops`
- `kubectl get pods -n cloudops -o wide`
- `kubectl top pods -n cloudops`

## 5. Optional During-Load Grafana Capture

The controlled v1.2.1 run requires kube-prometheus-stack because the separate
request-SLI gate depends on scoped Prometheus targets and recording rules.
Grafana screenshots remain optional; the machine-readable Prometheus evidence
does not. Do not start the separate request-SLI workload during HPA load or
scale-in.

Full install, dashboard, screenshot, and cleanup steps are in `docs/grafana-demo.md`.

Open Grafana:

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Open:

```text
http://localhost:3000
```

Useful PromQL queries:

```promql
sum(rate(container_cpu_usage_seconds_total{namespace="cloudops", pod=~"cloudops-cloudops-sre-platform-backend.*", container="backend"}[2m])) by (pod)
```

```promql
kube_deployment_status_replicas_available{namespace="cloudops", deployment="cloudops-cloudops-sre-platform-backend"}
```

```promql
kube_horizontalpodautoscaler_status_current_replicas{namespace="cloudops", horizontalpodautoscaler="cloudops-cloudops-sre-platform-backend"}
```

Capture screenshots:

- Backend pod CPU increasing during load
- Backend replica count increasing
- HPA current replicas vs desired replicas

## 6. Verify Scale-In

After k6 stops, wait several minutes:

```bash
kubectl get hpa -n cloudops
kubectl get pods -n cloudops
kubectl top pods -n cloudops
```

Expected:

- CPU decreases
- HPA eventually scales backend back toward baseline

Compile the sanitized evidence after recording the application version,
fixed commit, cluster version, pinned k6 identity, executed workload hash, and
deployed image digests in a private context JSON. The context, k6 summary, and
timeline must use the same `EVIDENCE_RUN_ID`.

```bash
CLUSTER_NAME="$(terraform -chdir=infra output -raw cluster_name)"
CLUSTER_VERSION="$(
  aws eks describe-cluster \
    --region us-east-1 \
    --name "$CLUSTER_NAME" \
    --query 'cluster.version' \
    --output text
)"
BACKEND_IMAGE_DIGEST="$(
  kubectl get pods -n cloudops \
    -l app.kubernetes.io/instance=cloudops,app.kubernetes.io/component=backend \
    -o jsonpath='{.items[0].status.containerStatuses[0].imageID}' |
    sed 's/.*@//'
)"
FRONTEND_IMAGE_DIGEST="$(
  kubectl get pods -n cloudops \
    -l app.kubernetes.io/instance=cloudops,app.kubernetes.io/component=frontend \
    -o jsonpath='{.items[0].status.containerStatuses[0].imageID}' |
    sed 's/.*@//'
)"
WORKLOAD_SHA256="$(
  shasum -a 256 load-tests/k6-load-test.js |
    awk '{print $1}'
)"

test "$CLUSTER_VERSION" = "1.35"
test -n "$K6_VERSION"
test -n "$K6_IMAGE_DIGEST"
test -n "$BACKEND_IMAGE_DIGEST"
test -n "$FRONTEND_IMAGE_DIGEST"
test -n "$WORKLOAD_SHA256"
test ! -e "$EVIDENCE_DIR/hpa-context.json"
umask 077

jq -n \
  --arg run_id "$EVIDENCE_RUN_ID" \
  --arg cluster_version "$CLUSTER_VERSION" \
  --arg k6_version "$K6_VERSION" \
  --arg k6_image_digest "$K6_IMAGE_DIGEST" \
  --arg workload_sha256 "$WORKLOAD_SHA256" \
  --arg backend_digest "$BACKEND_IMAGE_DIGEST" \
  --arg frontend_digest "$FRONTEND_IMAGE_DIGEST" \
  '{
    schema_version: 1,
    run_id: $run_id,
    environment: "aws-eks-us-east-1",
    application_version: "v1.2.0",
    git_commit: "c38d2db36ec4438cc3ec0c629abe36c8bb0e04c8",
    cluster_version: $cluster_version,
    k6_version: $k6_version,
    k6_image_digest: $k6_image_digest,
    workload_sha256: $workload_sha256,
    namespace: "cloudops",
    service: "backend",
    images: {
      backend: $backend_digest,
      frontend: $frontend_digest
    }
  }' >"$EVIDENCE_DIR/hpa-context.json"

python3 scripts/compile_hpa_evidence.py \
  --k6-summary "$EVIDENCE_DIR/hpa-k6-summary.json" \
  --timeline "$EVIDENCE_DIR/hpa-timeline.json" \
  --context "$EVIDENCE_DIR/hpa-context.json" \
  --workload load-tests/k6-load-test.js \
  --failure-log "$EVIDENCE_DIR/hpa-failures.jsonl" \
  --output "$EVIDENCE_DIR/hpa-evidence.json"
```

The generated context JSON has this schema:

```json
{
  "schema_version": 1,
  "run_id": "<same EVIDENCE_RUN_ID>",
  "environment": "aws-eks-us-east-1",
  "application_version": "v1.2.0",
  "git_commit": "c38d2db36ec4438cc3ec0c629abe36c8bb0e04c8",
  "cluster_version": "1.35",
  "k6_version": "<captured K6_VERSION>",
  "k6_image_digest": "<captured sha256 digest>",
  "workload_sha256": "<SHA-256 of load-tests/k6-load-test.js>",
  "namespace": "cloudops",
  "service": "backend",
  "images": {
    "backend": "<deployed sha256 digest>",
    "frontend": "<deployed sha256 digest>"
  }
}
```

The compiler rejects inconsistent counts, mismatched run IDs, altered workload
content, missing CPU-to-scale-out correlation, incomplete scale-in, missing
failure events, unknown image digests, incomplete run metadata, and evidence
overwrites. Pod unavailability and restarts remain visible findings rather than
being filtered out.

Only after the compiler passes, run the separate request-SLI procedure in
`docs/grafana-demo.md`. That procedure starts with another two-replica
stabilization gate.

Capture screenshot:

```text
kubectl get hpa -n cloudops
kubectl get pods -n cloudops
```

## 7. Validation Checklist

- Baseline HPA before load
- k6 load test running
- Backend pod scale-out
- HPA CPU target above threshold
- `kubectl top pods` during load
- Prometheus targets, rules, and compiled request-SLI evidence
- Optional Grafana CPU graph and HPA/current replicas graph
- Scale-in after load stops
- Machine-readable k6 summary and HPA timeline
- Private raw k6 log and sanitized failure events in compiled evidence
- Compiled evidence with workload and artifact hashes

After validation is complete, disable the CPU endpoint again:

```bash
helm upgrade cloudops charts/cloudops-sre-platform \
  --namespace cloudops \
  --reuse-values \
  --set backend.env.demoMode=false
```
