const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {
  validateRelativePath,
  resolveExistingPath,
  resolveWritePath,
  writeWorkspaceFileSafely,
} = require("../../electron/workspace-security.cjs");

test("rejects parent traversal and absolute paths", () => {
  assert.throws(() => validateRelativePath("../outside.txt"), /sale del workspace/);
  assert.throws(() => validateRelativePath("folder/../../outside.txt"), /sale del workspace/);
  assert.throws(() => validateRelativePath("C:\\Windows\\win.ini"), /relativa al workspace/);
  assert.throws(() => validateRelativePath("/etc/passwd"), /relativa al workspace/);
});

test("resolves files and writable paths inside the workspace", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-"));
  try {
    fs.mkdirSync(path.join(root, "src"));
    fs.writeFileSync(path.join(root, "src", "main.py"), "print('hello')");
    assert.equal(resolveExistingPath(root, "src/main.py"), fs.realpathSync(path.join(root, "src", "main.py")));
    assert.equal(resolveWritePath(root, "src/new.py"), path.join(root, "src", "new.py"));
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("rejects writes through a final symlink and directory targets", (context) => {
  if (process.platform === "win32") {
    context.skip("Creating symlinks may require elevated privileges on Windows.");
    return;
  }
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-target-"));
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-out-"));
  try {
    fs.writeFileSync(path.join(outside, "secret.txt"), "secret");
    fs.symlinkSync(path.join(outside, "secret.txt"), path.join(root, "linked.txt"));
    fs.mkdirSync(path.join(root, "directory"));
    assert.throws(() => resolveWritePath(root, "linked.txt"), /sobrescribir archivos normales/);
    assert.throws(() => resolveWritePath(root, "directory"), /sobrescribir archivos normales/);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});

test("rejects writes through symlinked directories that leave the workspace", (context) => {
  if (process.platform === "win32") {
    context.skip("Creating directory symlinks may require elevated privileges on Windows.");
    return;
  }
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-root-"));
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-out-"));
  try {
    fs.symlinkSync(outside, path.join(root, "escape"), "dir");
    assert.throws(() => resolveExistingPath(root, "escape"), /fuera del workspace/);
    assert.throws(() => resolveWritePath(root, "escape/new.txt"), /workspace/);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});

test("writes and atomically replaces a normal workspace file", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-atomic-"));
  try {
    fs.mkdirSync(path.join(root, "src"));
    fs.writeFileSync(path.join(root, "src", "app.py"), "old");
    await writeWorkspaceFileSafely(root, "src/app.py", "new content");
    assert.equal(fs.readFileSync(path.join(root, "src", "app.py"), "utf8"), "new content");
    await writeWorkspaceFileSafely(root, "src/new.py", "created");
    assert.equal(fs.readFileSync(path.join(root, "src", "new.py"), "utf8"), "created");
    assert.deepEqual(fs.readdirSync(path.join(root, "src")).sort(), ["app.py", "new.py"]);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("does not follow a final symlink and preserves the external target", async (context) => {
  if (process.platform === "win32") {
    context.skip("Creating symlinks may require elevated privileges on Windows.");
    return;
  }
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-atomic-link-"));
  const outside = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-atomic-out-"));
  try {
    const externalFile = path.join(outside, "secret.txt");
    fs.writeFileSync(externalFile, "secret");
    fs.symlinkSync(externalFile, path.join(root, "linked.txt"));
    await assert.rejects(writeWorkspaceFileSafely(root, "linked.txt", "overwritten"), /sobrescribir archivos normales/);
    assert.equal(fs.readFileSync(externalFile, "utf8"), "secret");
    assert.equal(fs.lstatSync(path.join(root, "linked.txt")).isSymbolicLink(), true);
    assert.deepEqual(fs.readdirSync(root), ["linked.txt"]);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
    fs.rmSync(outside, { recursive: true, force: true });
  }
});

test("rejects directory targets without leaving temporary files", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-atomic-dir-"));
  try {
    fs.mkdirSync(path.join(root, "folder"));
    await assert.rejects(writeWorkspaceFileSafely(root, "folder", "invalid"), /sobrescribir archivos normales/);
    assert.deepEqual(fs.readdirSync(root), ["folder"]);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("cleans up the temporary file when the destination parent is missing", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nexaro-ide-atomic-error-"));
  try {
    await assert.rejects(writeWorkspaceFileSafely(root, "missing/file.txt", "content"));
    assert.deepEqual(fs.readdirSync(root), []);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});
