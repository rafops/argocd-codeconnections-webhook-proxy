output "function_url" {
  description = "Lambda Function URL — use this as the GitHub webhook Payload URL"
  value       = aws_lambda_function_url.proxy.function_url
}

output "function_name" {
  description = "Lambda function name"
  value       = aws_lambda_function.proxy.function_name
}

output "function_arn" {
  description = "Lambda function ARN"
  value       = aws_lambda_function.proxy.arn
}

output "log_group" {
  description = "CloudWatch log group for debugging"
  value       = aws_cloudwatch_log_group.lambda.name
}
