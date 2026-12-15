# The splitter: campaign-jobs SQS event -> read the recipient file from S3 -> one Kafka record per recipient.
#
# With enable_vpc_stack the Lambda runs in the private subnets next to MSK. Without it, the Lambda runs
# outside any VPC and its SQS trigger stays OFF until a Kafka is reachable (var.kafka_bootstrap): job events
# then simply wait in the campaign-jobs queue (4 days) instead of failing into the dead-letter queue.

resource "aws_cloudwatch_log_group" "splitter" {
  name              = "/aws/lambda/${var.name}-splitter"
  retention_in_days = 30

  tags = {
    Name    = "${var.name}-splitter-logs"
    Purpose = "Logs of the splitter Lambda"
  }
}

resource "aws_lambda_function" "splitter" {
  function_name    = "${var.name}-splitter"
  description      = "Lead Orbit email: reads a campaign's recipients from S3 and puts one Kafka record per recipient"
  role             = aws_iam_role.splitter.arn
  runtime          = "java21"
  architectures    = ["arm64"]
  handler          = "si.leadorbit.mail.lambda.SplitterHandler::handleRequest"
  filename         = var.lambda_jar_path
  source_code_hash = filebase64sha256(var.lambda_jar_path)
  memory_size      = 1024
  timeout          = 900

  dynamic "vpc_config" {
    for_each = local.vpc ? [1] : []
    content {
      subnet_ids         = aws_subnet.private[*].id
      security_group_ids = [aws_security_group.lambda[0].id]
    }
  }

  environment {
    variables = merge({
      KAFKA_SECURITY    = local.kafka_security
      JOBS_QUEUE_URL    = aws_sqs_queue.jobs.url
      BATCH_SIZE        = "2000"
      SAFETY_SECONDS    = "90"
      JAVA_TOOL_OPTIONS = "-XX:+TieredCompilation -XX:TieredStopAtLevel=1"
      }, local.vpc || var.kafka_bootstrap != "" ? {
      KAFKA_BOOTSTRAP = local.kafka_bootstrap
    } : {})
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.splitter.name
  }

  depends_on = [aws_iam_role_policy_attachment.splitter_vpc, aws_iam_role_policy.splitter]

  tags = {
    Name    = "${var.name}-splitter"
    Purpose = "Reads a campaign recipient file from S3 and puts one Kafka record per recipient"
  }
}

# campaign-jobs -> splitter. One message per invocation; failed messages are retried by SQS, then go to
# the dead-letter queue after 5 receives.
resource "aws_lambda_event_source_mapping" "jobs" {
  event_source_arn        = aws_sqs_queue.jobs.arn
  function_name           = aws_lambda_function.splitter.arn
  enabled                 = local.vpc || var.kafka_bootstrap != ""
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.lambda_max_concurrency
  }

  tags = {
    Name    = "${var.name}-campaign-jobs-to-splitter"
    Purpose = "Triggers the splitter Lambda for each campaign job"
  }
}
