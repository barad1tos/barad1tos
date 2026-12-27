# Read names and timestamps before planning changes to the existing environment.
data "github_actions_environment_secrets" "production" {
  name        = "barad1tos"
  environment = "production"
}

resource "github_repository_environment" "production" {
  repository  = data.github_actions_environment_secrets.production.name
  environment = data.github_actions_environment_secrets.production.environment

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }

  lifecycle {
    prevent_destroy = true

    precondition {
      condition = length(setsubtract([
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
        "R2_BUCKET",
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY"
      ], data.github_actions_environment_secrets.production.secrets[*].name)) == 0
      error_message = "The production environment is missing a Worker or R2 deployment secret."
    }
  }
}

resource "github_repository_environment_deployment_policy" "main" {
  repository     = github_repository_environment.production.repository
  environment    = github_repository_environment.production.environment
  branch_pattern = "main"

  lifecycle {
    prevent_destroy = true
  }
}
