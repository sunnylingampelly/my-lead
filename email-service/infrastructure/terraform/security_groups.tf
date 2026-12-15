# Who may talk to whom (only with enable_vpc_stack):
#   Lead Orbit API (peer VPC) -> internal ALB :80 -> service tasks :8020
#   service tasks, Lambda      -> MSK :9098 (IAM)
#   service tasks              -> Redis :6379, MariaDB :3306
#   service tasks, Lambda      -> internet via NAT (SES, SQS, STS, Secrets Manager, ECR, logs)

locals {
  api_callers = local.vpc ? concat(local.peering ? [var.peer_vpc_cidr] : [], var.service_allowed_cidrs) : []
  vpc_id      = try(aws_vpc.main[0].id, null)
  vpc_count   = local.vpc ? 1 : 0
}

resource "aws_security_group" "alb" {
  count       = local.vpc_count
  name        = "${var.name}-alb"
  description = "Internal load balancer in front of the email service"
  vpc_id      = local.vpc_id
  tags        = { Name = "${var.name}-alb" }
}

resource "aws_vpc_security_group_ingress_rule" "alb_from_callers" {
  for_each          = toset(local.api_callers)
  security_group_id = aws_security_group.alb[0].id
  cidr_ipv4         = each.value
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  description       = "Lead Orbit API"
}

resource "aws_vpc_security_group_egress_rule" "alb_to_service" {
  count                        = local.vpc_count
  security_group_id            = aws_security_group.alb[0].id
  referenced_security_group_id = aws_security_group.service[0].id
  ip_protocol                  = "tcp"
  from_port                    = 8020
  to_port                      = 8020
}

resource "aws_security_group" "service" {
  count       = local.vpc_count
  name        = "${var.name}-service"
  description = "Email service tasks"
  vpc_id      = local.vpc_id
  tags        = { Name = "${var.name}-service" }
}

resource "aws_vpc_security_group_ingress_rule" "service_from_alb" {
  count                        = local.vpc_count
  security_group_id            = aws_security_group.service[0].id
  referenced_security_group_id = aws_security_group.alb[0].id
  ip_protocol                  = "tcp"
  from_port                    = 8020
  to_port                      = 8020
}

resource "aws_vpc_security_group_egress_rule" "service_all" {
  count             = local.vpc_count
  security_group_id = aws_security_group.service[0].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_security_group" "lambda" {
  count       = local.vpc_count
  name        = "${var.name}-splitter"
  description = "Splitter Lambda"
  vpc_id      = local.vpc_id
  tags        = { Name = "${var.name}-splitter" }
}

resource "aws_vpc_security_group_egress_rule" "lambda_all" {
  count             = local.vpc_count
  security_group_id = aws_security_group.lambda[0].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_security_group" "kafka" {
  count       = local.vpc_count
  name        = "${var.name}-kafka"
  description = "MSK brokers"
  vpc_id      = local.vpc_id
  tags        = { Name = "${var.name}-kafka" }
}

resource "aws_vpc_security_group_ingress_rule" "kafka_from" {
  for_each = local.vpc ? {
    service = aws_security_group.service[0].id
    lambda  = aws_security_group.lambda[0].id
  } : {}
  security_group_id            = aws_security_group.kafka[0].id
  referenced_security_group_id = each.value
  ip_protocol                  = "tcp"
  from_port                    = 9098
  to_port                      = 9098
  description                  = "IAM auth from ${each.key}"
}

resource "aws_security_group" "redis" {
  count       = local.vpc_count
  name        = "${var.name}-redis"
  description = "ElastiCache"
  vpc_id      = local.vpc_id
  tags        = { Name = "${var.name}-redis" }
}

resource "aws_vpc_security_group_ingress_rule" "redis_from_service" {
  count                        = local.vpc_count
  security_group_id            = aws_security_group.redis[0].id
  referenced_security_group_id = aws_security_group.service[0].id
  ip_protocol                  = "tcp"
  from_port                    = 6379
  to_port                      = 6379
}

resource "aws_security_group" "db" {
  count       = local.vpc_count
  name        = "${var.name}-db"
  description = "RDS MariaDB"
  vpc_id      = local.vpc_id
  tags        = { Name = "${var.name}-db" }
}

resource "aws_vpc_security_group_ingress_rule" "db_from_service" {
  count                        = local.vpc_count
  security_group_id            = aws_security_group.db[0].id
  referenced_security_group_id = aws_security_group.service[0].id
  ip_protocol                  = "tcp"
  from_port                    = 3306
  to_port                      = 3306
}
