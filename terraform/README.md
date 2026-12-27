# Last.fm Worker

Terraform owns `profile-lastfm`, its workers.dev visibility, the Worker version and the deployment serving 100% of traffic. Wrangler builds the JavaScript locally. The profile README and SVGs stay in Git.

## Build and test

Use Terraform 1.13.x, Node.js and TFLint. Run from the repository root. Keep `wrangler.jsonc` valid JSON because Terraform reads the same settings. Rebuild after editing the Worker. Terraform checks the entry point against the source map and the bundle against its build checksum.

```sh
node --test widget.test.mjs
npx --yes wrangler@4.177.0 deploy --dry-run --keep-vars --outdir terraform/.build &&
  shasum -a 256 terraform/.build/widget.js | cut -d ' ' -f 1 > terraform/.build/widget.js.sha256
terraform -chdir=terraform init -backend=false -lockfile=readonly
terraform -chdir=terraform fmt -check
terraform -chdir=terraform validate
terraform -chdir=terraform test
tflint --chdir=terraform
```

The tests use a mock Cloudflare provider. Build before loading production credentials.

## State and deployment

Use an existing private R2 Standard bucket with a bucket-scoped Object Read & Write key. Manage the bucket separately in the bootstrap root. The S3 backend locks `profile-lastfm/terraform.tfstate` during writes.

Set `TF_VAR_account_id` to the Cloudflare account ID and `CLOUDFLARE_API_TOKEN` to a Workers Scripts token for that account. Use `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` for the R2 credentials. Keep credentials out of files, shell history and Git.

On a new checkout, put only the existing bucket name and endpoint in the ignored `terraform/state.tfbackend` file.

```hcl
bucket    = "<existing-state-bucket>"
endpoints = { s3 = "https://<account-id>.r2.cloudflarestorage.com" }
```

```sh
terraform -chdir=terraform init -backend-config=state.tfbackend -lockfile=readonly
terraform -chdir=terraform state list
terraform -chdir=terraform plan -out=release.tfplan
```

Check that the state lists all three resources. Review the plan before applying it. A code change creates a version and a deployment. The Worker and public URL should stay in place. Treat saved plans as private.

```sh
terraform -chdir=terraform apply release.tfplan
terraform -chdir=terraform plan -detailed-exitcode
```

The version inherits `LASTFM_API_KEY` from the latest uploaded version. Verify that version has the secret before a release. For a new installation, bootstrap the Worker with this secret in Cloudflare first. Never pass the key to Terraform. Avoid separate Wrangler deployments once Terraform manages traffic.

## R2 bootstrap

The separate root in `bootstrap/` manages the existing Standard bucket and its account token.
Both roots use the same ignored `state.tfbackend` file and S3 credentials. Their state objects
and lock files are independent. The object token can access both paths in this bucket.

Run these checks without credentials before importing.

```sh
terraform -chdir=terraform/bootstrap init -backend=false -lockfile=readonly
terraform -chdir=terraform/bootstrap fmt -check
terraform -chdir=terraform/bootstrap validate
terraform -chdir=terraform/bootstrap test
tflint --chdir=terraform/bootstrap
```

For bootstrap, set `TF_VAR_bucket_name` to the bucket in `state.tfbackend`. Use a separate
`CLOUDFLARE_API_TOKEN` with Workers R2 Storage Read and Account API Tokens Read for the
same account. The S3 access key ID identifies the existing account token. Import reads
its policy without recovering its secret. Keep the S3 credentials in a credential store.

```sh
terraform -chdir=terraform/bootstrap init -backend-config=../state.tfbackend -lockfile=readonly
terraform -chdir=terraform/bootstrap state list
```

Only run the two imports when `bootstrap/terraform.tfstate` is empty in the default
workspace. Confirm the token belongs to this bucket. For a partial import, run only
the missing command. Do not apply a plan that creates or replaces the backend.

```sh
terraform -chdir=terraform/bootstrap import cloudflare_r2_bucket.state "$TF_VAR_account_id/$TF_VAR_bucket_name/default"
terraform -chdir=terraform/bootstrap import cloudflare_account_token.state "$TF_VAR_account_id/$AWS_ACCESS_KEY_ID"
terraform -chdir=terraform/bootstrap plan -detailed-exitcode
```

Expect two managed resources and exit code 0. Keep both `prevent_destroy` guards in
place. Before rotating access, verify a second working credential for both states.
Restore the Worker provider credentials before running a Worker plan.

## Worker recovery

Only import into an empty state after confirming the backend and workspace. Use the immutable Worker ID, the version receiving traffic and its deployment ID from Cloudflare.

```sh
terraform -chdir=terraform import cloudflare_worker.this "$TF_VAR_account_id/$WORKER_ID"
terraform -chdir=terraform import cloudflare_worker_version.this "$TF_VAR_account_id/$WORKER_ID/$VERSION_ID"
terraform -chdir=terraform import cloudflare_workers_deployment.this "$TF_VAR_account_id/profile-lastfm/$DEPLOYMENT_ID"
```

On import, Cloudflare reports the binding as `secret_text`. Switching to `inherit` requires a one-time version and deployment replacement even when the bundle matches. Review that change separately.
