# ---------------------------------------------------------------------------------------------------
# General
# ---------------------------------------------------------------------------------------------------
variable "region" {
  description = "AWS region for everything (SES must have production access here)"
  type        = string
  default     = "ap-southeast-2"
}

variable "environment" {
  description = "prod, staging ..."
  type        = string
  default     = "prod"
}

variable "name" {
  description = "Prefix for resource names"
  type        = string
  default     = "leadorbit-email"
}

variable "enable_vpc_stack" {
  description = <<-EOT
    true: everything (VPC, MSK Kafka, RDS, ElastiCache, ECS service, load balancer, peering).
    false: only the parts that need no EC2/VPC: S3, SQS, SNS (alarms, SES events), the splitter Lambda,
    ECR and Secrets Manager. Use false while the AWS Organization blocks EC2; switch to true later and
    apply again: the rest is added and the Lambda moves into the VPC.
  EOT
  type        = bool
  default     = true
}

variable "kafka_bootstrap" {
  description = "Kafka for the Lambda when MSK is not created here (enable_vpc_stack = false). Blank: the Lambda trigger stays off and job events wait in SQS."
  type        = string
  default     = ""
}

variable "kafka_security" {
  description = "PLAINTEXT or MSK_IAM, for kafka_bootstrap (MSK created here always uses MSK_IAM)"
  type        = string
  default     = "MSK_IAM"
}

variable "alarm_email" {
  description = "Where CloudWatch alarms are emailed (blank: no email subscription)"
  type        = string
  default     = ""
}

# ---------------------------------------------------------------------------------------------------
# Network
# ---------------------------------------------------------------------------------------------------
variable "vpc_cidr" {
  description = "CIDR of the new VPC (must not overlap the Lead Orbit VPC when peering)"
  type        = string
  default     = "10.40.0.0/16"
}

variable "az_count" {
  description = "Availability zones used (MSK puts one broker in each)"
  type        = number
  default     = 3
}

variable "single_nat_gateway" {
  description = "One NAT gateway for all private subnets (cheaper) instead of one per zone"
  type        = bool
  default     = true
}

variable "peer_vpc_id" {
  description = "VPC of the Lead Orbit API (EC2), peered so it can call the email service. Blank: no peering."
  type        = string
  default     = ""
}

variable "peer_vpc_cidr" {
  description = "CIDR of the Lead Orbit VPC"
  type        = string
  default     = ""
}

variable "peer_route_table_ids" {
  description = "Route tables in the Lead Orbit VPC that get a route to this VPC"
  type        = list(string)
  default     = []
}

variable "service_allowed_cidrs" {
  description = "Extra CIDRs allowed to call the internal email service API (the peer VPC is added automatically)"
  type        = list(string)
  default     = []
}

# ---------------------------------------------------------------------------------------------------
# Kafka (Amazon MSK, IAM authentication)
# ---------------------------------------------------------------------------------------------------
variable "kafka_version" {
  type    = string
  default = "3.8.x"
}

variable "kafka_instance_type" {
  description = "kafka.t3.small is enough for millions of small records a day; kafka.m7g.large for heavy use"
  type        = string
  default     = "kafka.t3.small"
}

variable "kafka_broker_count" {
  description = "Multiple of az_count"
  type        = number
  default     = 3
}

variable "kafka_volume_gb" {
  type    = number
  default = 100
}

# ---------------------------------------------------------------------------------------------------
# Redis (ElastiCache Valkey) and MariaDB (RDS)
# ---------------------------------------------------------------------------------------------------
variable "redis_node_type" {
  type    = string
  default = "cache.t4g.micro"
}

variable "redis_nodes" {
  description = "2 or more gives automatic failover"
  type        = number
  default     = 2
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.small"
}

variable "db_allocated_gb" {
  type    = number
  default = 50
}

variable "db_max_allocated_gb" {
  description = "Storage autoscaling ceiling (one row per email: a 1M campaign is roughly 300 MB)"
  type        = number
  default     = 500
}

variable "db_multi_az" {
  type    = bool
  default = true
}

variable "db_deletion_protection" {
  type    = bool
  default = true
}

# ---------------------------------------------------------------------------------------------------
# The email service (ECS Fargate)
# ---------------------------------------------------------------------------------------------------
variable "service_image_tag" {
  description = "Tag of the service image in ECR (push it before applying the service)"
  type        = string
  default     = "latest"
}

variable "service_cpu" {
  type    = number
  default = 1024
}

variable "service_memory" {
  type    = number
  default = 2048
}

variable "service_min_tasks" {
  type    = number
  default = 2
}

variable "service_max_tasks" {
  description = "More than (48 partitions / consumers per task) adds nothing; 8 with the defaults"
  type        = number
  default     = 8
}

variable "ses_mode" {
  description = "live sends real email; simulation sends nothing"
  type        = string
  default     = "live"
  validation {
    condition     = contains(["live", "simulation"], var.ses_mode)
    error_message = "ses_mode must be live or simulation."
  }
}

variable "default_tenant_rate" {
  description = "Emails per second per organization unless set per tenant"
  type        = number
  default     = 20
}

variable "unsubscribe_url" {
  description = "One-click unsubscribe endpoint in the Lead Orbit API"
  type        = string
  default     = "https://leadorbit.si/api/v1/public/email/unsubscribe"
}

# ---------------------------------------------------------------------------------------------------
# The splitter Lambda
# ---------------------------------------------------------------------------------------------------
variable "lambda_jar_path" {
  description = "Built by `mvn package` in email-service/"
  type        = string
  default     = "../../splitter-lambda/target/email-splitter-lambda-0.1.0-SNAPSHOT.jar"
}

variable "lambda_max_concurrency" {
  description = "Recipient files read at the same time (2 to 1000)"
  type        = number
  default     = 10
}

# ---------------------------------------------------------------------------------------------------
# SES extras
# ---------------------------------------------------------------------------------------------------
variable "recipients_retention_days" {
  description = "Recipient files are deleted from S3 after this many days"
  type        = number
  default     = 30
}

variable "enable_ses_vdm" {
  description = "Virtual Deliverability Manager for the account (paid per email; needed for the VDM options on configuration sets)"
  type        = bool
  default     = false
}

variable "ses_managed_ip_pool" {
  description = "Create a managed dedicated IP pool for marketing mail (paid; SES warms and scales the IPs)"
  type        = bool
  default     = false
}

variable "enable_ses_events" {
  description = "Analytics phase: SES events -> SNS -> SQS. Turn on when the events consumer exists."
  type        = bool
  default     = false
}
