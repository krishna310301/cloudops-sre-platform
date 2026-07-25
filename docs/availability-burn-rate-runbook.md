# Availability Burn-Rate Response

## Trigger

This runbook applies to:

- `CloudOpsAvailabilityBudgetBurnFast`: 5-minute and 1-hour server-error rates
  exceed 14.4 times the 99.9% availability error budget for 2 minutes.
- `CloudOpsAvailabilityBudgetBurnSlow`: 30-minute and 6-hour server-error rates
  exceed 6 times the error budget for 15 minutes.

The SLI includes user-facing summary, service, incident, and deployment routes.
HTTP `5xx` responses consume the availability budget. Defined `4xx` responses
do not.

## Immediate Checks

Set the target namespace and backend Service name:

```bash
NAMESPACE=cloudops
SERVICE=backend
```

Confirm the alert and recording-rule state:

```bash
kubectl get prometheusrule -n "$NAMESPACE"
kubectl get pods -n "$NAMESPACE" -l app.kubernetes.io/component=backend
kubectl get events -n "$NAMESPACE" --sort-by=.lastTimestamp | tail -30
```

Query the four availability windows through the Prometheus UI or API:

```promql
cloudops:sli_availability:ratio_rate5m{namespace="cloudops",service="backend"}
cloudops:sli_availability:ratio_rate30m{namespace="cloudops",service="backend"}
cloudops:sli_availability:ratio_rate1h{namespace="cloudops",service="backend"}
cloudops:sli_availability:ratio_rate6h{namespace="cloudops",service="backend"}
```

Confirm eligible traffic is nonzero:

```promql
cloudops:sli_eligible_requests:rate5m{namespace="cloudops",service="backend"}
```

## Triage

1. Group `5xx` responses by route and status:

   ```promql
   sum by (route, status_code) (
     rate(cloudops_http_requests_total{
       namespace="cloudops",
       service="backend",
       status_code=~"5.."
     }[5m])
   )
   ```

2. Check backend readiness separately from liveness:

   ```bash
   kubectl port-forward -n "$NAMESPACE" svc/backend 8000:8000
   curl -i http://127.0.0.1:8000/live
   curl -i http://127.0.0.1:8000/ready
   ```

3. Correlate failures with deployment and incident timestamps:

   ```bash
   helm history cloudops -n "$NAMESPACE"
   kubectl rollout status deployment/cloudops-cloudops-sre-platform-backend \
     -n "$NAMESPACE" --timeout=60s
   kubectl logs -n "$NAMESPACE" \
     -l app.kubernetes.io/component=backend \
     --since=20m --all-containers
   ```

4. For readiness failures, inspect RDS reachability, the database Secret, and
   recent PostgreSQL logs using
   [rds-connectivity-secret-rotation-runbook.md](rds-connectivity-secret-rotation-runbook.md).

## Mitigation

- If the burn began after a deployment, roll back to the last healthy Helm
  revision:

  ```bash
  helm history cloudops -n "$NAMESPACE"
  helm rollback cloudops <HEALTHY_REVISION> -n "$NAMESPACE" --wait
  ```

- If only one backend pod is failing, preserve its logs, then allow the
  Deployment to replace it.
- If the database is unreachable, restore connectivity or credentials before
  restarting application pods. Liveness restarts do not repair a database
  dependency.
- If the error source is an optional write path, enable read-only mode through
  reviewed Helm values while the write dependency is repaired.

Do not silence the alert solely because traffic is low. The rules already
require eligible traffic above zero.

## Recovery And Closure

Close the incident only after:

- `/live` and `/ready` return `200`.
- Five-minute availability has recovered and both alert conditions have
  cleared.
- Backend logs show no continuing `5xx` pattern.
- The active deployment revision and image tag are recorded.
- The incident timeline contains detection, mitigation, recovery, and impact.

Record the affected routes, error-rate windows, deployment revision, root
cause, and corrective action. A local drill result is not evidence of EKS or
RDS managed-service recovery.
