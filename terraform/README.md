# Last.fm infrastructure

The [Worker source directory](../worker/) contains the JavaScript, Node.js tests and Wrangler configuration.
The [Worker configuration](worker/) handles releases. The private infrastructure repository manages the state buckets, deployment access and usage alert.

Terraform owns `profile-lastfm`, its workers.dev visibility, the Worker version and the deployment serving 100% of traffic. Wrangler builds the JavaScript locally. The profile README and SVGs stay in Git.

## Local checks

Use prek 0.6.2, the same version as CI. The shared Git configuration already
registers the native pre-commit hook. Keep the existing hooks path.
Run `prek run --all-files` at the repository root to check the whole project.
The first run installs pinned hooks in the prek cache. Use Go, Python 3.12,
ShellCheck, Terraform 1.13.x and TFLint on the development machine.
For local coverage checks, use Node.js 24.x from 24.23.0 or Node.js 26.7.0 or later.

Gitleaks scans the staged diff and redacts matching values. Run `prek run gitleaks`
after staging changes to repeat the check. This hook only checks the index, even
during a full prek run.

Biome checks formatting, imports and lint rules on staged JavaScript and JSON files.
Run `prek run biome-ci --all-files` to check them all.

On a normal `git commit`, prek stages fixes from `end-of-file-fixer`,
`trailing-whitespace` and YAML Prettier before yamllint runs. If a later
check fails, the fixes stay staged. Manual runs and commits with a temporary
index such as `git commit -a` leave fixes in the working tree for review.
Run `prek run prettier-yaml yamllint --all-files` to format and lint all YAML files.

The `node-test` hook runs both Node.js suites on every commit, including commits
that only delete tests. It requires 100% coverage of lines, branches and functions.
Source files that the tests never load count as uncovered.

Run `prek run node-test --all-files --verbose` to see the coverage report.
The widget tests share one module and advance the mock clock between cases.
Importing a fresh URL per test splits coverage across copies of the same file.

Run `prek run check-js --all-files` to check JavaScript with TypeScript without
emitting files. Wrangler generates temporary runtime declarations from the
Worker configuration. The release script and tests use Node.js 24 types.
Prek installs the pinned tools in its own cache.

Changes under `worker/` or to `.pre-commit-config.yaml` also trigger a local
Wrangler build. Run `prek run wrangler-dry-run --all-files` to repeat it.
The hook shares the pinned tools with `check-js` and never uploads the bundle.

Validation uses `.terraform/prek` with the backend disabled and read-only dependency
locks. Worker tests run in CI with the built bundle. Local checks need no
production credentials. ShellCheck also checks workflow scripts through actionlint. Checkov
scans Terraform and GitHub Actions. The [local policy](../.checkov/preserve-resources.yaml)
requires deletion protection for persistent resources. Worker versions and
deployments are replaced during releases.

TFLint checks naming conventions and descriptions for variables and outputs.
The provider lock hook checks for enough hashes per provider when a lock file
changes. It cannot identify platforms from hashes alone. After changing provider
requirements, refresh the affected root with Terraform as shown below.

```sh
TF_DATA_DIR="$PWD/terraform/worker/.terraform/prek" \
  terraform -chdir=terraform/worker init -backend=false -input=false
TF_DATA_DIR="$PWD/terraform/worker/.terraform/prek" \
  terraform -chdir=terraform/worker providers lock -platform=darwin_arm64 -platform=linux_amd64
```

Review the resulting lock file before staging it.

## Build and test

Use prek, Terraform 1.13.x, Node.js and TFLint. Run from the repository root. Keep `worker/wrangler.jsonc` valid JSON because Terraform reads the same settings. Rebuild after editing the Worker. Terraform checks the entry point against the source map and the bundle against its build checksum.

```sh
prek run node-test --all-files --verbose &&
TF_VAR_build_dir=$(mktemp -d "${TMPDIR:-/tmp}/profile-lastfm-build.XXXXXX") &&
export TF_VAR_build_dir &&
(cd worker && npx --yes wrangler@4.177.0 deploy --dry-run --keep-vars --outdir "$TF_VAR_build_dir") &&
  shasum -a 256 "$TF_VAR_build_dir/widget.js" | cut -d ' ' -f 1 > "$TF_VAR_build_dir/widget.js.sha256" &&
(
  export TF_DATA_DIR="$TF_VAR_build_dir/terraform-test"
  terraform -chdir=terraform/worker init -backend=false -lockfile=readonly &&
    terraform -chdir=terraform/worker fmt -check &&
    terraform -chdir=terraform/worker validate &&
    terraform -chdir=terraform/worker test
) &&
tflint --chdir=terraform/worker
```

