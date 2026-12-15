# ---- The email service (ECS task role) ----------------------------------------------------------
data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "service_task" {
  name               = "${var.name}-service-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

data "aws_iam_policy_document" "service_task" {
  # SES v2: tenants, identities, configuration sets, reputation, sending. Tenant and identity ARNs are
  # created at run time per organization, so the resource is the account's SES.
  statement {
    sid       = "Ses"
    actions   = ["ses:*"]
    resources = ["*"]
  }

  statement {
    sid       = "RecipientFiles"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.recipients.arn}/recipients/*"]
  }

  statement {
    sid       = "JobEvents"
    actions   = ["sqs:SendMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.jobs.arn]
  }

  statement {
    sid = "Retries"
    actions = ["sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:DeleteMessageBatch",
    "sqs:ChangeMessageVisibility", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.retry.arn]
  }

  # Kafka permissions only once MSK exists (enable_vpc_stack)
  dynamic "statement" {
    for_each = local.vpc ? {
      KafkaCluster = { actions = ["kafka-cluster:Connect", "kafka-cluster:DescribeCluster"], resources = [try(aws_msk_cluster.main[0].arn, "")] }
      KafkaTopics = { actions = ["kafka-cluster:CreateTopic", "kafka-cluster:DescribeTopic", "kafka-cluster:AlterTopic",
        "kafka-cluster:DescribeTopicDynamicConfiguration", "kafka-cluster:WriteData", "kafka-cluster:WriteDataIdempotently",
      "kafka-cluster:ReadData"], resources = [local.kafka_topics_arn] }
      KafkaGroups = { actions = ["kafka-cluster:AlterGroup", "kafka-cluster:DescribeGroup"], resources = [local.kafka_groups_arn] }
    } : {}
    content {
      sid       = statement.key
      actions   = statement.value.actions
      resources = statement.value.resources
    }
  }
}

resource "aws_iam_role_policy" "service_task" {
  name   = "email-service"
  role   = aws_iam_role.service_task.id
  policy = data.aws_iam_policy_document.service_task.json
}

# ---- ECS execution role (pull the image, write logs, read the secret) -----------------------------
resource "aws_iam_role" "service_execution" {
  name               = "${var.name}-service-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy_attachment" "service_execution" {
  role       = aws_iam_role.service_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "service_execution_secret" {
  name = "read-service-secret"
  role = aws_iam_role.service_execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue"]
      Resource = [aws_secretsmanager_secret.service.arn]
    }]
  })
}

# ---- The splitter Lambda --------------------------------------------------------------------------
data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "splitter" {
  name               = "${var.name}-splitter"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "splitter_vpc" {
  role       = aws_iam_role.splitter.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

data "aws_iam_policy_document" "splitter" {
  statement {
    sid       = "ReadRecipientFiles"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.recipients.arn}/recipients/*"]
  }

  statement {
    sid       = "JobQueue"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility", "sqs:SendMessage"]
    resources = [aws_sqs_queue.jobs.arn]
  }

  # Kafka permissions only once MSK exists (enable_vpc_stack)
  dynamic "statement" {
    for_each = local.vpc ? {
      KafkaCluster = { actions = ["kafka-cluster:Connect", "kafka-cluster:DescribeCluster"], resources = [try(aws_msk_cluster.main[0].arn, "")] }
      KafkaWrite   = { actions = ["kafka-cluster:DescribeTopic", "kafka-cluster:WriteData", "kafka-cluster:WriteDataIdempotently"], resources = [local.kafka_topics_arn] }
    } : {}
    content {
      sid       = statement.key
      actions   = statement.value.actions
      resources = statement.value.resources
    }
  }
}

resource "aws_iam_role_policy" "splitter" {
  name   = "splitter"
  role   = aws_iam_role.splitter.id
  policy = data.aws_iam_policy_document.splitter.json
}
