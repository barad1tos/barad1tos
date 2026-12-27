mock_provider "cloudflare" {}

variables {
  account_id  = "0123456789abcdef0123456789abcdef"
  bucket_name = "test-profile-state"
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
      one(one(cloudflare_account_token.state.policies).permission_groups).id == "2efd5506f9c8494dacb1fa10a3e7d5b6" &&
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
