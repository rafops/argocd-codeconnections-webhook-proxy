# Argo CD Webhook Proxy for CodeConnections

Bridges GitHub webhook events to the EKS Argo CD Capability when using
AWS CodeConnections for repository access.

## Problem

When Argo CD Applications use CodeConnections repo URLs:

```
https://codeconnections.us-west-2.amazonaws.com/git-http/123456789012/us-west-2/conn-id/my-org/my-repo.git
```

GitHub sends webhook payloads with standard URLs:

```
https://github.com/my-org/my-repo.git
```

Argo CD can't match the incoming webhook to any Application, so the
push-based sync never fires and you're stuck waiting for the polling
interval (6 minutes on the managed capability).

## Solution

A lightweight Lambda (Function URL, no API Gateway) that:

1. Validates the inbound GitHub webhook signature
2. Rewrites all repository URLs in the payload to CodeConnections format
3. Forwards the modified payload to Argo CD's `/api/webhook` endpoint
4. Re-signs the payload with the Argo CD webhook secret

```
GitHub push → Lambda Function URL → Argo CD /api/webhook
                (URL rewrite)
```

## Setup

### 1. Deploy the infrastructure

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your values
terraform init
terraform apply
```

The output `function_url` is your GitHub webhook Payload URL.

### 2. Configure secrets

Generate shared secrets:

```bash
openssl rand -hex 32  # → use as github_webhook_secret in tfvars
openssl rand -hex 32  # → use as argocd_webhook_secret in tfvars
```

Store the Argo CD secret in the cluster:

```bash
kubectl patch secret argocd-secret -n argocd \
  --type merge \
  -p '{"stringData": {"webhook.github.secret": "<argocd_webhook_secret>"}}'
```

Re-apply Terraform after updating the secrets in `terraform.tfvars`.

### 3. Configure the GitHub webhook

In your GitHub organization (Settings → Webhooks) or individual repo:

| Field        | Value                                            |
|--------------|--------------------------------------------------|
| Payload URL  | The `function_url` output from Terraform         |
| Content type | `application/json`                               |
| Secret       | Same value as `github_webhook_secret`            |
| Events       | "Just the push event" (or add tag events)        |

### 4. Verify

Push a commit and check:

- **Lambda logs**: CloudWatch → `/aws/lambda/argocd-webhook-proxy`
- **Argo CD**: The Application should sync within seconds

## File structure

```
├── lambda/
│   └── handler.py              # Lambda function (pure stdlib, no deps)
├── terraform/
│   ├── main.tf                 # Lambda + Function URL + IAM
│   ├── variables.tf            # Input variables
│   ├── outputs.tf              # Function URL output
│   └── terraform.tfvars.example
└── README.md
```

## Notes

- The Lambda uses only Python stdlib — no external dependencies, no
  Lambda layer needed.
- Function URL authorization is `NONE` because GitHub can't sign
  requests with AWS IAM. Security comes from the HMAC shared secret.
- The proxy handles `ping`, `push`, and any other GitHub event type.
  Non-push events are forwarded as-is since Argo CD ignores what it
  doesn't understand.
- If you set the webhook at the **GitHub organization level**, a single
  Lambda handles all repos under that org — no per-repo config needed.
