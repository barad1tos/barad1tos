# Last.fm Worker

[widget.mjs](widget.mjs) renders the profile SVG. Keep [wrangler.jsonc](wrangler.jsonc)
valid JSON so Terraform can read the same settings as Wrangler. The Worker inherits
`LASTFM_API_KEY` in Cloudflare. Keep it out of Git and Terraform.

## Local checks

Run `prek run --all-files` at the repository root with prek 0.6.2, Go, Python
3.12, ShellCheck and Node.js 24.x from 24.23.0 or Node.js 26.7.0 or later.
Prek installs pinned versions of the other tools in its cache. Gitleaks scans
the staged diff even during a full run.

- `prek run node-test --all-files --verbose` requires 100% line, branch and
  function coverage, including JavaScript the tests never import.
- `prek run check-js --all-files` checks Worker and Node.js types separately.
- `prek run wrangler-dry-run --all-files` builds the Worker locally without deploying.

## Releases

The [workflow](../.github/workflows/deploy-worker.yml) checks every PR to main
without production credentials. After a merge that changes Worker files or the
workflow, the production job receives the verified bundle, checksum and source
map. Editing this README alone neither starts nor invalidates a deployment.

Production is restricted to main. It checks out a pinned revision of the private
infrastructure repository. The read-only `INFRASTRUCTURE_DEPLOY_KEY` grants access
to that repository. Sparse checkout limits the working tree to the Terraform
root at `workers/profile-lastfm/` and its shared module at `modules/cloudflare-worker/`
from the same commit.

Review the infrastructure change and pin the full commit SHA in the workflow.
If the change moves resources in state, pause releases and complete the moves
separately. Verify an empty plan at the new SHA before merging the workflow
update. Resume releases once the production check passes.

Terraform validates the configuration and runs mock tests against the downloaded
bundle before the live plan. Only the plan and release step receives Cloudflare
and R2 credentials. It uses the existing `profile-lastfm/terraform.tfstate` key
in the private Worker bucket.

An empty plan skips apply. Workflow-only changes must yield an empty plan.
For Worker changes, the release guard permits only a new version with the
verified bundle, the inherited secret and a deployment routing all traffic to it.
A final check requests the public SVG. Keep state and plans out of artifacts.
