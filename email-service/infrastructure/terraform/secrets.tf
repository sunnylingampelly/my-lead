# Generated secrets, kept in one Secrets Manager secret (JSON). ECS injects them into the service at start;
# the Lead Orbit API needs internal_token (to call the service) and unsubscribe_secret (to verify
# unsubscribe links): read them from this secret, never copy them into code or chat.
#
# Note: generated values also sit in the Terraform state, so the state bucket must be private and encrypted.

resource "random_password" "internal_token" {
  length  = 48
  special = false
}

resource "random_password" "unsubscribe_secret" {
  length  = 48
  special = false
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "random_password" "redis" {
  length  = 48
  special = false
}

resource "aws_secretsmanager_secret" "service" {
  name                    = "${var.name}/${var.environment}/service"
  description             = "Lead Orbit email service: internal token, unsubscribe secret, database and Redis"
  recovery_window_in_days = 7

  tags = {
    Name    = "${var.name}-service-secrets"
    Purpose = "Generated secrets for the email service and the Lead Orbit API"
  }
}

resource "aws_secretsmanager_secret_version" "service" {
  secret_id = aws_secretsmanager_secret.service.id
  secret_string = jsonencode({
    internal_token     = random_password.internal_token.result
    unsubscribe_secret = random_password.unsubscribe_secret.result
    db_password        = random_password.db.result
    redis_url          = local.vpc ? "rediss://:${random_password.redis.result}@${try(aws_elasticache_replication_group.main[0].primary_endpoint_address, "")}:6379/0" : ""
  })
}
