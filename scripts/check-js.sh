#!/usr/bin/env bash
set -euo pipefail

types=$(mktemp -d "${TMPDIR:-/tmp}/barad1tos-js-types.XXXXXX")
trap 'rm -rf -- "$types"' EXIT

# Make the hook's Node types visible to Wrangler without installing in the checkout.
node_types=$(node -p 'require("node:path").resolve(require.resolve("@types/node/package.json"), "../..")')
mkdir "$types/node_modules" "$types/runtime"
ln -s "$node_types" "$types/node_modules/@types"
WRANGLER_SEND_METRICS=false wrangler types "$types/runtime/worker.d.ts" --cwd "$types" \
  --config "$PWD/worker/wrangler.jsonc" --include-env=false

# Workers and Node declare overlapping globals. Check them separately.
check=(tsc --allowJs --checkJs --noEmit --target es2024 --lib es2024 --module nodenext)
"${check[@]}" --strict --typeRoots "$types/runtime" "$types/runtime/worker.d.ts" worker/widget.mjs
"${check[@]}" --types node --typeRoots "$node_types" scripts/*.mjs terraform/worker/*.mjs worker/*.test.mjs
