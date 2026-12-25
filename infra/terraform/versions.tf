terraform {
  required_version = ">= 1.6"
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
  # State is local by default. For more than one person, add an S3 backend:
  # backend "s3" { bucket = "...", key = "youth/terraform.tfstate", region = "..." }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { app = var.name }
  }
}

data "aws_caller_identity" "current" {}
