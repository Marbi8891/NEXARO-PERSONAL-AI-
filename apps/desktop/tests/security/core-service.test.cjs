const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const {
  DEFAULT_CORE_URL,
  normalizeCoreBaseUrl,
  readCoreSettings,
  saveCoreSettings,
  checkCoreHealth,
} = require("../../electron/core-service.cjs");

test("accepts only plain HTTP on the IPv4 loopback address", () => {
  assert.equal(normalizeCoreBaseUrl("http://127.0.0.1:8001/"), "http://127.0.0.1:8001");
  for (const value of [
    "https://127.0.0.1:8001",
    "http://localhost:8001",
    "http://127.0.0.1.evil.test:8001",
    "http://192.168.1.10:8001",
    "http://127.0.0.1:8001/admin",
    "http://user:pass@127.0.0.1:8001",
    "http://127.0.0.1:8001/?token=x",
    "",
    null,
  ]) {
    assert.throws(() => normalizeCoreBaseUrl(value));
  }
});

test("loads the default endpoint when no settings file exists", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-core-settings-"));
  try {
    assert.deepEqual(await readCoreSettings(root), { baseUrl: DEFAULT_CORE_URL });
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});

test("saves and reloads a validated local endpoint", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-core-settings-"));
  try {
    assert.deepEqual(await saveCoreSettings(root, "http://127.0.0.1:8010/"), {
      baseUrl: "http://127.0.0.1:8010",
    });
    assert.deepEqual(await readCoreSettings(root), { baseUrl: "http://127.0.0.1:8010" });
    await assert.rejects(saveCoreSettings(root, "http://192.168.1.5:8001"));
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});

test("checks only the unauthenticated liveness endpoint", async () => {
  let requestedUrl;
  let requestOptions;
  const result = await checkCoreHealth("http://127.0.0.1:8001", async (url, options) => {
    requestedUrl = url;
    requestOptions = options;
    return { ok: true, status: 200, json: async () => ({ status: "ok" }) };
  });
  assert.equal(requestedUrl, "http://127.0.0.1:8001/api/health/live");
  assert.equal(requestOptions.method, "GET");
  assert.equal(requestOptions.redirect, "error");
  assert.deepEqual(result, { connected: true, status: "ok", baseUrl: "http://127.0.0.1:8001" });
});

test("rejects unsuccessful and malformed health responses", async () => {
  await assert.rejects(
    checkCoreHealth("http://127.0.0.1:8001", async () => ({
      ok: false, status: 503, json: async () => ({ status: "ok" }),
    })),
    /HTTP 503/,
  );
  await assert.rejects(
    checkCoreHealth("http://127.0.0.1:8001", async () => ({
      ok: true, status: 200, json: async () => ({ status: "degraded" }),
    })),
    /no confirmó/,
  );
  await assert.rejects(
    checkCoreHealth("http://127.0.0.1:8001", async () => { throw new Error("network"); }),
    /No se pudo conectar/,
  );
});
