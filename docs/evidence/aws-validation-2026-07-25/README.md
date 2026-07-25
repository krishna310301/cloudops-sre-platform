# Controlled AWS Validation - July 25, 2026

This directory is the sanitized evidence pack for run
`aws-v1.2.1-20260725T223042Z`. The fixed application point was release
`v1.2.0`, commit `c38d2db36ec4438cc3ec0c629abe36c8bb0e04c8`, deployed to EKS
`1.35` in `us-east-1`.

## Accepted Results

| Control | Result |
|---|---|
| HPA workload | 18,819 requests; 37,638 checks passed; 0 request failures; 0 dropped iterations |
| Autoscaling | CPU maximum `496%` against target `60%`; replicas `2 → 6 → 2` |
| Workload health | 0 pod restarts; three spaced stable baseline observations after scale-in |
| HPA latency | p50 `762 ms`; p95 `1,939 ms`; p99 `2,694 ms` |
| Independent SLI workload | 2,101 requests over 7 minutes; 2,101 checks passed; 0 failed; 0 dropped |
| Prometheus | 2 of 2 backend targets healthy; all required scoped rules healthy |
| Five-minute SLIs | availability `1.0000`; at or below 500 ms `1.0000`; eligible rate `4.9963` requests/second |
| Platform and runtime controls | 18 of 18 passed |
| Image scans | Backend and frontend: 0 findings at all reported severities |
| Teardown | 54 managed resources destroyed; Terraform state and 13 service-native checks reached 0 |

HPA and SLI traffic were intentionally separate. The HPA path uses a bounded,
CPU-heavy endpoint to produce a scaling signal; its latency is not a general API
performance result. The SLI path uses only read-only application routes after
the HPA returned to baseline.

## Findings And Decisions

1. The backend image declares a named `appuser`. Kubernetes could not prove that
   the name was non-root during admission of the migration Job. The chart now
   declares numeric UID, GID, and filesystem group `1000`, matching the image,
   and CI validates the rendered workload identities.
2. The CloudWatch Observability add-on initially attempted automatic language
   instrumentation on every service. Its injected init containers did not
   satisfy the namespace's restricted Pod Security policy. The supported add-on
   configuration now leaves automatic Application Signals monitoring disabled;
   the namespace policy was not weakened.
3. A database value streamed through standard input retained an output newline,
   changing the effective database name. Secret synchronization now validates
   string framing and uses `jq -j` before `--from-literal`.
4. Two of 59 HPA samples captured new replicas becoming ready during the
   2-to-4 and 4-to-6 transitions. The compiled evidence therefore reports pod
   unavailability and Deployment shortfall as observed. All 18,819 requests
   still succeeded and no pod restarted. This is scale-out convergence, not
   evidence of failure-mode resilience.
5. Local backend tests emit one Starlette/httpx deprecation warning. Tests pass,
   but dependency migration remains maintenance work.
6. The Resource Groups Tagging API retained four historical mappings after the
   corresponding native NAT gateway, subnet, and security-group inventories
   reached zero. Because `GetResources` includes previously tagged resources,
   the tag-index check is supplemental and inconclusive rather than a failed
   active-resource check.

## Artifact Map

- `hpa-context.json` binds the run to the application, cluster, images, k6
  identity, and workload hash.
- `hpa-k6-summary.json`, `hpa-timeline.json`, and
  `hpa-failures.jsonl` are the normalized compiler inputs.
- `hpa-evidence.json` is the strict compiled HPA verdict and source-hash ledger.
- `k6-load-test.js` is the exact HPA workload whose hash is recorded in context.
- `k6-sli-summary.json` and `sli-evidence.json` bind the independent workload to
  Prometheus target, rule, query, and SLI results.
- `runtime-controls.json` records access, workload, observability, logging, and
  image-scan checks without account or endpoint identifiers.
- `terraform-lifecycle.json` records aggregate plan, apply, and destroy state.
- `zero-resource-closure.json` records project-scoped service-native counts and
  the supplemental tag-index limitation.
- `findings.json` maps every validation gate to a retained artifact hash.
- `SHA256SUMS` provides a complete integrity ledger for the pack.

## Claim Boundary

This pack supports one controlled deployment, autoscaling exercise,
contemporaneous request-SLI measurement, runtime-control review, and same-day
teardown. It does not establish production capacity, a monthly SLO, TLS or
authentication readiness, RDS failover or restore behavior, node or
Availability Zone resilience, or multi-region operation.

Raw Terraform, AWS CLI, kubeconfig, and k6 iteration output remain outside the
repository because they can contain account, network, cluster, endpoint, or
credential-related data.
