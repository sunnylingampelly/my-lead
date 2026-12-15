output "email_service_url" {
  description = "Base URL the Lead Orbit API calls (EMAIL_SERVICE_URL in the Lead Orbit .env.production)"
  value       = local.vpc ? "http://${aws_lb.service[0].dns_name}" : null
}

output "service_secret_arn" {
  description = "Secret with internal_token (EMAIL_SERVICE_TOKEN for Lead Orbit) and unsubscribe_secret"
  value       = aws_secretsmanager_secret.service.arn
}

output "ecr_repository_url" {
  description = "Push the service image here"
  value       = aws_ecr_repository.service.repository_url
}

output "recipients_bucket" {
  value = aws_s3_bucket.recipients.bucket
}

output "jobs_queue_url" {
  value = aws_sqs_queue.jobs.url
}

output "retry_queue_url" {
  value = aws_sqs_queue.retry.url
}

output "kafka_bootstrap_iam" {
  value = local.kafka_bootstrap
}

output "database_endpoint" {
  value = local.vpc ? aws_db_instance.main[0].address : null
}

output "splitter_function" {
  value = aws_lambda_function.splitter.function_name
}

output "ecs_cluster" {
  value = local.vpc ? aws_ecs_cluster.main[0].name : null
}

output "ses_events_queue_url" {
  description = "Analytics phase (when enable_ses_events is on)"
  value       = var.enable_ses_events ? aws_sqs_queue.ses_events[0].url : null
}

output "vpc_peering_id" {
  value = local.peering ? aws_vpc_peering_connection.leadorbit[0].id : null
}

output "dead_letters_queue_url" {
  value = aws_sqs_queue.dead_letters.url
}

output "ses_events_topic_arn" {
  description = "Set as MAIL_EVENTS_SNS_TOPIC on the service (analytics phase)"
  value       = var.enable_ses_events ? aws_sns_topic.ses_events[0].arn : null
}

output "alarms_topic_arn" {
  value = aws_sns_topic.alarms.arn
}
