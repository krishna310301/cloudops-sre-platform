# AWS Validation Records

Use one `run_id` across every v1.2.1 artifact. Raw command output stays in the
private run directory. Only the normalized records described here may be
copied into the repository after a secret and identifier review.

Copy the examples in `docs/evidence/templates/` into the private run directory
before provisioning. Replace every `pending` status during the run. A final
record may use only `passed`, `failed`, or `inconclusive`; never convert a
missing observation into a pass.

## Runtime Controls

Record the observed status or value for each required control:

- all EKS nodes and required add-ons are ready
- backend and frontend rollouts complete, and the Helm test succeeds with
  NetworkPolicies enabled
- public mutation returns `403`
- public `/api/metrics` returns `404`
- backend `/live` and `/ready` return `200`
- read-only mode reports writes disabled
- containers are non-root, read-only, without privilege escalation, and with
  all capabilities dropped
- backend and frontend PodDisruptionBudgets exist
- ALB source range matches the private operator `/32`
- both image scans satisfy the severity gate and both application log streams
  are present

The public record states only whether the configured range matched the private
expected value. It must not contain the IP, ALB hostname, database endpoint, or
Kubernetes Secret data.

## Terraform Lifecycle

Keep the binary plan, `terraform show -json`, apply output, state, and destroy
output private. Record only timestamps, aggregate action counts, and aggregate
state-resource counts in the sanitized lifecycle record.

Before apply, derive plan action counts from the private plan JSON:

```bash
terraform -chdir=infra show -json "$PRIVATE_PLAN" |
  jq '
    [.resource_changes[].change.actions | join(",")]
    | group_by(.)
    | map({(.[0]): length})
    | add
  '
```

After apply and after destroy, record the count returned by:

```bash
terraform -chdir=infra state list | wc -l
```

The final state count must be zero. A successful Terraform command alone does
not confirm closure.

## Zero-Resource Closure

After destroy, record zero counts for the Terraform state and the scoped AWS
checks in the closure template. Query EKS clusters, RDS instances, NAT
gateways, load balancers, EC2 instances, ECR repositories, Secrets Manager
secrets, project log groups, VPCs, subnets, security groups, and IAM roles with
their service-native APIs. Keep raw AWS output private; the public record
contains the command family, region, checked time, and integer count only.

If a query fails, mark that check `inconclusive`. Do not record zero.

The Resource Groups Tagging API `GetResources` call is supplemental, not an
active-resource inventory: [AWS defines the operation](https://docs.aws.amazon.com/resourcegroupstagging/latest/APIReference/API_GetResources.html)
as returning tagged or previously tagged resources. Retain a non-zero
post-destroy tag-index count as
`inconclusive` and validate every reported resource type through its
service-native API. Do not relabel historical mappings as active resources or
force the supplemental count to zero.

## Findings

The findings report is the control ledger for the run. Include every platform,
access/runtime, HPA, SLI, and teardown gate from
`docs/aws-validation-v1.2.1-spec.md`. Each control has one status:

- `passed`: the expected condition is supported by a retained artifact
- `failed`: the observed condition contradicted the expectation
- `inconclusive`: the observation was absent, incomplete, or the check failed

Link findings only to repository-relative sanitized artifact paths and their
SHA-256 values. The summary counts must equal the control entries. Keep failed
and inconclusive controls in the report.
