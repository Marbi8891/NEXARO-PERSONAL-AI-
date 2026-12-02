const test = require("node:test");
const assert = require("node:assert/strict");
const { buildDeviceApprovalUrl } = require("../../electron/device-approval.cjs");

const TOKEN = "A".repeat(43);

test("builds a local approval URL using the URL fragment", () => {
  assert.equal(
    buildDeviceApprovalUrl("http://127.0.0.1:8001", TOKEN),
    `http://127.0.0.1:8001/#/desktop-pairing/${TOKEN}`,
  );
});

test("rejects remote origins and malformed approval tokens", () => {
  for (const baseUrl of [
    "https://127.0.0.1:8001",
    "http://localhost:8001",
    "http://192.168.1.10:8001",
    "http://127.0.0.1:8001/path",
    "http://127.0.0.1:8001/?next=https://evil.example",
  ]) {
    assert.throws(() => buildDeviceApprovalUrl(baseUrl, TOKEN));
  }
  assert.throws(() => buildDeviceApprovalUrl("http://127.0.0.1:8001", "short"));
});
