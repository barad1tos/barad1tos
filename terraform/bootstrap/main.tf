terraform {
  required_version = "~> 1.13.0"

  backend "s3" {
    key          = "bootstrap/terraform.tfstate"
    region       = "auto"
    use_lockfile = true

    # R2 uses the S3 protocol without AWS regions, STS or EC2 metadata.
    use_path_style              = true
    skip_credentials_validation = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_s3_checksum            = true
  }

  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "~> 5.30.0"
    }
  }
}

variable "account_id" {
  description = "Cloudflare account that owns the state bucket and its access token."
  type        = string

  validation {
    condition     = can(regex("^[a-f0-9]{32}$", var.account_id))
    error_message = "Use a 32-character Cloudflare account ID in lowercase hexadecimal."
  }

  nullable = false
}

variable "bucket_name" {
  description = "Existing R2 bucket named in the shared backend configuration."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "Use a 3–63 character R2 bucket name with lowercase letters, digits and interior hyphens."
  }

  nullable = false
}

resource "cloudflare_r2_bucket" "state" {
  account_id    = var.account_id
  name          = var.bucket_name
  jurisdiction  = "default"
  location      = "eeur"
  storage_class = "Standard"

  lifecycle {
    prevent_destroy = true
  }
}

resource "cloudflare_account_token" "state" {
  account_id = var.account_id
  name       = "Terraform - profile-lastfm state"
  status     = "active"

  policies = [{
    effect = "allow"
    # Workers R2 Storage Bucket Item Write includes object reads and lock operations.
    permission_groups = [{ id = "2efd5506f9c8494dacb1fa10a3e7d5b6" }]
    resources = jsonencode({
      "com.cloudflare.edge.r2.bucket.${var.account_id}_${cloudflare_r2_bucket.state.jurisdiction}_${cloudflare_r2_bucket.state.name}" = "*"
    })
  }]

  lifecycle {
    prevent_destroy = true
  }
}
