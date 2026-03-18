variable "argocd_webhook_url" {
  description = "Full Argo CD webhook URL, e.g. https://abc123.eks-capabilities.us-west-2.amazonaws.com/api/webhook"
  type        = string
}

variable "codeconnections_prefix" {
  description = "CodeConnections URL prefix without trailing slash, e.g. https://codeconnections.us-east-1.amazonaws.com/git-http/123456789012/us-east-1/abcd-1234-efgh"
  type        = string
}

variable "github_webhook_secret" {
  description = "Shared secret for validating inbound GitHub webhook signatures. Set to empty string to skip validation (not recommended)."
  type        = string
  sensitive   = true
  default     = ""
}

variable "argocd_webhook_secret" {
  description = "Shared secret for signing forwarded payloads to Argo CD (must match webhook.github.secret in argocd-secret). Set to empty string to skip."
  type        = string
  sensitive   = true
  default     = ""
}

variable "function_name" {
  description = "Name for the Lambda function"
  type        = string
  default     = "argocd-webhook-proxy"
}

variable "log_level" {
  description = "Lambda log level (DEBUG, INFO, WARNING, ERROR)"
  type        = string
  default     = "INFO"
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days"
  type        = number
  default     = 14
}

variable "tags" {
  description = "Tags to apply to all resources"
  type        = map(string)
  default     = {}
}
