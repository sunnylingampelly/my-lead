# The email service on ECS Fargate (ARM64), behind an internal load balancer that only the Lead Orbit VPC
# can reach. Image: build with email-service/Dockerfile and push to the ECR repository below.

resource "aws_ecr_repository" "service" {
  name                 = "${var.name}/service"
  image_tag_mutability = "MUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = {
    Name    = "${var.name}-service"
    Purpose = "Container images of the email service"
  }
}

resource "aws_ecr_lifecycle_policy" "service" {
  repository = aws_ecr_repository.service.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 20 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 20 }
      action       = { type = "expire" }
    }]
  })
}

resource "aws_cloudwatch_log_group" "service" {
  name              = "/ecs/${var.name}"
  retention_in_days = 30
}

resource "aws_ecs_cluster" "main" {
  count = local.vpc_count
  name  = "${var.name}-${var.environment}"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = {
    Name    = "${var.name}-${var.environment}"
    Purpose = "Runs the email service - API - producer and senders"
  }
}

locals {
  db_url = "jdbc:mariadb://${try(aws_db_instance.main[0].address, "")}:3306/leadorbit_mail?useBulkStmts=true&sslMode=verify-full&serverSslCert=/opt/rds/global-bundle.pem"

  service_env = {
    SPRING_PROFILES_ACTIVE   = "msk"
    AWS_REGION               = var.region
    AWS_ACCOUNT_ID           = data.aws_caller_identity.current.account_id
    MAIL_SES_MODE            = var.ses_mode
    MAIL_DB_URL              = local.db_url
    MAIL_DB_USER             = try(aws_db_instance.main[0].username, "")
    KAFKA_BOOTSTRAP          = local.kafka_bootstrap
    MAIL_KAFKA_REPLICATION   = "3"
    MAIL_S3_BUCKET           = aws_s3_bucket.recipients.bucket
    MAIL_SQS_JOBS_URL        = aws_sqs_queue.jobs.url
    MAIL_SQS_RETRY_URL       = aws_sqs_queue.retry.url
    MAIL_DEFAULT_TENANT_RATE = tostring(var.default_tenant_rate)
    MAIL_UNSUBSCRIBE_URL     = var.unsubscribe_url
    MAIL_POOL_MARKETING      = var.ses_managed_ip_pool ? aws_sesv2_dedicated_ip_pool.marketing[0].pool_name : ""
    MAIL_EVENTS_SNS_TOPIC    = var.enable_ses_events ? aws_sns_topic.ses_events[0].arn : ""
    JAVA_TOOL_OPTIONS        = "-XX:MaxRAMPercentage=75 -XX:+ExitOnOutOfMemoryError"
  }

  service_secrets = {
    MAIL_INTERNAL_TOKEN     = "internal_token"
    MAIL_UNSUBSCRIBE_SECRET = "unsubscribe_secret"
    MAIL_DB_PASSWORD        = "db_password"
    REDIS_URL               = "redis_url"
  }
}

resource "aws_ecs_task_definition" "service" {
  count                    = local.vpc_count
  family                   = "${var.name}-service"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.service_cpu
  memory                   = var.service_memory
  execution_role_arn       = aws_iam_role.service_execution.arn
  task_role_arn            = aws_iam_role.service_task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }

  container_definitions = jsonencode([{
    name         = "service"
    image        = "${aws_ecr_repository.service.repository_url}:${var.service_image_tag}"
    essential    = true
    portMappings = [{ containerPort = 8020, protocol = "tcp" }]
    environment  = [for k, v in local.service_env : { name = k, value = v }]
    secrets = [for k, v in local.service_secrets : {
      name      = k
      valueFrom = "${aws_secretsmanager_secret.service.arn}:${v}::"
    }]
    stopTimeout = 60
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.service.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "service"
      }
    }
  }])
}

resource "aws_lb" "service" {
  count              = local.vpc_count
  name               = "${var.name}-${var.environment}"
  internal           = true
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb[0].id]
  subnets            = aws_subnet.private[*].id
  idle_timeout       = 120

  tags = {
    Name    = "${var.name}-internal"
    Purpose = "Private entry point the Lead Orbit API calls - not reachable from the internet"
  }
}

resource "aws_lb_target_group" "service" {
  count                = local.vpc_count
  name                 = "${var.name}-${var.environment}"
  port                 = 8020
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = local.vpc_id
  deregistration_delay = 30

  health_check {
    path                = "/actuator/health"
    matcher             = "200"
    interval            = 15
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_listener" "service" {
  count             = local.vpc_count
  load_balancer_arn = aws_lb.service[0].arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.service[0].arn
  }
}

resource "aws_ecs_service" "service" {
  count                             = local.vpc_count
  name                              = "service"
  cluster                           = aws_ecs_cluster.main[0].id
  task_definition                   = aws_ecs_task_definition.service[0].arn
  desired_count                     = var.service_min_tasks
  launch_type                       = "FARGATE"
  health_check_grace_period_seconds = 120
  propagate_tags                    = "SERVICE"
  enable_execute_command            = false

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.service[0].id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.service[0].arn
    container_name   = "service"
    container_port   = 8020
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  lifecycle {
    ignore_changes = [desired_count] # autoscaling owns it
  }

  tags = {
    Name    = "${var.name}-service"
    Purpose = "Email service - tenants - domains - configuration sets - jobs API and SES senders"
  }

  depends_on = [aws_lb_listener.service]
}

resource "aws_appautoscaling_target" "service" {
  count              = local.vpc_count
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main[0].name}/${aws_ecs_service.service[0].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.service_min_tasks
  max_capacity       = var.service_max_tasks
}

resource "aws_appautoscaling_policy" "service_cpu" {
  count              = local.vpc_count
  name               = "${var.name}-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.service[0].service_namespace
  resource_id        = aws_appautoscaling_target.service[0].resource_id
  scalable_dimension = aws_appautoscaling_target.service[0].scalable_dimension

  target_tracking_scaling_policy_configuration {
    target_value       = 60
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}
