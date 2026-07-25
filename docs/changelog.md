# Changelog

## v1.1.0 - SRE Evidence And Hardening

Release date: July 25, 2026

This update strengthens the project as an SRE/platform portfolio system by
turning the AWS demo baseline into a more operationally mature codebase.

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
- Docker Compose development stack and production-style Nginx/FastAPI/PostgreSQL stack
- Terraform AWS foundation for VPC, EKS, ECR, RDS PostgreSQL, IAM, Secrets Manager, CloudWatch, and security groups
- Helm chart for Kubernetes Deployments, Services, ALB Ingress, ConfigMap/Secret usage, probes, resource limits, and backend HPA
- GitHub Actions validation for backend tests, frontend build, Docker builds, Helm lint/render, and Terraform validation
- k6 HPA load-test script and `/demo/cpu` endpoint for controlled autoscaling validation
- AWS demo screenshot gallery covering ALB app access, EKS nodes, ECR images, Kubernetes resources, HPA scale-out, CloudWatch logs, Terraform apply, and Terraform destroy
- Optional Terraform S3 remote-state documentation and backend template

### Validated

- Local development stack
- Production-style local Docker stack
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
