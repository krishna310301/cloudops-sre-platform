# Deployment

## Current Status

Local validation covers:

- Development Docker Compose on `http://localhost:5173`
- Nginx-backed Docker Compose on `http://localhost:8080`
- Backend API smoke tests
- Frontend production build
- Terraform formatting and validation

## Database Migrations

Backend schema changes are versioned with Alembic under:

```text
backend/alembic
```

Local Docker Compose runs migrations automatically before Uvicorn starts:

```text
alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000
```

For local backend development outside Docker, run from `backend/`:

```bash
alembic upgrade head
```

For EKS/RDS deployments, the Helm chart creates a pre-install/pre-upgrade migration Job. The Job uses the backend image and the same `DATABASE_URL` Kubernetes Secret as the API deployment, so migrations run before new backend pods roll out.

The AWS deployment flow syncs the database URL from Secrets Manager into the Kubernetes Secret before `helm upgrade --install`, which keeps the migration Job on the same credential path as the application.

For controller-managed secret sync, the chart can render an optional External
Secrets Operator resource. The backend continues to read the same Kubernetes
Secret while the controller takes over the AWS Secrets Manager sync. See:

```text
docs/external-secrets.md
```

## Terraform Validation Only

Run these commands from the repository root:

```bash
terraform -chdir=infra init -backend=false
terraform -chdir=infra fmt -recursive
terraform -chdir=infra validate
```

Expected validation output:

```text
Success! The configuration is valid.
```

Do not run `terraform apply` until the AWS deployment checklist is complete.

## Terraform State Mode

The repository defaults to local Terraform state for the same-day AWS demo workflow. State files are ignored by git and should never be committed.

For a team-style or longer-lived deployment, use the optional S3 backend template:

```text
infra/backend.tf.example
```

Remote state setup and cleanup notes are documented in:

```text
docs/terraform-state.md
```

## Planned AWS Deployment Flow

1. Confirm AWS CLI credentials and target AWS account.
2. Review `infra/terraform.tfvars.example`.
3. Copy it to `infra/terraform.tfvars`.
4. Run `terraform plan`.
5. Review estimated resources and cost.
6. Run `terraform apply` only when ready to create the short-lived demo.
7. Build and push backend/frontend images to ECR.
8. Deploy application Helm chart to EKS.
9. Capture demo screenshots.
10. Run `terraform destroy` the same day.

## GitHub Actions

CI/CD workflow details are documented in:

```text
docs/ci-cd.md
```

Automatic validation does not deploy to AWS. ECR push and EKS deployment require a manual workflow dispatch with `deploy_to_aws=true`.

Manual deployment uses a unique explicit image tag for both backend and
frontend images. If no tag is provided, the commit SHA is used. ECR rejects tag
replacement, so rerunning a publish with an existing tag fails. The Helm
deployment job requires a self-hosted Linux runner labeled `cloudops-deploy`
with VPC access to the private EKS endpoint. Release promotion and rollback
notes are documented in:

```text
docs/ci-cd.md
```

## EKS Add-Ons

Before deploying the app chart to EKS, install and verify:

- AWS Load Balancer Controller
- Metrics Server
- Amazon CloudWatch Observability add-on
- Optional kube-prometheus-stack for Grafana dashboards

Commands are documented in:

```text
docs/aws-addons.md
```

## Helm Validation Only

The chart lives at:

```text
charts/cloudops-sre-platform
```

Validate the chart without a Kubernetes cluster:

```bash
docker run --rm \
  -v "$PWD:/workspace" \
  -w /workspace \
  alpine/helm:3.15.4 lint charts/cloudops-sre-platform
```

Expected output:

```text
1 chart(s) linted, 0 chart(s) failed
```

Render the AWS-style manifests locally:

```bash
docker run --rm \
  -v "$PWD:/workspace" \
  -w /workspace \
  alpine/helm:3.15.4 template cloudops charts/cloudops-sre-platform \
  -f charts/cloudops-sre-platform/values-aws-example.yaml \
  --namespace cloudops
```

Expected manifest kinds include:

- `ServiceAccount`
- `ConfigMap`
- `Service`
- `Deployment`
- migration `Job`
- `HorizontalPodAutoscaler`
- `PodDisruptionBudget`
- `NetworkPolicy` when enabled by environment values
- `Ingress`
- Helm test `Pod`

CI also validates the rendered AWS-style manifests with kubeconform in strict
mode before any manual deployment can run.

Do not run `helm upgrade --install` until EKS, ECR images, database secret, and AWS Load Balancer Controller are ready.
