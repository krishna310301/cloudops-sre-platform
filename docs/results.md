# Project Results

This page summarizes the final state of CloudOps SRE Platform after the local build, AWS validation run, CI/CD hardening, and cleanup work.

## Current Status

- Application: FastAPI backend, React frontend, PostgreSQL schema, seeded reliability data, and local Docker Compose flow are working.
- Kubernetes: Helm chart includes Deployments, Services, Ingress, ConfigMap, Secret support, migration Job, probes, resource limits, HPA, optional ExternalSecret rendering, and an opt-in Prometheus Operator overlay.
- AWS: Terraform defines the short-lived EKS foundation with VPC, EKS, ECR, RDS PostgreSQL, IAM, Secrets Manager, CloudWatch, and ALB Ingress support.
- CI/CD: GitHub Actions validates backend and frontend behavior, Docker image builds, Helm render/lint, Kubernetes and Prometheus Operator manifests, Prometheus rule behavior, Terraform validation, Terraform guardrails, and blocking Checkov scanning.
- Evidence: A July 25 AWS observability run used the read-only k6 profile and tested collector to capture scoped target, rule, and five-minute SLI results without presenting them as long-window compliance.
- Release safety: Manual AWS deploys use explicit image tags, Helm atomic rollouts, release history, rollout status checks, deployment summaries, and rollback guidance.
- Cleanup: The AWS demo run was destroyed after validation. Current Terraform state and AWS checks confirmed no active CloudOps demo resources.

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

## HPA And Load Result

The backend HPA was validated with k6 against the bounded CPU demo endpoint.

| Metric | Result |
|---|---:|
| HTTP requests | 2,035 |
| Success rate | 99.5% |
| Failed requests | 10 / 2,035 |
| p95 latency | 1.52s |
| Max virtual users reached | 34 |
| HPA CPU observation | 444% current / 60% target |
| Backend replicas | 2 -> 6 during load, then back to 2 after load stopped |

The important behavior was not perfect synthetic load-test performance. The useful result was that the platform exposed enough Kubernetes and CloudWatch state to explain scale-out, steady state, and scale-in.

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
database outage. The remaining evidence milestone is retained representative
traffic over a declared long window plus a managed AWS failure exercise. Until
then, the repository claims a validated measurement and alerting pipeline, not
long-window SLO compliance or EKS/RDS recovery.
