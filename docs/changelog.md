# Changelog

## v1.2.1 - Controlled AWS Validation

Release date: July 25, 2026

### Added

- Sanitized, machine-readable evidence for one controlled EKS HPA run, one
  independent read-only SLI run, runtime controls, Terraform lifecycle, and
  service-native zero-resource closure
- A rendered-manifest CI contract for numeric non-root identities,
  `RuntimeDefault` seccomp, read-only filesystems, blocked privilege
  escalation, and dropped Linux capabilities

### Changed

- Backend workloads now declare UID, GID, and filesystem group `1000`, matching
  the image account and allowing the migration Job to satisfy restricted Pod
  Security admission
- CloudWatch Observability installation keeps automatic Application Signals
  mutation disabled for the restricted application namespace
- Database-secret synchronization validates string framing and emits no output
  newline before creating the Kubernetes Secret

### Validated

- 18 backend tests, 34 evidence/recovery and manifest-contract tests, 3
  frontend tests, and the production frontend build
- HPA scale-out from 2 to 6 replicas and stable return to 2 under 18,819
  requests, with 0 failed requests, 0 dropped iterations, and 0 pod restarts
- A separate seven-minute SLI run with 2,101 checks passed, 0 failed, 0
  dropped iterations, 2 of 2 Prometheus targets healthy, and scoped
  availability and 500 ms latency ratios of `1.0000`
- Public write blocking, hidden public metrics, liveness/readiness, read-only
  mode, security contexts, disruption budgets, NetworkPolicies, CloudWatch
  streams, and zero-finding ECR scans for both deployed images

### Boundaries

- The HPA workload uses an intentionally CPU-heavy demo route; its latency is
  not a general API performance benchmark
- Two 15-second samples captured new pods becoming ready during scale-out.
  Requests remained successful, but the run does not prove resilience to pod,
  node, Availability Zone, network, or managed-database failure
- The SLI values are contemporaneous five-minute measurements, not
  long-window SLO compliance

## v1.2.0 - Reliability Control Plane

Release date: July 25, 2026

### Added

- Read-only runtime mode across mutation endpoints, Helm configuration, Compose,
  and frontend controls
- Separate process liveness and database-aware readiness endpoints
- Scoped Prometheus query client and `/sli` API for measured five-minute
  availability, latency, and eligible request rate
- Fast and slow multi-window availability burn-rate alerts with executable
  Prometheus behavior tests and an operator runbook
- Reproducible local PostgreSQL outage drill with machine-readable recovery
  evidence and an explicit managed-service claim boundary
- Ingress CIDR allowlisting for the AWS values profile
- Non-root, read-only workload security contexts, frontend/backend disruption
  budgets, and environment-scoped NetworkPolicies

### Changed

- Checkov is now blocking; the pinned scan records 101 passed, 0 failed, and 31
  resource-level accepted exceptions
- Public subnets no longer auto-assign public IPs, the VPC default security
  group is default-deny, RDS unrestricted egress was removed, and automatic
  minor upgrades are enabled
- CI workflows run for every pull request so required checks cannot remain
  pending on documentation-only changes
- The dashboard separates measured request SLIs from catalog status-derived
  operational proxies

### Validated

- 18 backend tests, 9 evidence/recovery script tests, and 3 frontend
  behavior tests
- Helm lint/render, observability and NetworkPolicy contracts, and Prometheus
  rule tests
- Terraform formatting, clean isolated validation, cost/security guardrails,
  and blocking Checkov scan
- Local database failure with liveness `200`, readiness `503`, and recovery to
  readiness `200`

### Boundaries

- The recovery evidence covers local PostgreSQL reconnection, not EKS or RDS
  recovery
- Multi-window rules are implemented, but the repository does not claim
  long-window SLO compliance without retained representative traffic

## v1.1.0 - SRE Evidence And Hardening

Release date: July 25, 2026

This release adds request-level SLI evidence, deployment safety controls, and
documented validation boundaries to the AWS baseline.

### Added

- Prometheus request counters, request-duration histograms, and application
  information with bounded route-template labels
