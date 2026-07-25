# Screenshots

Store sanitized screenshots from short-lived AWS deployments here. Each image
should document one validation point or operating decision.

Recommended folder pattern:

```text
docs/screenshots/aws-demo-YYYY-MM-DD/
```

Available galleries:

- [AWS demo screenshots - June 6, 2026](aws-demo-2026-06-06/)

Suggested file names are documented in:

```text
docs/demo-validation-checklist.md
```

Before committing screenshots:

- Crop or blur AWS account IDs, personal data, secrets, private endpoint details, and unnecessary browser chrome
- Review machine-readable evidence files for private endpoints or identifiers
- Keep each image focused on one validation point
- Preserve enough terminal or console context to identify the validation step
- Avoid screenshots that show credentials, environment variables, database passwords, or full secret values

Recommended evidence order:

1. Live dashboard on ALB URL
2. EKS cluster and nodes
3. Kubernetes pods, services, ingress, and HPA
4. HPA scale-out during k6 load
5. GitHub Actions successful workflow
6. CloudWatch logs or Terraform destroy confirmation
