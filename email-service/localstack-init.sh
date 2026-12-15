#!/bin/sh
# Development resources in LocalStack, named like production (Terraform):
#   leadorbit-email-recipients-dev   recipient files
#   leadorbit-email-campaign-jobs    standard queue the splitter Lambda listens to in AWS
#   leadorbit-email-send-retries     standard queue for single-email retries
#   leadorbit-email-dead-letters     one dead-letter queue for both (after 5 failed receives)
# Locally there is no Lambda: leave MAIL_SQS_JOBS_URL blank and the service reads the files itself,
# or point it at campaign-jobs to watch the events the Lambda would get.
TAGS='Project=lead-orbit,Component=email-platform,Environment=dev'

awslocal s3 mb s3://leadorbit-email-recipients-dev

awslocal sqs create-queue --queue-name leadorbit-email-dead-letters --tags "$TAGS,Purpose=failed-messages"
DLQ_ARN=$(awslocal sqs get-queue-attributes \
  --queue-url http://localhost:4566/000000000000/leadorbit-email-dead-letters \
  --attribute-names QueueArn --query Attributes.QueueArn --output text)
REDRIVE="{\"RedrivePolicy\":\"{\\\"deadLetterTargetArn\\\":\\\"$DLQ_ARN\\\",\\\"maxReceiveCount\\\":\\\"5\\\"}\""

awslocal sqs create-queue --queue-name leadorbit-email-campaign-jobs --tags "$TAGS,Purpose=campaign-jobs" \
  --attributes "$REDRIVE,\"VisibilityTimeout\":\"960\"}"
awslocal sqs create-queue --queue-name leadorbit-email-send-retries --tags "$TAGS,Purpose=send-retries" \
  --attributes "$REDRIVE}"
