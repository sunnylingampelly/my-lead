# Account-level SES pieces. Tenants, domains and configuration sets are per organization and are created by
# the email service at run time (not here). Not automatable: SES production access and a higher sending
# quota are requested from AWS Support / the SES console.

# Virtual Deliverability Manager: engagement dashboard and Guardian (optimized shared delivery).
resource "aws_sesv2_account_vdm_attributes" "main" {
  count       = var.enable_ses_vdm ? 1 : 0
  vdm_enabled = "ENABLED"

  dashboard_attributes {
    engagement_metrics = "ENABLED"
  }
  guardian_attributes {
    optimized_shared_delivery = "ENABLED"
  }
}

# Managed dedicated IPs for marketing mail: SES warms them up and adds or removes IPs with volume.
resource "aws_sesv2_dedicated_ip_pool" "marketing" {
  count        = var.ses_managed_ip_pool ? 1 : 0
  pool_name    = "${var.name}-marketing"
  scaling_mode = "MANAGED"
}

# ---- Analytics phase: SES events -> SNS -> SQS ----------------------------------------------------
# Every configuration set the service creates publishes send, delivery, bounce, complaint, open, click...
# to this topic once enable_ses_events is on. A consumer of the SQS queue is the next piece to build.
resource "aws_sns_topic" "ses_events" {
  count = var.enable_ses_events ? 1 : 0
  name  = "${var.name}-ses-events"
}

resource "aws_sns_topic_policy" "ses_events" {
  count = var.enable_ses_events ? 1 : 0
  arn   = aws_sns_topic.ses_events[0].arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowSesPublish"
      Effect    = "Allow"
      Principal = { Service = "ses.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.ses_events[0].arn
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

resource "aws_sqs_queue" "ses_events" {
  count                      = var.enable_ses_events ? 1 : 0
  name                       = "${var.name}-ses-events"
  visibility_timeout_seconds = 120
  message_retention_seconds  = 1209600
  receive_wait_time_seconds  = 20
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dead_letters.arn
    maxReceiveCount     = 5
  })

  tags = {
    Name    = "${var.name}-ses-events"
    Purpose = "SES sending events - delivery bounce complaint open click - for analytics"
  }
}

resource "aws_sqs_queue_policy" "ses_events" {
  count     = var.enable_ses_events ? 1 : 0
  queue_url = aws_sqs_queue.ses_events[0].url
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowSnsDeliver"
      Effect    = "Allow"
      Principal = { Service = "sns.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.ses_events[0].arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_sns_topic.ses_events[0].arn } }
    }]
  })
}

resource "aws_sns_topic_subscription" "ses_events" {
  count                = var.enable_ses_events ? 1 : 0
  topic_arn            = aws_sns_topic.ses_events[0].arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.ses_events[0].arn
  raw_message_delivery = true
}
