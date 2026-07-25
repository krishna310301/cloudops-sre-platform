# Project Results

This page summarizes the final state of CloudOps SRE Platform after the local build, AWS validation run, CI/CD hardening, and cleanup work.

## Current Status

- Application: FastAPI backend, React frontend, PostgreSQL schema, seeded reliability data, and local Docker Compose flow are working.
- Kubernetes: Helm chart includes Deployments, Services, Ingress, ConfigMap, Secret support, migration Job, probes, resource limits, HPA, optional ExternalSecret rendering, and an opt-in Prometheus Operator overlay.
- AWS: Terraform defines the short-lived EKS foundation with VPC, EKS, ECR, RDS PostgreSQL, IAM, Secrets Manager, CloudWatch, and ALB Ingress support.
- CI/CD: GitHub Actions validates backend and frontend behavior, Docker image builds, Helm render/lint, Kubernetes and Prometheus Operator manifests, Prometheus rule behavior, Terraform validation, Terraform guardrails, and blocking Checkov scanning.
- Evidence: The controlled v1.2.1 run retains separate HPA and read-only SLI workloads, runtime controls, Terraform lifecycle, findings, artifact hashes, and service-native zero-resource closure without presenting short windows as long-window compliance.
- Release safety: Manual AWS deploys use explicit image tags, Helm atomic rollouts, release history, rollout status checks, deployment summaries, and rollback guidance.
- Cleanup: The controlled AWS environment was destroyed after validation. Terraform state and 13 service-native AWS checks reached zero; the historical tag index is retained as an inconclusive supplemental check.

## AWS Validation Run

The AWS run was intentionally short-lived to keep cost under control.

| Area | Result |
|---|---|
| Date | June 6, 2026 |
| Region | `us-east-1` |
| Cluster | EKS cluster active during the run |
| Nodes | 2 worker nodes ready |
| Ingress | Application served through AWS Application Load Balancer |
| Database | Backend connected to private RDS PostgreSQL using Secrets Manager-backed credentials |
| Logs | CloudWatch log groups captured application and cluster logging |
| Cleanup | Terraform destroy completed and post-destroy checks found no active demo resources |

Screenshot gallery: [screenshots/aws-demo-2026-06-06](screenshots/aws-demo-2026-06-06/)

Detailed run notes: [aws-demo-run.md](aws-demo-run.md)

## AWS Observability Evidence Run

A second short-lived AWS run validated the request-based SLI pipeline and used
the findings from its first pass to harden the deployed images before accepting
the final result.

| Area | Final result |
|---|---|
| Date | July 25, 2026 |
| Region | `us-east-1` |
| Application version | `d41780f5b2ed2bedccbf2a18e3063515f96ab8c0` |
| Runtime | EKS `1.35.6`, three `t3.small` workers for the observability pass |
| Traffic profile | 7 minutes at 5 read-only iterations/second |
| k6 execution | 2,101 requests; 2,101 checks passed; 0 failed; 0 dropped iterations |
| Prometheus discovery | 2 matched backend targets; both healthy |
| Server-error availability SLI | `1.0000` over the contemporaneous five-minute window |
| Latency SLI | `1.0000` of eligible requests at or below 500 ms |
| Eligible request rate | `5.0259` requests/second |
| Image scan gate | Backend and frontend ECR scans recorded 0 findings (operator-recorded) |
| Cleanup | Terraform state and 13 AWS service checks recorded 0 project resources (operator-recorded) |

The first pass produced valid SLI measurements but was not accepted because ECR
found critical and high base-image
vulnerabilities. The runtime bases were refreshed and pinned by digest, both
images were rebuilt and tested, the operator recorded zero findings from both
ECR rescans, and the same traffic profile was rerun against the replacement
digests.

Evidence pack:
[screenshots/aws-demo-2026-07-25](screenshots/aws-demo-2026-07-25/)

The evidence pack stores machine-readable k6 and Prometheus output. It does not
store raw ECR scan or cleanup command output, so those two totals remain
operator-recorded. The measurements establish that the instrumentation and
evidence pipeline worked for one controlled run. They do not establish a
monthly SLO, production capacity, or failure-mode resilience.

## Controlled AWS Validation v1.2.1

The current run fixed the application at release `v1.2.0`, commit
`c38d2db36ec4438cc3ec0c629abe36c8bb0e04c8`, and EKS `1.35`. HPA load and
request-SLI traffic ran separately so the SLI measurement was not contaminated
by the intentionally CPU-saturating workload.

