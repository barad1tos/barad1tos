resource "cloudflare_notification_policy" "budget" {
  account_id = var.account_id
  name       = "Monthly usage - USD 5"
  alert_type = "billing_budget_alert"
  enabled    = true

  filters = {
    total_spend_dollars = ["5"]
  }

  mechanisms = {
    email = [{ id = var.budget_email }]
  }

  lifecycle {
    prevent_destroy = true
  }
}
