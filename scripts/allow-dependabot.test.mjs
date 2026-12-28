import assert from "node:assert/strict";
import { test } from "node:test";
import { canMerge } from "./allow-dependabot.mjs";

function candidate() {
  const run = (name, slug, conclusion = "SUCCESS") => ({ name, conclusion, checkSuite: { app: { slug } } });
  const checks = [
    run("Verify Worker", "github-actions"),
    run("Deploy Worker", "github-actions", "SKIPPED"),
    run("GitGuardian Security Checks", "gitguardian"),
    run("Sourcery review", "sourcery-ai"),
    { state: "SUCCESS" },
  ];
  const rollup = { state: "SUCCESS", contexts: { totalCount: checks.length, nodes: checks } };
  const pull = {
    number: 123,
    author: { login: "dependabot" },
    isCrossRepository: false,
    isDraft: false,
    baseRefOid: "main",
    headRefOid: "tested",
    mergeStateStatus: "CLEAN",
    reviewDecision: null,
    reviewRequests: { totalCount: 0 },
    latestReviews: { totalCount: 1, nodes: [{ state: "COMMENTED" }] },
    reviewThreads: { totalCount: 1, nodes: [{ isResolved: true }] },
    commits: { totalCount: 1, nodes: [{ commit: { oid: "tested", statusCheckRollup: rollup } }] },
  };
  const file = {
    filename: ".github/workflows/deploy-worker.yml",
    status: "modified",
    additions: 1,
    deletions: 1,
    patch: `@@ -1 +1 @@
-      - uses: actions/checkout@${"a".repeat(40)} # v7.0.1
+      - uses: actions/checkout@${"b".repeat(40)} # v8.0.0`,
  };
  const diff = { ahead_by: 1, behind_by: 0, files: [file] };
  const verified = new Set([`actions/checkout@${"b".repeat(40)}`]);
  return { pull, rollup, checks, diff, file, verified };
}

test("allow green SHA updates across workflows, including major versions", () => {
  const { pull, diff, file, verified } = candidate();
  diff.files.push({ ...file, filename: ".github/workflows/dependabot-auto-merge.yml" });
  assert.ok(canMerge(pull, diff, "main", "tested", verified));
});

const blocked = {
  "human author": ({ pull }) => (pull.author = {}),
  fork: ({ pull }) => (pull.isCrossRepository = true),
  draft: ({ pull }) => (pull.isDraft = true),
  "updated head": ({ pull }) => (pull.headRefOid = "new"),
  "updated main": ({ pull }) => (pull.baseRefOid = "new"),
  "stale checks": ({ pull }) => (pull.commits.nodes[0].commit.oid = "old"),
  "behind main": ({ diff }) => diff.behind_by++,
  "extra commit": ({ pull }) => pull.commits.totalCount++,
  "merge conflict": ({ pull }) => (pull.mergeStateStatus = "DIRTY"),
  "requested review": ({ pull }) => pull.reviewRequests.totalCount++,
  "requested changes": ({ pull }) => (pull.latestReviews.nodes[0].state = "CHANGES_REQUESTED"),
  "open thread": ({ pull }) => (pull.reviewThreads.nodes[0].isResolved = false),
  "incomplete reviews": ({ pull }) => pull.latestReviews.totalCount++,
  "missing rollup": ({ pull }) => (pull.commits.nodes[0].commit.statusCheckRollup = null),
  "pending CI": ({ rollup }) => (rollup.state = "PENDING"),
  "incomplete checks": ({ rollup }) => rollup.contexts.totalCount++,
  "skipped verification": ({ checks }) => (checks[0].conclusion = "SKIPPED"),
  "failed deploy": ({ checks }) => (checks[1].conclusion = "FAILURE"),
  "wrong check source": ({ checks }) => (checks[2].checkSuite.app.slug = "other"),
  "missing review check": ({ checks }) => (checks[3].name = "Other"),
  "failed status": ({ checks }) => (checks[4].state = "FAILURE"),
  "no files": ({ diff }) => (diff.files = []),
  "other file": ({ file }) => (file.filename = "worker/widget.mjs"),
  "new workflow": ({ file }) => (file.status = "added"),
  "missing patch": ({ file }) => (file.patch = null),
  "incomplete pair": ({ file }) => (file.patch = file.patch.split("\n+")[0]),
  "truncated patch": ({ file }) => file.additions++,
  "changed action": ({ file }) => (file.patch = file.patch.replace("actions/checkout", "other/checkout")),
  "unpinned version": ({ file }) => (file.patch = file.patch.replace("b".repeat(40), "v8")),
  "untested deployment pin": ({ verified }) => verified.clear(),
  "untested merge workflow pin": ({ file, verified }) => {
    file.filename = ".github/workflows/dependabot-auto-merge.yml";
    verified.clear();
  },
  "version comment only": ({ file }) => (file.patch = file.patch.replace("a".repeat(40), "b".repeat(40))),
  "additional command": ({ file }) => {
    file.patch += "\n+      - run: echo unexpected";
    file.additions++;
  },
};

for (const [reason, change] of Object.entries(blocked)) {
  test(`block ${reason}`, () => {
    const input = candidate();
    change(input);
    assert.equal(canMerge(input.pull, input.diff, "main", "tested", input.verified), false);
  });
}
