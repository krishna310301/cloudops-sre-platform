# Resume Notes

## Project Title

CloudOps SRE Platform | EKS, Helm, ECR, RDS, Terraform, FastAPI, React

## One-Line Description

CloudOps SRE Platform is a cloud-native reliability operations dashboard validated on Amazon EKS to track service health, deployments, incidents, MTTR, and SLO-style reliability views while demonstrating Kubernetes deployment, CI/CD, autoscaling, observability, and infrastructure as code.

## Resume Bullets

- Built CloudOps SRE Platform, a cloud-native reliability operations dashboard on Amazon EKS using React, FastAPI, PostgreSQL/RDS, Docker, ECR, Helm, ALB Ingress, Terraform, and GitHub Actions.
- Implemented bounded Prometheus request telemetry, tested availability/latency recording rules, and a reproducible evidence collector; an AWS run completed 2,101 requests with 2,101 passed checks and two healthy backend targets.
- Validated HPA scale-out from 2 to 6 replicas and hardened delivery with GitHub OIDC, immutable ECR tags, critical/high image-scan gates, and atomic Helm rollouts.

## Interview Talking Points

- Why EKS and Helm were used instead of a single EC2 deployment
- How backend HPA is triggered and proven with k6
- How ALB Ingress routes traffic to the frontend
- How the frontend proxies `/api` requests to the backend service
- How RDS is kept private
- How Secrets Manager feeds the app database URL
- How CloudWatch logs, Kubernetes events, Metrics Server, and HPA status support day-two troubleshooting
- How kube-prometheus-stack discovered both backend targets and evaluated the request SLI rules
- Why a seven-minute SLI sample validates the pipeline but cannot prove a monthly SLO
- How the project is designed for same-day teardown to control cost

## STAR Story Prompts

### Reliability Operations

Situation: Platform teams need one place to view service health, incidents, deployments, and MTTR.

Task: Build a cloud-native reliability dashboard that maps to real SRE workflows.

Action: Implemented FastAPI APIs, React dashboard, PostgreSQL schema, incident timelines, deployment history, and MTTR calculations.

Result: Created a cloud operations project that demonstrates production operations concepts beyond a simple CRUD app.

### Kubernetes And Autoscaling

Situation: Cloud and platform roles often expect hands-on Kubernetes/EKS experience.

Task: Demonstrate deployment, probes, resources, and HPA scaling.

Action: Packaged the app with Helm, configured resource requests/limits and HPA, and added a bounded CPU endpoint plus k6 load test.

Result: The project captured scale-out and scale-in evidence with `kubectl`, Metrics Server, HPA status, and load-test screenshots.

### Observability Evidence

Situation: Dashboard status proxies did not provide defensible request-based
reliability evidence.

Task: Build and validate a scoped SLI pipeline without claiming long-window
production reliability.

Action: Added bounded Prometheus labels, recording rules and rule tests, a
read-only k6 profile, and an evidence collector that verifies target health,
rule scope, timing, and artifact hashes.

Result: The accepted AWS run completed 2,101 requests with 2,101 passed checks,
two healthy backend targets, and no dropped iterations. The five-minute
availability and latency ratios were both `1.0000`.

### Cost Control

Situation: EKS, RDS, NAT Gateway, and ALB can become expensive if left running.

Task: Build an AWS demo that proves skill without ongoing cost.

Action: Designed local-first validation, short-lived Terraform deployment, evidence checklist, and same-day destroy workflow.

Result: Two controlled AWS runs completed, and each environment was destroyed
after evidence collection. The July teardown recorded zero resources across
Terraform state and 13 AWS service checks.

## Claim Boundary

The July sample validates the SLI measurement path for one controlled run. It
does not demonstrate monthly SLO compliance, production throughput, or
failure-recovery performance. Scan and cleanup totals are operator-recorded;
the repository stores machine-readable k6 and Prometheus artifacts.