- Separate `/summary` JSON dashboard endpoint and cluster-local `/metrics`
  Prometheus endpoint, with public `/api/metrics` blocked by Nginx
- Optional Helm ServiceMonitor and PrometheusRule resources for five-minute
  request availability and latency SLIs
- Read-only k6 SLI traffic profile, sanitized k6 run record, and Prometheus
  evidence collector with timing, environment, version, scope, rule/target
  health, raw query values, and artifact hashes
- Structured JSON backend logging with `X-Request-ID` request correlation,
  request latency/status fields, and service/incident/deployment event context
- Alembic migration scaffolding, initial schema migration, Docker Compose
  migration startup, and a Helm pre-install/pre-upgrade migration Job
- Kubernetes manifest validation in CI with Helm render plus kubeconform
- Terraform cost/security guardrail checks and advisory Checkov scans in CI
- SLO and error budget metrics in the API and frontend Metrics view
- Frontend loading, retry, failed-refresh, and pending-action states
- RDS connectivity and secret rotation runbook for AWS demo operations

### Validated

- Backend API tests, including Prometheus content, counter, histogram, and label
  cardinality checks
- Frontend production build
- Helm lint and render for AWS values
- Helm base/observability boundary checks, Prometheus recording-rule unit tests,
  and CRD-aware manifest validation in CI
- SLI evidence collector behavior and k6 script syntax in CI
- Workflow YAML parsing
- Terraform formatting and cost/security guardrail script
- Seven-minute AWS SLI run with 2,101 passed checks, two healthy backend
  targets, and zero dropped iterations
- Runtime image remediation followed by backend and frontend scans that
  recorded zero findings
- Same-day teardown followed by 13 AWS service checks that recorded no project
  resources

### Notes

- Dashboard SLO and error-budget values remain status-based demo proxies;
  request-based SLIs currently live in Prometheus rather than the React UI
- Five-minute Prometheus recording rules are operational indicators, not
  evidence of long-window SLO compliance
- The July 25 evidence validates one controlled five-minute SLI window; it does
  not establish a monthly objective or production capacity
- Scan and cleanup totals are operator-recorded because the repository retains
  the k6 and Prometheus JSON, not raw AWS command output
- External Secrets/IRSA, long-window burn-rate alerts, and controlled
  failure-recovery evidence remain follow-up work

## v1.0.0 - AWS Demo Baseline

Release date: June 8, 2026

This release marks the CloudOps SRE Platform baseline after the short-lived AWS deployment and same-day teardown.

### Added

- React frontend and FastAPI backend for service health, incidents, timelines, deployments, MTTR, and reliability metrics
- PostgreSQL schema and seeded local demo data
- Docker Compose development stack and Nginx/FastAPI/PostgreSQL release stack
- Terraform AWS foundation for VPC, EKS, ECR, RDS PostgreSQL, IAM, Secrets Manager, CloudWatch, and security groups
- Helm chart for Kubernetes Deployments, Services, ALB Ingress, ConfigMap/Secret usage, probes, resource limits, and backend HPA
- GitHub Actions validation for backend tests, frontend build, Docker builds, Helm lint/render, and Terraform validation
- k6 HPA load-test script and `/demo/cpu` endpoint for controlled autoscaling validation
- AWS demo screenshot gallery covering ALB app access, EKS nodes, ECR images, Kubernetes resources, HPA scale-out, CloudWatch logs, Terraform apply, and Terraform destroy
- Optional Terraform S3 remote-state documentation and backend template

### Validated

- Local development stack
- Nginx-backed local Docker stack
- Backend unit tests
- Frontend production build
- Terraform formatting and validation
- Helm chart lint/render workflow
- Short-lived AWS deployment on Amazon EKS
- HPA scale-out under k6 load
- Same-day AWS cleanup and cost-bearing resource verification

### Notes

- Prometheus/Grafana remains an optional observability add-on path, documented separately from the completed AWS demo baseline.
- The AWS deployment is intended for short demo runs, not always-on hosting.
