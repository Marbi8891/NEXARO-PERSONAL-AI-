"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { approvalOptions, confirmPatchAndApply } = require("../../electron/patch-approval.cjs");

function patch() {
  return {
    summary: "Actualizar el servicio",
    patch_hash: "a".repeat(64),
    patch: {
      operations: [
        { operation: "modify", path: "src/main.py" },
        { operation: "delete", path: "old.py" },
      ],
    },
    diff: "--- a/src/main.py\n+++ b/src/main.py\n+print('ok')\n",
  };
}

test("approval dialog shows operation paths, diff and exact hash", () => {
  const options = approvalOptions(patch());
  assert.equal(options.title, "Aprobar cambios de código");
  assert.match(options.detail, /MODIFICAR  src\/main.py/);
  assert.match(options.detail, /BORRAR  old.py/);
  assert.match(options.detail, new RegExp("a".repeat(64)));
  assert.match(options.detail, /print\('ok'\)/);
  assert.equal(options.defaultId, 1);
  assert.equal(options.cancelId, 1);
});

test("cancel never calls backend approval or apply", async () => {
  const calls = [];
  const result = await confirmPatchAndApply({
    dialog: { showMessageBox: async () => ({ response: 1 }) },
    patch: patch(),
    approve: async () => calls.push("approve"),
    apply: async () => calls.push("apply"),
  });
  assert.deepEqual(result, { approved: false, cancelled: true });
  assert.deepEqual(calls, []);
});

test("approval and apply use the same exact PatchSet hash", async () => {
  const calls = [];
  const result = await confirmPatchAndApply({
    dialog: { showMessageBox: async () => ({ response: 0 }) },
    patch: patch(),
    approve: async (hash) => calls.push(["approve", hash]),
    apply: async (hash) => {
      calls.push(["apply", hash]);
      return { status: "applied" };
    },
  });
  assert.deepEqual(calls, [
    ["approve", "a".repeat(64)],
    ["apply", "a".repeat(64)],
  ]);
  assert.deepEqual(result, { status: "applied" });
});

test("malformed PatchSet is rejected before showing a dialog", async () => {
  let shown = false;
  await assert.rejects(
    confirmPatchAndApply({
      dialog: { showMessageBox: async () => { shown = true; return { response: 0 }; } },
      patch: { patch_hash: "x", patch: {} },
      approve: async () => {},
      apply: async () => {},
    }),
    /no contiene los datos/,
  );
  assert.equal(shown, false);
});
