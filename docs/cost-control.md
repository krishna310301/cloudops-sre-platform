# Cost Control

This project is designed for a short AWS demo deployment. Keep the AWS environment running only long enough to capture screenshots and validate the platform.

## Expensive Resources To Destroy

- EKS cluster
- EC2 worker nodes
- RDS PostgreSQL
- NAT Gateway
- Application Load Balancer
- EBS volumes created by workloads

## Terraform Cost Guardrails

The Terraform defaults are designed for a short demo:

- One NAT Gateway only
- Two `t3.small` EKS worker nodes by default
- One `db.t4g.micro` RDS PostgreSQL instance
- No RDS Multi-AZ
- No RDS deletion protection
- No final snapshot on destroy
- Terraform-managed application, EKS, and Container Insights log retention set to 7 days
- Secrets Manager recovery window set to 0 days for immediate cleanup

Terraform state guardrail:

- The short demo can use local state because it is a single-operator, same-day run.
- For repeatable or team-style deployments, use the optional S3 backend documented in `docs/terraform-state.md`.
- If remote state is enabled, destroy CloudOps resources before deleting the state bucket.

Before any AWS apply, run:

```bash
terraform plan
```

Review the plan for these resources:

- `aws_eks_cluster`
- `aws_eks_node_group`
- `aws_db_instance`
- `aws_nat_gateway`
- `aws_eip`
- `aws_ecr_repository`
- `aws_secretsmanager_secret`
- `aws_cloudwatch_log_group`

Do not apply if you cannot destroy the environment the same day.

## CI Cost And Security Checks

GitHub Actions runs:

- `terraform fmt -check -recursive`
- `terraform validate`
- `python scripts/terraform_cost_guardrails.py`
- Checkov Terraform scan against `infra/`

The guardrail script fails CI if the short-lived demo profile drifts from the
documented limits, including RDS size, EKS node count, CloudWatch retention, NAT
Gateway count, RDS public exposure, RDS encryption, ECR lifecycle cleanup, and
Secrets Manager cleanup settings.

Manual image publishing also waits for both ECR scans and blocks deployment if
either image contains a critical or high finding.

Checkov treats these resource-level exceptions as accepted only for the
short-lived validation environment:

- RDS backups, final snapshots, deletion protection, and Multi-AZ are disabled
  intentionally so the same-day demo can be destroyed cleanly.
- The EKS private endpoint is always enabled. Public endpoint access is disabled
  by default and can be enabled only with a restricted CIDR allowlist.
- ECR repositories use AWS-managed encryption and remain force-deleteable for
  same-day cleanup; image tags are immutable.
- Public subnets and an internet-facing ALB are expected for the browser demo.

Any new Checkov finding outside these documented exceptions fails CI and must
be fixed or reviewed before another AWS run.

## Observability Capacity Override

Two `t3.small` workers are the app-only cost default. Before installing
kube-prometheus-stack, check `kubectl top nodes` and the Allocated resources
section of `kubectl describe nodes`.

The July 25 run observed 65-66% node memory usage after the app and CloudWatch
add-on were installed, so it used a reviewed Terraform plan to change only
`node_desired_size` from 2 to 3. Do not treat `node_max_size = 4` as automatic
capacity: the repository does not install Cluster Autoscaler.

## Add-On Cleanup

Before `terraform destroy`, uninstall the app and wait for AWS to confirm its
ALB is deleted. Keep the Load Balancer Controller running until that finalizer
work is complete.

```bash
helm uninstall cloudops -n cloudops
```

Then remove the remaining add-ons:

```bash
# Run this line only if Grafana was installed.
helm uninstall kube-prometheus-stack -n monitoring

helm uninstall metrics-server -n kube-system
helm uninstall aws-load-balancer-controller -n kube-system

aws eks delete-addon \
  --region "$(terraform -chdir=infra output -raw aws_region)" \
  --cluster-name "$(terraform -chdir=infra output -raw cluster_name)" \
  --addon-name amazon-cloudwatch-observability
```

Container Insights log groups are declared in Terraform so they inherit bounded
retention and are removed by `terraform destroy`.

## Cleanup Verification

After `terraform destroy`, confirm these are gone in the AWS console or CLI:

- EKS cluster
- RDS database
- EC2 instances
- Load balancers
- NAT gateways
- ECR images you no longer need
- Container Insights, EKS, and application log groups
- Secrets Manager secrets, including items scheduled for deletion
