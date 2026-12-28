const requiredChecks = new Map([
  ["Verify Worker", "github-actions"],
  ["GitGuardian Security Checks", "gitguardian"],
  ["Sourcery review", "sourcery-ai"],
]);

function green(rollup) {
  if (rollup?.state !== "SUCCESS") return false;
  const { nodes, totalCount } = rollup.contexts;
  if (nodes.length !== totalCount) return false;

  const missing = new Map(requiredChecks);
  for (const check of nodes) {
    if ("state" in check) {
      if (check.state !== "SUCCESS") return false;
      continue;
    }
    const source = check.checkSuite.app.slug;
    if (source === "github-actions" && check.name === "Deploy Worker" && check.conclusion === "SKIPPED") continue;
    if (check.conclusion !== "SUCCESS") return false;
    if (missing.get(check.name) === source) missing.delete(check.name);
  }
  return missing.size === 0;
}

const pin = /^[+-]( +(?:- )?uses: )([\w.-]+\/[\w.-]+)@([0-9a-f]{40}) # v\d+\.\d+\.\d+$/;

function pinsOnly({ filename, status, patch, additions, deletions }, verified) {
  if (status !== "modified" || !/^\.github\/workflows\/(deploy-worker|dependabot-auto-merge)\.yml$/.test(filename))
    return false;
  if (typeof patch !== "string" || !additions || additions !== deletions) return false;

  // Each removed pin must be replaced in place with the same action at the same indentation.
  const lines = patch.split("\n");
  let pairs = 0;
  for (const [index, line] of lines.entries()) {
    if (!line.startsWith("-")) continue;
    const next = lines[index + 1];
    const previous = pin.exec(line);
    if (!previous || !next?.startsWith("+")) return false;
    const update = pin.exec(next);
    if (!update || update[1] !== previous[1] || update[2] !== previous[2] || update[3] === previous[3]) return false;
    if (!verified.has(update[2] + "@" + update[3])) return false;
    pairs++;
  }
  return pairs === additions;
}

/** Require the tested Dependabot commit on the current main and complete, successful checks. */
export function canMerge(pull, diff, base, head, verified) {
  const { commits, latestReviews, reviewThreads } = pull;
  const { commit } = commits.nodes[0];
  return (
    pull.author.login === "dependabot" &&
    !pull.isCrossRepository &&
    !pull.isDraft &&
    pull.baseRefOid === base &&
    pull.headRefOid === head &&
    commit.oid === head &&
    commits.totalCount === 1 &&
    diff.ahead_by === 1 &&
    diff.behind_by === 0 &&
    pull.mergeStateStatus === "CLEAN" &&
    pull.reviewDecision !== "CHANGES_REQUESTED" &&
    pull.reviewRequests.totalCount === 0 &&
    latestReviews.totalCount === latestReviews.nodes.length &&
    latestReviews.nodes.every((review) => review.state !== "CHANGES_REQUESTED") &&
    reviewThreads.totalCount === reviewThreads.nodes.length &&
    reviewThreads.nodes.every((thread) => thread.isResolved) &&
    green(commit.statusCheckRollup) &&
    diff.files.length > 0 &&
    diff.files.every((file) => pinsOnly(file, verified))
  );
}
