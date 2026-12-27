#!/usr/bin/env bash
set -euo pipefail

terraform fmt -check -recursive terraform
for root in terraform/bootstrap terraform/worker; do
  (
    # Keep validation independent of the R2 backend initialized for live plans.
    export TF_DATA_DIR="$PWD/$root/.terraform/prek"
    terraform -chdir="$root" init -backend=false -input=false -lockfile=readonly
    terraform -chdir="$root" validate
    if [[ "$root" == terraform/bootstrap ]]; then
      terraform -chdir="$root" test
    fi
  )
done
tflint --chdir=terraform --recursive \
  --enable-rule=terraform_naming_convention \
  --enable-rule=terraform_documented_variables \
  --enable-rule=terraform_documented_outputs
