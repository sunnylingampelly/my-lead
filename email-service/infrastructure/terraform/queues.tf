# Standard SQS queues and one shared dead-letter queue.
#
#   leadorbit-email-campaign-jobs   the service (producer) -> the splitter Lambda: "read this campaign's file"
#   leadorbit-email-send-retries    single emails waiting to be retried (throttling, network), polled by the service
#   leadorbit-email-dead-letters    anything that failed 5 times on either queue (and SES events later)
#
# Standard queues deliver at least once and in no fixed order. Both are fine here: a job event delivered twice
# starts a second reader whose records the senders skip (each (job, line) is sent once), and each job's file
# pieces follow each other because the Lambda queues the next piece itself.

resource "aws_sqs_queue" "dead_letters" {
  name                      = "${var.name}-dead-letters"
  message_retention_seconds = 1209600 # 14 days to look at what failed
  sqs_managed_sse_enabled   = true

  tags = {
    Name    = "${var.name}-dead-letters"
    Purpose = "Messages that failed 5 times on the campaign-jobs or send-retries queue"
  }
}

resource "aws_sqs_queue" "jobs" {
  name = "${var.name}-campaign-jobs"
  # longer than the Lambda timeout (900 s), so a piece being read is never handed to a second Lambda
  visibility_timeout_seconds = 960
  message_retention_seconds  = 345600 # 4 days
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dead_letters.arn
    maxReceiveCount     = 5
  })

  tags = {
    Name    = "${var.name}-campaign-jobs"
    Purpose = "Campaign send jobs for the splitter Lambda - read recipients from S3 onto Kafka"
  }
}

resource "aws_sqs_queue" "retry" {
  name                       = "${var.name}-send-retries"
  visibility_timeout_seconds = 60
  message_retention_seconds  = 345600
  receive_wait_time_seconds  = 20
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dead_letters.arn
    maxReceiveCount     = 5
  })

  tags = {
    Name    = "${var.name}-send-retries"
    Purpose = "Single emails waiting to be retried after SES throttling or a network error"
  }
}

# Only these queues may move messages into the dead-letter queue.
resource "aws_sqs_queue_redrive_allow_policy" "dead_letters" {
  queue_url = aws_sqs_queue.dead_letters.id
  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns = concat(
      [aws_sqs_queue.jobs.arn, aws_sqs_queue.retry.arn],
      var.enable_ses_events ? [aws_sqs_queue.ses_events[0].arn] : []
    )
  })
}
