const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const {
  CREDENTIAL_FILE,
  assertSecureStorageAvailable,
  saveDeviceCredential,
  readDeviceCredential,
  clearDeviceCredential,
} = require("../../electron/device-credential.cjs");

function fakeStorage(backend = "dpapi", available = true) {
  return {
    isEncryptionAvailable: () => available,
    getSelectedStorageBackend: () => backend,
    encryptString: (value) => Buffer.from("encrypted:" + Buffer.from(value).toString("base64")),
    decryptString: (value) => {
      const raw = value.toString("utf8");
      if (!raw.startsWith("encrypted:")) throw new Error("tampered");
      return Buffer.from(raw.slice("encrypted:".length), "base64").toString("utf8");
    },
  };
}

test("requires encrypted storage and DPAPI on Windows", () => {
  assert.doesNotThrow(() => assertSecureStorageAvailable(fakeStorage("dpapi"), "win32"));
  assert.throws(() => assertSecureStorageAvailable(fakeStorage("basic_text"), "win32"), /DPAPI/);
  assert.throws(() => assertSecureStorageAvailable(fakeStorage("basic_text"), "linux"), /almacén cifrado/);
  assert.throws(() => assertSecureStorageAvailable(fakeStorage("dpapi", false), "win32"), /no está disponible/);
});

test("stores the device token encrypted and reads it only in the main process", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-device-credential-"));
  const token = "nxr_d_test-secret-device-token-256bits";
  try {
    assert.deepEqual(await saveDeviceCredential(root, token, fakeStorage()), { saved: true });
    const onDisk = await fs.readFile(path.join(root, CREDENTIAL_FILE), "utf8");
    assert.equal(onDisk.includes(token), false);
    assert.equal(await readDeviceCredential(root, fakeStorage()), token);
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});

test("rejects malformed credentials before writing", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-device-credential-"));
  try {
    await assert.rejects(saveDeviceCredential(root, "plain-text-secret", fakeStorage()), /no válida/);
    await assert.rejects(saveDeviceCredential(root, "nxr_d_short", fakeStorage()), /no válida/);
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});

test("returns null when no device is paired and removes a stored credential", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-device-credential-"));
  try {
    assert.equal(await readDeviceCredential(root, fakeStorage()), null);
    await saveDeviceCredential(root, "nxr_d_test-secret-device-token-256bits", fakeStorage());
    assert.deepEqual(await clearDeviceCredential(root), { cleared: true });
    assert.equal(await readDeviceCredential(root, fakeStorage()), null);
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});

test("does not return plaintext when the encrypted file is damaged", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "nexaro-device-credential-"));
  try {
    await fs.writeFile(path.join(root, CREDENTIAL_FILE), "not-encrypted");
    await assert.rejects(readDeviceCredential(root, fakeStorage()), /No se pudo descifrar/);
  } finally {
    await fs.rm(root, { recursive: true, force: true });
  }
});
