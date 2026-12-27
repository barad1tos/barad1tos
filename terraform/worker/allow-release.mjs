import { readFileSync } from "node:fs";
import process from "node:process";
import { json } from "node:stream/consumers";
import { isDeepStrictEqual } from "node:util";

/**
 * @param {unknown} plan
 * @param {string} bundle
 */
function isWorkerRelease(plan, bundle) {
  if (!plan || typeof plan !== "object" || !("resource_changes" in plan)) return false;
  const changes = plan.resource_changes;
  if (!Array.isArray(changes) || changes.length !== 3) return false;

  const resources = new Map(changes.map(({ address, change }) => [address, change]));
  const worker = resources.get("cloudflare_worker.this");
  const version = resources.get("cloudflare_worker_version.this");
  const deployment = resources.get("cloudflare_workers_deployment.this");
  if (
    !isDeepStrictEqual(worker?.actions, ["no-op"]) ||
    worker.before.name !== "profile-lastfm" ||
    typeof worker.before.id !== "string" ||
    !worker.before.id
  )
    return false;

  const replace = ["create", "delete"];
  if (!isDeepStrictEqual(version?.actions, replace) || !isDeepStrictEqual(deployment?.actions, replace)) return false;

  const previous = deployment.before;
  if (
    version.before.worker_id !== worker.before.id ||
    previous.script_name !== worker.before.name ||
    previous.versions.length !== 1 ||
    !version.before.id ||
    previous.versions[0].version_id !== version.before.id
  )
    return false;

  const { worker_id, main_module, modules, bindings } = version.after;
  if (
    worker_id !== worker.before.id ||
    main_module !== "widget.js" ||
    modules.length !== 1 ||
    modules[0].name !== main_module ||
    modules[0].content_type !== "application/javascript+module" ||
    modules[0].content_base64 !== bundle
  )
    return false;

  if (
    bindings.length !== 1 ||
    bindings[0].name !== "LASTFM_API_KEY" ||
    bindings[0].type !== "inherit" ||
    bindings[0].text != null
  )
    return false;

  // Terraform learns the new version ID only when Cloudflare creates it.
  const { script_name, strategy, versions } = deployment.after;
  return (
    script_name === worker.before.name &&
    strategy === "percentage" &&
    versions.length === 1 &&
    versions[0].percentage === 100 &&
    deployment.after_unknown.versions[0].version_id === true
  );
}

try {
  const plan = await json(process.stdin);
  const bundle = readFileSync(process.argv[2], "base64");
  if (!isWorkerRelease(plan, bundle)) process.exitCode = 1;
} catch {
  // Parser errors can contain private plan data. Let the workflow report the rejection.
  process.exitCode = 1;
}
