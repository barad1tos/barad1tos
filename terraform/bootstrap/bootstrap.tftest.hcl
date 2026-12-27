mock_provider "cloudflare" {}

mock_provider "github" {
  mock_data "github_actions_environment_secrets" {
    defaults = {
      secrets = [
        { name = "CLOUDFLARE_ACCOUNT_ID" },
        { name = "CLOUDFLARE_API_TOKEN" },
        { name = "R2_BUCKET" },
        { name = "R2_ACCESS_KEY_ID" },
        { name = "R2_SECRET_ACCESS_KEY" }
      ]
    }
  }
}

override_module {
  target = module.permissions
  outputs = {
    ids = {
      object_write  = ["mock-object-write"]
      worker_editor = ["mock-worker-editor"]
    }
  }
}

variables {
  budget_email       = "alerts@example.org"
  account_id         = "0123456789abcdef0123456789abcdef"
  bucket_name        = "test-profile-state"
  worker_bucket_name = "test-worker-state"
  worker_id          = "fedcba9876543210fedcba9876543210"
}

run "state_storage" {
  command = plan

  assert {
    condition = (
      cloudflare_r2_bucket.state.account_id == var.account_id &&
      cloudflare_r2_bucket.state.name == var.bucket_name &&
      cloudflare_r2_bucket.state.jurisdiction == "default" &&
      lower(cloudflare_r2_bucket.state.location) == "eeur" &&
      cloudflare_r2_bucket.state.storage_class == "Standard" &&
      cloudflare_r2_bucket.state.force_destroy != true
    )
    error_message = "Keep the existing Standard bucket in Eastern Europe without forced deletion."
  }

  assert {
    condition = (
      cloudflare_account_token.state.account_id == var.account_id &&
      cloudflare_account_token.state.status == "active" &&
      one(cloudflare_account_token.state.policies).effect == "allow" &&
      one(one(cloudflare_account_token.state.policies).permission_groups).id == "mock-object-write" &&
      jsondecode(one(cloudflare_account_token.state.policies).resources) == {
        "com.cloudflare.edge.r2.bucket.0123456789abcdef0123456789abcdef_default_test-profile-state" = "*"
      }
    )
    error_message = "Grant only object read and write access in the configured state bucket."
  }
}

run "reject_invalid_account" {
  command = plan

  variables {
    account_id = "invalid"
  }

  expect_failures = [var.account_id]
}

run "reject_wildcard_bucket" {
  command = plan

  variables {
    bucket_name = "*"
  }

  expect_failures = [var.bucket_name]
}

run "deployment_access" {
  command = plan

  assert {
    condition = (
      cloudflare_r2_bucket.worker.name == var.worker_bucket_name &&
      cloudflare_r2_bucket.worker.account_id == var.account_id &&
      cloudflare_r2_bucket.worker.jurisdiction == "default" &&
      lower(cloudflare_r2_bucket.worker.location) == "eeur" &&
      cloudflare_r2_bucket.worker.storage_class == "Standard" &&
      cloudflare_r2_bucket.worker.force_destroy != true
    )
    error_message = "Worker state must stay in its own Standard bucket."
  }

  assert {
    condition = (
      toset(keys(cloudflare_account_token.worker_state)) == toset(["local", "actions"]) &&
      alltrue([for token in cloudflare_account_token.worker_state : (
        token.account_id == var.account_id && token.status == "active" &&
        one(token.policies).effect == "allow" &&
        one(one(token.policies).permission_groups).id == "mock-object-write" &&
        jsondecode(one(token.policies).resources) == {
          "com.cloudflare.edge.r2.bucket.0123456789abcdef0123456789abcdef_default_test-worker-state" = "*"
        }
      )])
    )
    error_message = "Both Worker state keys must grant object access only in the Worker bucket."
  }

  assert {
    condition = (
      cloudflare_account_token.deploy.account_id == var.account_id &&
      cloudflare_account_token.deploy.status == "active" &&
      one(cloudflare_account_token.deploy.policies).effect == "allow" &&
      one(one(cloudflare_account_token.deploy.policies).permission_groups).id == "mock-worker-editor" &&
      jsondecode(one(cloudflare_account_token.deploy.policies).resources) == {
        "com.cloudflare.api.account.0123456789abcdef0123456789abcdef" = {
          "com.cloudflare.edge.worker.script.fedcba9876543210fedcba9876543210" = "*"
        }
      }
    )
    error_message = "Limit Workers Editor to the existing profile Worker."
  }
}

run "reject_shared_bucket" {
  command = plan
  variables {
    worker_bucket_name = "test-profile-state"
  }
  expect_failures = [var.worker_bucket_name]
}

run "reject_wildcard_worker" {
  command = plan
  variables {
    worker_id = "*"
  }
  expect_failures = [var.worker_id]
}

run "reject_missing_permission" {
  command = plan

  override_module {
    target = module.permissions
    outputs = {
      ids = {
        object_write  = []
        worker_editor = ["mock-worker-editor"]
      }
    }
  }

  expect_failures = [cloudflare_account_token.state, cloudflare_account_token.worker_state]
}

run "reject_ambiguous_permission" {
  command = plan

  override_module {
    target = module.permissions
    outputs = {
      ids = {
        object_write  = ["mock-object-write"]
        worker_editor = ["first", "second"]
      }
    }
  }

  expect_failures = [cloudflare_account_token.deploy]
}

run "usage_alert" {
  command = plan

  assert {
    condition = (
      cloudflare_notification_policy.budget.account_id == var.account_id &&
      cloudflare_notification_policy.budget.enabled &&
      cloudflare_notification_policy.budget.alert_type == "billing_budget_alert" &&
      one(cloudflare_notification_policy.budget.filters.total_spend_dollars) == "5" &&
      one(cloudflare_notification_policy.budget.mechanisms.email).id == var.budget_email
    )
    error_message = "Send one email to the existing recipient at USD 5."
  }
}

run "reject_missing_recipient" {
  command = plan
  variables {
    budget_email = " "
  }
  expect_failures = [var.budget_email]
}

run "production_deployment" {
  command = plan

  assert {
    condition = (
      github_repository_environment.production.repository == "barad1tos" &&
      github_repository_environment.production.environment == "production" &&
      one(github_repository_environment.production.deployment_branch_policy).custom_branch_policies &&
      !one(github_repository_environment.production.deployment_branch_policy).protected_branches &&
      github_repository_environment_deployment_policy.main.repository == "barad1tos" &&
      github_repository_environment_deployment_policy.main.environment == "production" &&
      github_repository_environment_deployment_policy.main.branch_pattern == "main" &&
      github_repository_environment_deployment_policy.main.tag_pattern == null
    )
    error_message = "Restrict production deployments to the main branch."
  }
}

run "reject_incomplete_credentials" {
  command = plan

  override_data {
    target = data.github_actions_environment_secrets.production
    values = {
      secrets = [
        { name = "CLOUDFLARE_ACCOUNT_ID" },
        { name = "CLOUDFLARE_API_TOKEN" },
        { name = "R2_BUCKET" },
        { name = "R2_ACCESS_KEY_ID" },
        { name = "OTHER" }
      ]
    }
  }

  expect_failures = [github_repository_environment.production]
}
