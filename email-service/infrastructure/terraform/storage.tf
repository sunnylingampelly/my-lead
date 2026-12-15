# Recipient files: recipients/{organizationId}/*.jsonl, uploaded by the Lead Orbit API through signed URLs
# from the email service, read by the splitter Lambda. Private, encrypted, TLS only, deleted after N days.

data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "recipients" {
  bucket = "${var.name}-recipients-${data.aws_caller_identity.current.account_id}-${var.region}"

  tags = {
    Name    = "${var.name}-recipients"
    Purpose = "Campaign recipient files as JSON lines - deleted after ${var.recipients_retention_days} days"
  }
}

resource "aws_s3_bucket_ownership_controls" "recipients" {
  bucket = aws_s3_bucket.recipients.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "recipients" {
  bucket                  = aws_s3_bucket.recipients.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "recipients" {
  bucket = aws_s3_bucket.recipients.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "recipients" {
  bucket = aws_s3_bucket.recipients.id

  rule {
    id     = "expire-recipient-files"
    status = "Enabled"
    filter {
      prefix = "recipients/"
    }
    expiration {
      days = var.recipients_retention_days
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_bucket_policy" "recipients_tls_only" {
  bucket = aws_s3_bucket.recipients.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.recipients.arn, "${aws_s3_bucket.recipients.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.recipients]
}
