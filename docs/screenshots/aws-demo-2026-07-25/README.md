# AWS SLI Evidence - July 25, 2026

This directory contains sanitized, machine-readable evidence from a short-lived
AWS EKS observability run in `us-east-1`.

## Accepted Result

| Field | Value |
|---|---|
| Application version | `d41780f5b2ed2bedccbf2a18e3063515f96ab8c0` |
| Kubernetes | EKS `1.35.6` |
| Observability capacity | Three `t3.small` workers |
| Traffic profile | `cloudops-read-only-sli-v1` |
| Configured workload | 7 minutes at 5 iterations/second |
| HTTP requests | 2,101 |
| Checks | 2,101 passed, 0 failed |
| Dropped iterations | 0 |
| Healthy Prometheus targets | 2 of 2 |
| Availability ratio | `1.0000` |
| Requests at or below 500 ms | `1.0000` |
| Eligible request rate | `5.0259` requests/second |
| ECR scan result | Backend 0 findings; frontend 0 findings (operator-recorded) |
| Cleanup result | Terraform state and all 13 AWS resource checks returned 0 (operator-recorded) |

## Evidence Files

- [k6-sli-summary.json](k6-sli-summary.json) records the executed k6 version,
  duration, rate, route weights, checks, request count, and dropped iterations.
- [sli-evidence.json](sli-evidence.json) records the application version,
  traffic-profile hashes, Prometheus version, target/rule health, exact query
  timestamp, PromQL, raw values, normalized SLIs, and limitations.
- [pre-remediation](pre-remediation/) retains the first pass that was rejected
  after image scanning exposed critical/high base-image findings.

The repository does not retain raw ECR scan or post-destroy AWS command output.
Those table entries and the related decision-trail statements are
operator-recorded rather than machine-verifiable from this directory.

Final artifact SHA-256:

```text
15427dfc8e546cc6f751d984a204779d2e90681f6f84706716841fc2248122e8  k6-sli-summary.json
988e66381e7624f1ad788c87356e90f97ffc3946da7bfbecd41506a3790bc27d  sli-evidence.json
```

## Decision Trail

1. Terraform created EKS 1.35, private RDS, ECR, one NAT gateway, and bounded
   demo resources from a reviewed creation-only plan.
2. EKS public API access was restricted to the operator's temporary `/32`; the
   reusable default disables public access.
3. The two-node app/CloudWatch deployment reached 65-66% memory, so a reviewed
   one-resource Terraform plan increased desired workers from two to three
   before Prometheus installation.
4. Prometheus discovered both backend targets and all three SLI rules as
   healthy before traffic began.
5. The first seven-minute run passed behavior checks, but its images were not
   accepted because ECR reported critical/high findings.
6. Backend and frontend runtime bases were refreshed and pinned by digest.
   Local AMD64 builds, 11 backend tests, Nginx validation, and ECR rescans
   passed; both final scans reported zero findings.
7. The replacement digests rolled out with zero container restarts. The same
   workload was rerun and the final evidence was collected at k6 completion.
8. The ALB and add-ons were removed before a reviewed 49-resource destroy.
   Independent AWS queries confirmed no project resources remained.

## Claim Boundary

This pack demonstrates a working, reproducible SLI evidence pipeline for one
controlled seven-minute run. It does not demonstrate:

- monthly or long-window SLO compliance;
- production traffic behavior or maximum throughput;
- resilience during dependency, node, zone, or network failure;
- isolation from unrelated eligible traffic in the same five-minute window.
