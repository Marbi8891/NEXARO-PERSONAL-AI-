const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { getGitOverview } = require("../../electron/git-service.cjs");

function git(root, args) {
  execFileSync("git", args, { cwd: root, stdio: "ignore" });
}

test("returns a read-only overview for the selected repository", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-git-"));
  try {
    git(root, ["init", "-q"]);
    git(root, ["config", "user.name", "NEXARO test"]);
    git(root, ["config", "user.email", "nexaro-test@example.invalid"]);
    await fs.writeFile(path.join(root, "tracked.txt"), "initial\n");
    git(root, ["add", "tracked.txt"]);
    git(root, ["commit", "-q", "-m", "initial commit"]);
    await fs.writeFile(path.join(root, "tracked.txt"), "changed\n");
    await fs.writeFile(path.join(root, "new.txt"), "untracked\n");

    const result = await getGitOverview(root);
    assert.equal(result.isRepository, true);
    assert.match(result.status, /tracked\.txt/);
    assert.match(result.status, /new\.txt/);
    assert.match(result.diffStat, /tracked\.txt/);
    assert.match(result.recentCommits, /initial commit/);
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});

test("rejects a workspace that is not a Git repository", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-not-git-"));
  try {
    await assert.rejects(getGitOverview(root), /not a git repository/i);
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});
