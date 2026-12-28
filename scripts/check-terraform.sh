#!/usr/bin/env bash
set -euo pipefail

terraform fmt -check -recursive terraform
# Keep validation independent of the R2 backend initialized for live plans.
export TF_DATA_DIR="$PWD/terraform/worker/.terraform/prek"
terraform -chdir=terraform/worker init -backend=false -input=false -lockfile=readonly
terraform -chdir=terraform/worker validate
tflint --chdir=terraform --recursive \
  --enable-rule=terraform_naming_convention \
  --enable-rule=terraform_documented_variables \
  --enable-rule=terraform_documented_outputs
