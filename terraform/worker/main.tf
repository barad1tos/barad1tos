terraform {
  required_version = "~> 1.13.0"

  backend "s3" {
    key          = "profile-lastfm/terraform.tfstate"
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
  description = "Cloudflare account that owns the profile Worker."
  type        = string

  validation {
    condition     = can(regex("^[a-f0-9]{32}$", var.account_id))
    error_message = "Use a 32-character Cloudflare account ID in lowercase hexadecimal."
  }

  nullable = false
}

variable "build_dir" {
  description = "Directory containing the Wrangler bundle, source map and checksum for this release."
  type        = string
  nullable    = false
}

locals {
  worker = "${path.module}/../../worker"
  config = jsondecode(file("${local.worker}/wrangler.jsonc"))
  module = "widget.js"
  bundle = "${var.build_dir}/${local.module}"
}

resource "cloudflare_worker" "this" {
  account_id    = var.account_id
  name          = local.config["name"]
  logpush       = false
  observability = local.config["observability"]

  subdomain = {
    enabled          = local.config["workers_dev"]
    previews_enabled = local.config["preview_urls"]
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "cloudflare_worker_version" "this" {
  account_id         = var.account_id
  worker_id          = cloudflare_worker.this.id
  compatibility_date = local.config["compatibility_date"]
  main_module        = local.module

  modules = [{
    name           = local.module
    content_type   = "application/javascript+module"
    content_base64 = filebase64(local.bundle)
  }]

  bindings = [{
    name = "LASTFM_API_KEY"
    type = "inherit"
  }]

  lifecycle {
    create_before_destroy = true

    precondition {
      condition     = filesha256(local.bundle) == trimspace(file("${local.bundle}.sha256"))
      error_message = "The Worker bundle changed after the build. Rebuild it before planning."
    }

    precondition {
      condition = contains(
        jsondecode(file("${local.bundle}.map"))["sourcesContent"],
        file("${local.worker}/${local.config["main"]}")
      )
      error_message = "Rebuild the Worker with Wrangler before planning a release."
    }
  }
}

resource "cloudflare_workers_deployment" "this" {
  account_id  = var.account_id
  script_name = cloudflare_worker.this.name
  strategy    = "percentage"
  versions = [{
    version_id = cloudflare_worker_version.this.id
    percentage = 100
  }]

  lifecycle {
    create_before_destroy = true
  }
}
