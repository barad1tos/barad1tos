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
    github = {
      source  = "integrations/github"
      version = "~> 6.13.0"
    }
  }
}

provider "github" {
  owner = "barad1tos"
}
