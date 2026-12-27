module "permissions" {
  source     = "./permissions"
  account_id = var.account_id
}

resource "cloudflare_account_token" "state" {
  account_id = var.account_id
  name       = "Terraform - profile-lastfm state"
  status     = "active"

  policies = [{
    effect            = "allow"
    permission_groups = [{ id = module.permissions.ids["object_write"][0] }]
    resources = jsonencode({
      "com.cloudflare.edge.r2.bucket.${var.account_id}_${cloudflare_r2_bucket.state.jurisdiction}_${cloudflare_r2_bucket.state.name}" = "*"
    })
  }]

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = length(module.permissions.ids["object_write"]) == 1
      error_message = "Expected one Cloudflare R2 object write permission group."
    }
  }
}

resource "cloudflare_account_token" "worker_state" {
  for_each = {
    local   = "Local Terraform - profile-lastfm Worker state"
    actions = "GitHub Actions - profile-lastfm Worker state"
  }

  account_id = var.account_id
  name       = each.value
  status     = "active"

  policies = [{
    effect            = "allow"
    permission_groups = [{ id = module.permissions.ids["object_write"][0] }]
    resources = jsonencode({
      "com.cloudflare.edge.r2.bucket.${var.account_id}_${cloudflare_r2_bucket.worker.jurisdiction}_${cloudflare_r2_bucket.worker.name}" = "*"
    })
  }]

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = length(module.permissions.ids["object_write"]) == 1
      error_message = "Expected one Cloudflare R2 object write permission group."
    }
  }
}

resource "cloudflare_account_token" "deploy" {
  account_id = var.account_id
  name       = "GitHub Actions - profile-lastfm"
  status     = "active"

  policies = [{
    effect = "allow"
    # Workers Editor is restricted to one script under this account.
    permission_groups = [{ id = module.permissions.ids["worker_editor"][0] }]
    resources = jsonencode({
      "com.cloudflare.api.account.${var.account_id}" = {
        "com.cloudflare.edge.worker.script.${var.worker_id}" = "*"
      }
    })
  }]

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = length(module.permissions.ids["worker_editor"]) == 1
      error_message = "Expected one Cloudflare Workers Editor permission group."
    }
  }
}
