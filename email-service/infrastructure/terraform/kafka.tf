# Amazon MSK with IAM authentication (no passwords): the service and the Lambda sign in with their roles.
# Topics (mail.send, mail.send.transactional, mail.job-events, mail.send.dlt) are created by the service
# at start-up with the partition counts it is configured for.

resource "aws_msk_configuration" "main" {
  count          = local.vpc_count
  name           = "${var.name}-${var.environment}"
  kafka_versions = [var.kafka_version]

  server_properties = <<-PROPS
    auto.create.topics.enable=false
    default.replication.factor=3
    min.insync.replicas=2
    num.partitions=6
    log.retention.hours=168
    unclean.leader.election.enable=false
  PROPS

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "kafka" {
  count             = local.vpc_count
  name              = "/aws/msk/${var.name}"
  retention_in_days = 14
}

resource "aws_msk_cluster" "main" {
  count                  = local.vpc_count
  cluster_name           = "${var.name}-${var.environment}"
  kafka_version          = var.kafka_version
  number_of_broker_nodes = var.kafka_broker_count

  broker_node_group_info {
    instance_type   = var.kafka_instance_type
    client_subnets  = aws_subnet.private[*].id
    security_groups = [aws_security_group.kafka[0].id]
    storage_info {
      ebs_storage_info {
        volume_size = var.kafka_volume_gb
      }
    }
  }

  client_authentication {
    sasl {
      iam = true
    }
  }

  encryption_info {
    encryption_in_transit {
      client_broker = "TLS"
      in_cluster    = true
    }
  }

  configuration_info {
    arn      = aws_msk_configuration.main[0].arn
    revision = aws_msk_configuration.main[0].latest_revision
  }

  logging_info {
    broker_logs {
      cloudwatch_logs {
        enabled   = true
        log_group = aws_cloudwatch_log_group.kafka[0].name
      }
    }
  }

  tags = {
    Name    = "${var.name}-kafka"
    Purpose = "One record per email to send - mail.send topics - and splitter progress - mail.job-events"
  }
}

locals {
  # MSK created here, or an outside Kafka given in var.kafka_bootstrap (enable_vpc_stack = false)
  kafka_bootstrap = local.vpc ? try(aws_msk_cluster.main[0].bootstrap_brokers_sasl_iam, "") : var.kafka_bootstrap
  kafka_security  = local.vpc ? "MSK_IAM" : var.kafka_security
  kafka_ready     = local.kafka_bootstrap != ""

  # arn:aws:kafka:region:acct:cluster/NAME/UUID -> topic/NAME/UUID/* and group/NAME/UUID/*
  kafka_cluster_path = local.vpc ? try(split("cluster/", aws_msk_cluster.main[0].arn)[1], "") : ""
  kafka_arn_base     = "arn:aws:kafka:${var.region}:${data.aws_caller_identity.current.account_id}"
  kafka_topics_arn   = "${local.kafka_arn_base}:topic/${local.kafka_cluster_path}/mail.*"
  kafka_groups_arn   = "${local.kafka_arn_base}:group/${local.kafka_cluster_path}/mail-*"
}
