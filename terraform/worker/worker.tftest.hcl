mock_provider "cloudflare" {
  mock_resource "cloudflare_worker" {
    override_during = plan
    defaults        = { id = "worker-id" }
  }

  mock_resource "cloudflare_worker_version" {
    override_during = plan
    defaults        = { id = "version-id" }
  }
}

variables {
  account_id = "0123456789abcdef0123456789abcdef"
}

run "profile" {
  command = plan

  assert {
    condition = (
      cloudflare_worker.this.name == "profile-lastfm" &&
      cloudflare_worker.this.subdomain.enabled &&
      !cloudflare_worker.this.subdomain.previews_enabled &&
      !cloudflare_worker.this.observability.enabled &&
      !cloudflare_worker.this.logpush
    )
    error_message = "Serve the profile on workers.dev without previews or logging."
  }

  assert {
    condition = (
      cloudflare_worker_version.this.worker_id == cloudflare_worker.this.id &&
      cloudflare_worker_version.this.main_module == "widget.js" &&
      one(cloudflare_worker_version.this.modules).name == cloudflare_worker_version.this.main_module &&
      one(cloudflare_worker_version.this.modules).content_type == "application/javascript+module" &&
      sha256(base64decode(one(cloudflare_worker_version.this.modules).content_base64)) == trimspace(file("${var.build_dir}/widget.js.sha256")) &&
      cloudflare_worker_version.this.compatibility_date == "2026-12-22"
    )
    error_message = "Use the profile bundle and its configured Workers runtime."
  }

  assert {
    condition = (
      one(cloudflare_worker_version.this.bindings).name == "LASTFM_API_KEY" &&
      one(cloudflare_worker_version.this.bindings).type == "inherit" &&
      one(cloudflare_worker_version.this.bindings).text == null
    )
    error_message = "Carry over the existing Last.fm secret without supplying its value."
  }

  assert {
    condition = (
      cloudflare_workers_deployment.this.script_name == cloudflare_worker.this.name &&
      cloudflare_workers_deployment.this.strategy == "percentage" &&
      one(cloudflare_workers_deployment.this.versions).version_id == cloudflare_worker_version.this.id &&
      one(cloudflare_workers_deployment.this.versions).percentage == 100
    )
    error_message = "Route all traffic to the managed version of the profile Worker."
  }
}

run "reject_invalid_account" {
  command = plan

  variables {
    account_id = "invalid"
  }

  expect_failures = [var.account_id]
}
