const { spawn } = require("node:child_process");
const fs = require("node:fs/promises");
const path = require("node:path");

const COMMAND_TIMEOUT_MS = 10000;
const MAX_OUTPUT_BYTES = 256 * 1024;

function runGit(workspaceRoot, args) {
  return new Promise((resolve, reject) => {
    const child = spawn("git", args, {
      cwd: workspaceRoot,
      windowsHide: true,
      shell: false,
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    let outputBytes = 0;
    let settled = false;
    let timedOut = false;
    const finishError = (error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      reject(error);
    };
    const collect = (target, chunk) => {
      outputBytes += chunk.length;
      if (outputBytes > MAX_OUTPUT_BYTES) {
        child.kill();
        finishError(new Error("La salida de Git supera el límite permitido."));
        return target;
      }
      return target + chunk.toString("utf8");
    };
    const timeout = setTimeout(() => {
      timedOut = true;
      child.kill();
    }, COMMAND_TIMEOUT_MS);
    child.stdout.on("data", (chunk) => { stdout = collect(stdout, chunk); });
    child.stderr.on("data", (chunk) => { stderr = collect(stderr, chunk); });
    child.on("error", (error) => finishError(new Error("No se pudo iniciar Git: " + error.message)));
    child.on("close", (code) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      if (timedOut) return reject(new Error("Git superó el tiempo máximo de ejecución."));
      if (code !== 0) return reject(new Error(stderr.trim() || "Git terminó con código " + code + "."));
      resolve(stdout.trimEnd());
    });
  });
}

async function getGitOverview(workspaceRoot) {
  const root = await fs.realpath(workspaceRoot);
  const gitRoot = await runGit(root, ["rev-parse", "--show-toplevel"]);
  if (path.resolve(gitRoot) !== root) {
    throw new Error("El workspace debe ser la raíz del repositorio Git.");
  }
  const [status, diffStat, recentCommits] = await Promise.all([
    runGit(root, ["status", "--short", "--branch"]),
    runGit(root, ["diff", "--stat"]),
    runGit(root, ["log", "-5", "--oneline", "--decorate"]),
  ]);
  return { isRepository: true, status, diffStat, recentCommits };
}

module.exports = { getGitOverview };
