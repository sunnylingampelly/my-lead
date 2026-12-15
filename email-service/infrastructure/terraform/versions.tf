terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Remote state: copy backend.tf.example to backend.tf once the state bucket exists.
}

# Credentials are never in these files. Terraform uses the standard AWS chain:
# AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY environment variables, or AWS_PROFILE, or an instance role.
provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "lead-orbit"
      Component   = "email-platform"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}
