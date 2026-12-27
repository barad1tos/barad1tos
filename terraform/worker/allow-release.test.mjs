import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { execPath } from "node:process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const guard = fileURLToPath(new URL("./allow-release.mjs", import.meta.url));

const bundle = fileURLToPath(new URL("../../worker/widget.mjs", import.meta.url));
const content = readFileSync(bundle, "base64");

function release() {
  const worker = {
    actions: ["no-op"],
    before: { name: "profile-lastfm", id: "existing" },
  };
  const version = {
    before: { worker_id: "existing", id: "previous" },
    actions: ["create", "delete"],
    after: {
      worker_id: "existing",
      main_module: "widget.js",
      modules: [{ name: "widget.js", content_type: "application/javascript+module", content_base64: content }],
      bindings: [{ name: "LASTFM_API_KEY", type: "inherit" }],
    },
  };
  const deployment = {
    before: { script_name: "profile-lastfm", versions: [{ version_id: "previous" }] },
    actions: ["create", "delete"],
    after: { script_name: "profile-lastfm", strategy: "percentage", versions: [{ percentage: 100 }] },
    after_unknown: { versions: [{ version_id: true }] },
  };
  const changes = [
    { address: "cloudflare_worker.this", change: worker },
    { address: "cloudflare_worker_version.this", change: version },
    { address: "cloudflare_workers_deployment.this", change: deployment },
  ];
  return { worker, version, deployment, changes };
}

function checkPlan(input, expectedStatus) {
  const result = spawnSync(execPath, [guard, bundle], { input, encoding: "utf8" });
  assert.equal(result.status, expectedStatus);
  assert.equal(result.stdout, "");
  assert.equal(result.stderr, "");
}

test("only a new version of the existing Worker and its deployment may ship", () => {
  checkPlan(JSON.stringify({ resource_changes: release().changes.reverse() }), 0);
});

test("read a plan larger than a single pipe buffer", () => {
  const plan = { metadata: "x".repeat(512 * 1024), resource_changes: release().changes };
  checkPlan(JSON.stringify(plan), 0);
});

test("reject incomplete input without logging plan data", () => {
  checkPlan('{"sensitive":"private data"', 1);
  checkPlan("null", 1);
  checkPlan('"private data"', 1);
  checkPlan("{}", 1);
  checkPlan('{"resource_changes":null}', 1);
});

const invalidChanges = {
  "extra resource": ({ changes }) => changes.push({ address: "cloudflare_r2_bucket.state" }),
  "missing deployment": ({ changes }) => changes.pop(),
  "modified Worker": ({ worker }) => (worker.actions = ["update"]),
  "different Worker": ({ version }) => (version.after.worker_id = "other"),
  "different previous Worker": ({ version }) => (version.before.worker_id = "other"),
  "different previous script": ({ deployment }) => (deployment.before.script_name = "other"),
  "unexpected live version": ({ deployment }) => (deployment.before.versions[0].version_id = "other"),
  "different build": ({ version }) => (version.after.modules[0].content_base64 = "b3RoZXI="),
  "destroy before create": ({ version }) => version.actions.reverse(),
  "different module": ({ version }) => (version.after.main_module = "other.js"),
  "missing secret": ({ version }) => version.after.bindings.pop(),
  "replaced secret": ({ version }) => (version.after.bindings[0].type = "secret_text"),
  "extra binding": ({ version }) => version.after.bindings.push({ name: "BUCKET", type: "r2_bucket" }),
  "different script": ({ deployment }) => (deployment.after.script_name = "other"),
  "old version": ({ deployment }) => (deployment.after_unknown.versions[0].version_id = false),
  "partial rollout": ({ deployment }) => (deployment.after.versions[0].percentage = 90),
  "split traffic": ({ deployment }) => deployment.after.versions.push({ percentage: 0 }),
};

for (const [name, mutate] of Object.entries(invalidChanges)) {
  test(`reject ${name}`, () => {
    const plan = release();
    mutate(plan);
    checkPlan(JSON.stringify({ resource_changes: plan.changes }), 1);
  });
}