| Area | Result |
|---|---|
| HPA traffic | 18,819 requests; 37,638 checks passed; 0 request failures; 0 dropped iterations |
| HPA behavior | CPU maximum `496%` against a `60%` target; replicas `2 → 6 → 2`; 0 pod restarts |
| HPA latency | p50 `762 ms`; p95 `1,939 ms`; p99 `2,694 ms` on the intentionally CPU-heavy route |
| SLI traffic | 2,101 read-only requests over 7 minutes; 2,101 checks passed; 0 failed; 0 dropped |
| Prometheus | 2 of 2 targets healthy; all required scoped rules healthy |
| Five-minute SLIs | availability `1.0000`; at or below 500 ms `1.0000`; eligible rate `4.9963` requests/second |
| Platform/runtime controls | 18 of 18 passed, including add-ons, rollouts, public boundaries, security contexts, policies, logs, and image scans |
| Terraform lifecycle | Creation-only plan; 54 managed resources destroyed; final state count `0` |
| Closure | Terraform state and 13 service-native project checks returned `0`; the supplemental tag index retained 4 historical mappings and is inconclusive |

Two of 59 HPA timeline samples captured new replicas becoming ready during the
2-to-4 and 4-to-6 scale-out transitions. Those samples are retained as
`pod_unavailability_observed=true` and
`deployment_replica_shortfall_observed=true`. They coincided with no request
failures or restarts, but they are not proof that the system tolerates an
actual pod, node, zone, network, or database failure.

Evidence pack:
[evidence/aws-validation-2026-07-25](evidence/aws-validation-2026-07-25/)

## Local Database Recovery Drill

The production Compose topology was exercised by stopping only PostgreSQL while
the backend remained running, then starting PostgreSQL and waiting for
readiness to recover.

| Observation | Result |
|---|---:|
| Initial liveness/readiness | `200 / 200` |
| Database stopped | liveness `200`, readiness `503` |
| Database restarted | liveness `200`, readiness `200` |
| Observed recovery interval | `1.176984s` |

Machine-readable evidence:
[evidence/local-recovery-2026-07-25.json](evidence/local-recovery-2026-07-25.json)

The drill proves the application's health semantics and connection recovery in
Docker Compose. It does not prove EKS, RDS, failover, backup, or restore
behavior.

## Historical HPA Baseline

The June 6 run established the first AWS autoscaling baseline. It remains
historical evidence; the controlled v1.2.1 result above is the current claim.

| Metric | Result |
|---|---:|
| HTTP requests | 2,035 |
| Success rate | 99.5% |
| Failed requests | 10 / 2,035 |
| p95 latency | 1.52s |
| Max virtual users reached | 34 |
| HPA CPU observation | 444% current / 60% target |
| Backend replicas | 2 -> 6 during load, then back to 2 after load stopped |

The 10 failed requests in this earlier run are not merged with or relabeled as
the newer run. Keeping both results preserves the project history while
preventing the weaker baseline from being presented as the current outcome.

## Delivery Controls

The deployment workflow was tightened after the initial AWS run:

- ECR rejects tag replacement, and image deploys use a unique explicit tag.
- Image tags are validated before ECR publishing.
- Helm deploys use `--atomic`, timeout, release history, and rollout checks.
- Deployment output includes a summary that records image tag, release status, and basic Kubernetes state.
- Rollback guidance is documented in [ci-cd.md](ci-cd.md).

These controls make a failed deploy easier to diagnose and recover without relying on manual memory.

## Secrets Path

The default AWS path keeps the deployment simple:

- GitHub Actions reads the Terraform-created AWS Secrets Manager database secret.
- The workflow writes a Kubernetes Secret consumed by the backend and migration Job.

The External Secrets runbook defines an optional controller-managed secret
path:

- External Secrets Operator
- IRSA-backed access to AWS Secrets Manager
- `ClusterSecretStore`
- Helm-rendered `ExternalSecret`
- Verification and rollback steps

Runbook: [external-secrets.md](external-secrets.md)

## Observability Path

The July 25 AWS run executed this observability path with
kube-prometheus-stack and Grafana:

- Install and cleanup commands
- Opt-in ServiceMonitor discovery for the backend `/metrics` endpoint
- Five-minute request indicators
- Dashboard targets
- PromQL queries for backend CPU, memory, and HPA replicas
- Screenshot checklist

The current repository adds controls that were validated locally and in CI
after that AWS run:

- 30-minute, 1-hour, and 6-hour availability recordings
- Fast and slow multi-window availability burn-rate alerts
- Dashboard consumption of scoped Prometheus request SLIs
- Unit-tested rule behavior and CRD-aware manifest validation

Runbook: [grafana-demo.md](grafana-demo.md)

## Closure Notes

CloudOps SRE Platform has a validated EKS reliability-operations baseline:

- It runs locally with Docker Compose.
- It deploys to EKS with Helm.
- It models service health, incidents, timelines, deployments, MTTR, SLOs, and error budgets.
- It includes AWS infrastructure as code.
- It validates CI/CD, Kubernetes manifests, Terraform, release tagging, autoscaling, logs, and cleanup.
- It keeps optional production extensions documented without overstating what was part of either AWS run.

The repository now declares a 99.9% availability objective, validates
multi-window burn-rate alert behavior, and records one controlled local
database outage. The remaining evidence milestones are representative traffic
over a declared long window plus managed AWS failure exercises for node, zone,
and RDS behavior. Until then, the repository claims a validated measurement
and alerting pipeline, not long-window SLO compliance or EKS/RDS recovery.