Use a fresh build directory outside the checkout so generated JavaScript stays separate from source. The tests use a mock Cloudflare provider and a separate Terraform data directory. Build before loading production credentials. Keep the same shell and build directory through the final plan, then remove the temporary directory.

## GitHub Actions

[Last.fm Worker](https://github.com/barad1tos/barad1tos/actions/workflows/deploy-worker.yml) checks every pull request to `main`.
Before building the bundle, CI runs the same `node-test` hook as local commits.
The [prek configuration](../.pre-commit-config.yaml) defines the coverage thresholds for both.
Verification runs without production credentials.

Pushes to `main` trigger the workflow only for changes to `worker/`, `terraform/worker/` or the workflow itself.
Only a push associated with a merged PR can pass the tested bundle to the deployment job.
The job rejects stale inputs and uses the `production` environment, restricted to `main`.

Configure these environment secrets separately from local credentials.

- `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` grant Workers Editor on `profile-lastfm` only.
- `R2_BUCKET`, `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` select the private Worker state bucket
  and a dedicated Object Read & Write key for that bucket only.

An empty plan skips the apply. The [release check](worker/allow-release.mjs) permits only replacing
the version and deployment of the existing Worker, inheriting the Last.fm secret and moving all
traffic to the new version. Review other changes manually. Terraform applies the saved plan on the
same runner and checks for drift. The last step checks the public SVG even on a no-op run.
Only the bundle, source map and checksum travel between jobs. Keep plans and state out of artifacts.
Review changes to the workflow and Terraform carefully before merging, since they run with these credentials.

## Worker state and deployment

Use a dedicated private R2 Standard bucket and a local Object Read & Write key scoped to that bucket. The S3 backend locks `profile-lastfm/terraform.tfstate` during writes.

Set `TF_VAR_account_id` to the Cloudflare account ID and `CLOUDFLARE_API_TOKEN` to a Workers Editor token scoped to the profile Worker. Use `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` for the R2 credentials. Keep credentials out of files, shell history and Git.

Put the Worker bucket name and endpoint in the ignored `terraform/worker.tfbackend`. After switching from the shared bucket, use `init -reconfigure` on existing checkouts. The old Worker state in the bootstrap bucket is a backup. Never apply from that copy or reuse plans made against it.

```hcl
bucket    = "<existing-state-bucket>"
endpoints = { s3 = "https://<account-id>.r2.cloudflarestorage.com" }
```

```sh
terraform -chdir=terraform/worker init -reconfigure -backend-config=../worker.tfbackend -lockfile=readonly
terraform -chdir=terraform/worker state list
terraform -chdir=terraform/worker plan -out=release.tfplan
```

Check that the state lists all three resources. Review the plan before applying it. A code change creates a version and a deployment. The Worker and public URL should stay in place. Treat saved plans as private.

```sh
terraform -chdir=terraform/worker apply release.tfplan
terraform -chdir=terraform/worker plan -detailed-exitcode
```

The version inherits `LASTFM_API_KEY` from the latest uploaded version. Verify that version has the secret before a release. For a new installation, bootstrap the Worker with this secret in Cloudflare first. Never pass the key to Terraform. Avoid separate Wrangler deployments once Terraform manages traffic.

## Worker recovery

Only import into an empty state after confirming the backend and workspace. Use the immutable Worker ID, the version receiving traffic and its deployment ID from Cloudflare.

```sh
terraform -chdir=terraform/worker import cloudflare_worker.this "$TF_VAR_account_id/$WORKER_ID"
terraform -chdir=terraform/worker import cloudflare_worker_version.this "$TF_VAR_account_id/$WORKER_ID/$VERSION_ID"
terraform -chdir=terraform/worker import cloudflare_workers_deployment.this "$TF_VAR_account_id/profile-lastfm/$DEPLOYMENT_ID"
```

On import, Cloudflare reports the binding as `secret_text`. Switching to `inherit` requires a one-time version and deployment replacement even when the bundle matches. Review that change separately.
