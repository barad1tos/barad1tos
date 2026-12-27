terraform {
  required_version = "~> 1.13.0"

  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = ">= 5.30.0"
    }
  }
}

variable "account_id" {
  description = "Account whose token permission groups should be queried."
  type        = string
  nullable    = false
}

data "cloudflare_account_api_token_permission_groups_list" "roles" {
  for_each = {
    object_write  = "Workers R2 Storage Bucket Item Write"
    worker_editor = "Workers Editor"
  }

  account_id = var.account_id
  name       = each.value
}

output "ids" {
  description = "Exact name matches for each permission, excluding partial matches."
  value = {
    for role, groups in data.cloudflare_account_api_token_permission_groups_list.roles :
    role => [for group in groups.result : group.id if group.name == groups.name]
  }
}
