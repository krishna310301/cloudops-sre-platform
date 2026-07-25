# AWS Validation v1.2.1 Specification

## Purpose

Run one short-lived, controlled AWS validation of the v1.2.0 application and
the current reliability controls. The objective is to produce explainable
evidence, not to tune the workload until it reports perfect results.

## Fixed Point

- Application release: `v1.2.0`
- Git commit: `c38d2db36ec4438cc3ec0c629abe36c8bb0e04c8`
- AWS region: `us-east-1`
- EKS version: `1.35` under standard support at preflight
- Terraform state: local, with zero managed resources at preflight
- AWS resource baseline: zero resources tagged
  `Project=cloudops-sre-platform` at preflight

## Cost And Time Boundary

- Existing AWS cost budget: `My Zero-Spend Budget`
- Budget limit: USD 1, with an actual-cost notification above USD 0.01
- Initiate teardown no later than `2026-07-26T00:30:00Z`
- Complete teardown and zero-resource checks no later than
  `2026-07-26T01:30:00Z`
- Initiate teardown within 150 minutes of Terraform apply even if the absolute
  deadline is later.
- Do not leave the environment running overnight.

The budget is an alert, not an enforcement control. The teardown deadline is
the primary cost control.

The deadline was revised before provisioning at `2026-07-25T21:50:00Z` after
the pre-apply evidence review took longer than planned. The extension preserves
same-day local teardown and does not relax the USD 1 budget alert.

## Public Evidence Seams

### HPA k6 summary

The HPA workload must emit a machine-readable JSON summary containing:

- schema, profile, and per-execution run identifiers
- completion timestamp and k6 version
- configured stages, target path, and CPU duration
- request count, response-check passes/failures, dropped iterations, and
  observed duration
- HTTP status classes, unexpected statuses, transport errors, and invalid
  functional responses
- p50, p90, p95, and p99 latency
- one sanitized failure event for every categorized failed request

### Kubernetes timeline

The run must retain timestamped observations covering:

- HPA current/desired replicas and current/target CPU
- backend Deployment ready/available replicas
- backend pod readiness and restart totals
- baseline, maximum scale-out, and stable scale-in
- the same per-execution run identifier used by k6 and the run context

### Compiled evidence

The evidence compiler must reject:

- the wrong profile or schema
- missing or internally inconsistent request/check/status counts
- an absent baseline or scale-out observation
- no return to the baseline replica count
- a missing CPU-threshold breach or scale-out outside the k6 run window
- pod unavailability or restarts that are omitted from the verdict
- missing or mismatched run identity, fixed commit, application version,
  workload hash, image digests, k6 identity, or cluster version
- missing retained failure events, including invalid `200` response bodies
- an existing output file

The compiled record must retain workload and source-artifact SHA-256 hashes and
state limitations explicitly.

## AWS Validation Gates

### Platform

- Terraform plan contains only the reviewed CloudOps resources.
- EKS nodes become `Ready`.
- AWS Load Balancer Controller, Metrics Server, and
  kube-prometheus-stack become healthy.
- Backend and frontend Deployments complete their rollouts.
- Helm test traffic succeeds while NetworkPolicies are enabled.

### Access And Runtime Security

- ALB ingress is restricted to the operator `/32`.
- AWS presentation mode reports writes disabled.
- A public mutation request returns `403`.
- Public `/api/metrics` returns `404`.
- Backend `/live` and `/ready` return `200` while PostgreSQL is reachable.
- Application containers run as non-root with read-only root filesystems,
  dropped capabilities, and no privilege escalation.
- Backend and frontend PodDisruptionBudgets are present.

### HPA Workload

- Begin with two backend replicas.
- Produce a recorded CPU-driven scale-out above the baseline.
- Return to two replicas and remain there for three consecutive observations.
- Record every non-200 response and transport error.
- Treat a non-zero failure rate as a finding to explain, not a value to hide.
- The existing threshold remains below 5%; the evidence report also calculates
  whether the run stayed below 1%.

### Request SLI Workload

- Run the read-only traffic profile separately after HPA stabilization.
- Run for at least seven minutes with zero dropped iterations.
- Record check failures rather than filtering them out.
- Require healthy scoped Prometheus targets and recording rules.
- Capture eligible request rate, server-error availability, and
  requests-at-or-below-500-ms ratio.

## Evidence Package

Commit only sanitized artifacts:

- HPA k6 summary
- Kubernetes HPA timeline
- compiled HPA evidence
- SLI k6 summary and compiled Prometheus evidence
- runtime-control verification
- Terraform apply/destroy summaries
- zero-resource closure record
- findings report with passed, failed, and inconclusive controls

Do not commit account IDs, credentials, secret values, database endpoints,
operator IPs, ALB hostnames, or kubeconfig contents.
Keep the raw k6 JSONL private because it may include runtime lines outside the
whitelisted failure-event schema. The compiled HPA record carries sanitized
events and the raw log's SHA-256.

## Claim Boundary

This run may validate the declared EKS deployment, HPA behavior, NetworkPolicy
path, runtime security settings, request-SLI pipeline, and same-day teardown.
It does not establish production capacity, monthly SLO compliance, RDS
failover, backup/restore behavior, multi-region resilience, authentication, or
HTTPS.
