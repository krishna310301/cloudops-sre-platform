# Project Results

This page summarizes the final state of CloudOps SRE Platform after the local build, AWS validation run, CI/CD hardening, and cleanup work.

## Current Status

- Application: FastAPI backend, React frontend, PostgreSQL schema, seeded reliability data, and local Docker Compose flow are working.
- Kubernetes: Helm chart includes Deployments, Services, Ingress, ConfigMap, Secret support, migration Job, probes, resource limits, HPA, optional ExternalSecret rendering, and an opt-in Prometheus Operator overlay.
- AWS: Terraform defines the short-lived EKS foundation with VPC, EKS, ECR, RDS PostgreSQL, IAM, Secrets Manager, CloudWatch, and ALB Ingress support.
- CI/CD: GitHub Actions validates backend tests, frontend build, Docker image builds, Helm render/lint, Kubernetes and Prometheus Operator manifests, Prometheus rule behavior, Terraform validation, Terraform guardrails, and Checkov scanning.
- Evidence: A read-only k6 profile, sanitized run record, and tested collector can capture contemporaneous scoped target, rule, and five-minute SLI results without presenting them as long-window compliance.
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

- Image deploys use a specific tag instead of `latest`.
- Image tags are validated before ECR publishing.
- Helm deploys use `--atomic`, timeout, release history, and rollout checks.
- Deployment output includes a summary that records image tag, release status, and basic Kubernetes state.
- Rollback guidance is documented in [ci-cd.md](ci-cd.md).

These controls make a failed deploy easier to diagnose and recover without relying on manual memory.

## Secrets Path

The default AWS path keeps the deployment simple:

- GitHub Actions reads the Terraform-created AWS Secrets Manager database secret.
- The workflow writes a Kubernetes Secret consumed by the backend and migration Job.

An optional production-style path is also documented:

- External Secrets Operator
- IRSA-backed access to AWS Secrets Manager
- `ClusterSecretStore`
- Helm-rendered `ExternalSecret`
- Verification and rollback steps

Runbook: [external-secrets.md](external-secrets.md)

## Observability Path

The completed AWS run used CloudWatch logs, Metrics Server, HPA status, and k6 output.

An optional deeper observability run is documented separately with kube-prometheus-stack and Grafana:

- Install and cleanup commands
- Opt-in ServiceMonitor discovery for the backend `/metrics` endpoint
- Five-minute availability and latency recording rules
- Unit-tested rule behavior and CRD-aware manifest validation in CI
- Dashboard targets
- PromQL queries for backend CPU, memory, and HPA replicas
- Screenshot checklist

Runbook: [grafana-demo.md](grafana-demo.md)

## Closure Notes

CloudOps SRE Platform has a validated EKS reliability-operations baseline:

- It runs locally with Docker Compose.
- It deploys to EKS with Helm.
- It models service health, incidents, timelines, deployments, MTTR, SLOs, and error budgets.
- It includes AWS infrastructure as code.
- It validates CI/CD, Kubernetes manifests, Terraform, release tagging, autoscaling, logs, and cleanup.
- It keeps optional production extensions documented without overstating what was part of the completed AWS run.

The next evidence milestone is execution rather than more instrumentation:
perform a short, controlled AWS observability run using the repository's
read-only traffic profile and evidence collector, then commit the sanitized JSON
artifacts and screenshots. Long-window SLO compliance and burn-rate alerts
should not be claimed until the project has a defined SLO policy and enough
retained traffic data.
