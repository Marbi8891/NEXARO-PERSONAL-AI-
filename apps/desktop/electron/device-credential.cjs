const fs = require("node:fs/promises");
const path = require("node:path");
const { randomUUID } = require("node:crypto");

const CREDENTIAL_FILE = "nexaro-device-credential.bin";
const CREDENTIAL_PREFIX = "nxr_d_";

function assertSecureStorageAvailable(safeStorage, platform = process.platform) {
  if (!safeStorage || typeof safeStorage.isEncryptionAvailable !== "function" || !safeStorage.isEncryptionAvailable()) {
    throw new Error("El almacenamiento seguro de credenciales no está disponible en este equipo.");
  }

  if (typeof safeStorage.getSelectedStorageBackend === "function") {
    const backend = safeStorage.getSelectedStorageBackend();
    if (backend === "basic_text" || backend === "plaintext") {
      throw new Error("Electron no dispone de un almacén cifrado. Configura el almacén seguro del sistema antes de vincular la cuenta.");
    }
    if (platform === "win32" && backend !== "dpapi") {
      throw new Error("En Windows, NEXARO IDE requiere el almacén DPAPI del sistema.");
    }
  }
}

function credentialPath(userDataPath) {
  return path.join(userDataPath, CREDENTIAL_FILE);
}

async function saveDeviceCredential(userDataPath, token, safeStorage) {
  assertSecureStorageAvailable(safeStorage);
  if (typeof token !== "string" || token.length < 20 || token.length > 4096 || !token.startsWith(CREDENTIAL_PREFIX)) {
    throw new Error("El Core devolvió una credencial de dispositivo no válida.");
  }

  const encrypted = safeStorage.encryptString(token);
  if (!Buffer.isBuffer(encrypted) || encrypted.length === 0) {
    throw new Error("No se pudo cifrar la credencial del dispositivo.");
  }

  await fs.mkdir(userDataPath, { recursive: true });
  const destination = credentialPath(userDataPath);
  const temporary = path.join(userDataPath, ".nexaro-device-" + randomUUID() + ".tmp");
  try {
    await fs.writeFile(temporary, encrypted, { flag: "wx", mode: 0o600 });
    await fs.rename(temporary, destination);
  } catch (error) {
    await fs.rm(temporary, { force: true }).catch(() => {});
    throw error;
  }
  return { saved: true };
}

async function readDeviceCredential(userDataPath, safeStorage) {
  const source = credentialPath(userDataPath);
  let encrypted;
  try {
    encrypted = await fs.readFile(source);
  } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }

  assertSecureStorageAvailable(safeStorage);
  try {
    const token = safeStorage.decryptString(encrypted);
    if (typeof token !== "string" || !token.startsWith(CREDENTIAL_PREFIX)) {
      throw new Error("invalid credential");
    }
    return token;
  } catch {
    throw new Error("No se pudo descifrar la credencial local. Desconecta este equipo y vuelve a vincularlo.");
  }
}

async function clearDeviceCredential(userDataPath) {
  await fs.rm(credentialPath(userDataPath), { force: true });
  return { cleared: true };
}

module.exports = {
  CREDENTIAL_FILE,
  assertSecureStorageAvailable,
  saveDeviceCredential,
  readDeviceCredential,
  clearDeviceCredential,
};
