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

resource "cloudflare_r2_bucket" "worker" {
  account_id    = var.account_id
  name          = var.worker_bucket_name
  jurisdiction  = "default"
  location      = "eeur"
  storage_class = "Standard"

  lifecycle {
    prevent_destroy = true
  }
}
