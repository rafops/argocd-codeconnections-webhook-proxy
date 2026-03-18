terraform {
  required_version = ">= 1.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.0"
    }
  }
}

# -----------------------------------------------------------------------------
# Data sources
# -----------------------------------------------------------------------------

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

# -----------------------------------------------------------------------------
# Package the Lambda
# -----------------------------------------------------------------------------

data "archive_file" "lambda" {
  type        = "zip"
  source_file = "${path.module}/../lambda/handler.py"
  output_path = "${path.module}/.build/lambda.zip"
}

# -----------------------------------------------------------------------------
# IAM role for Lambda
# -----------------------------------------------------------------------------

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${var.function_name}-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
  tags               = var.tags
}

resource "aws_iam_role_policy_attachment" "lambda_basic" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# -----------------------------------------------------------------------------
# Lambda function
# -----------------------------------------------------------------------------

resource "aws_lambda_function" "proxy" {
  function_name    = var.function_name
  description      = "Proxies GitHub webhooks to Argo CD, rewriting repo URLs to CodeConnections format"
  handler          = "handler.handler"
  runtime          = "python3.12"
  timeout          = 15
  memory_size      = 128
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  role             = aws_iam_role.lambda.arn
  tags             = var.tags

  environment {
    variables = {
      ARGOCD_WEBHOOK_URL    = var.argocd_webhook_url
      CODECONNECTIONS_PREFIX = var.codeconnections_prefix
      GITHUB_WEBHOOK_SECRET = var.github_webhook_secret
      ARGOCD_WEBHOOK_SECRET = var.argocd_webhook_secret
      LOG_LEVEL             = var.log_level
    }
  }
}

# -----------------------------------------------------------------------------
# Lambda Function URL (replaces API Gateway)
# -----------------------------------------------------------------------------

resource "aws_lambda_function_url" "proxy" {
  function_name      = aws_lambda_function.proxy.function_name
  authorization_type = "NONE" # GitHub cannot send AWS IAM signatures

  cors {
    allow_origins = ["*"]
    allow_methods = ["POST"]
    allow_headers = [
      "content-type",
      "x-github-event",
      "x-github-delivery",
      "x-hub-signature-256",
    ]
  }
}

# -----------------------------------------------------------------------------
# CloudWatch log group (explicit so we control retention)
# -----------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${aws_lambda_function.proxy.function_name}"
  retention_in_days = var.log_retention_days
  tags              = var.tags
}
