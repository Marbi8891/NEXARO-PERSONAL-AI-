const fs = require("node:fs/promises");
const path = require("node:path");
const { randomUUID } = require("node:crypto");

const DEFAULT_CORE_URL = "http://127.0.0.1:8001";
const HEALTH_TIMEOUT_MS = 3000;

function normalizeCoreBaseUrl(value) {
  if (typeof value !== "string" || value.length > 200) {
    throw new Error("Introduce una dirección local válida.");
  }
  let parsed;
  try {
    parsed = new URL(value.trim());
  } catch {
    throw new Error("La dirección de NEXARO Core no es válida.");
  }
  if (
    parsed.protocol !== "http:" ||
    parsed.hostname !== "127.0.0.1" ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== "/" ||
    parsed.search ||
    parsed.hash
  ) {
    throw new Error("Por seguridad, NEXARO IDE solo admite una dirección HTTP en 127.0.0.1, sin rutas adicionales.");
  }
  return parsed.origin;
}

async function readCoreSettings(userDataPath) {
  const settingsPath = path.join(userDataPath, "nexaro-core.json");
  try {
    const raw = await fs.readFile(settingsPath, "utf8");
    const settings = JSON.parse(raw);
    return { baseUrl: normalizeCoreBaseUrl(settings.baseUrl) };
  } catch (error) {
    if (error.code === "ENOENT") return { baseUrl: DEFAULT_CORE_URL };
    // A corrupt or tampered settings file must not disable the desktop app.
    return { baseUrl: DEFAULT_CORE_URL };
  }
}

async function saveCoreSettings(userDataPath, baseUrl) {
  const normalized = normalizeCoreBaseUrl(baseUrl);
  await fs.mkdir(userDataPath, { recursive: true });
  const settingsPath = path.join(userDataPath, "nexaro-core.json");
  const temporaryPath = path.join(userDataPath, ".nexaro-core-" + randomUUID() + ".tmp");
  try {
    await fs.writeFile(temporaryPath, JSON.stringify({ baseUrl: normalized }, null, 2), {
      encoding: "utf8",
      flag: "wx",
      mode: 0o600,
    });
    await fs.rename(temporaryPath, settingsPath);
  } catch (error) {
    await fs.rm(temporaryPath, { force: true }).catch(() => {});
    throw error;
  }
  return { baseUrl: normalized };
}

async function checkCoreHealth(baseUrl, fetchImpl = globalThis.fetch) {
  const normalized = normalizeCoreBaseUrl(baseUrl);
  if (typeof fetchImpl !== "function") throw new Error("La comprobación HTTP no está disponible.");
  let response;
  try {
    response = await fetchImpl(normalized + "/api/health/live", {
      method: "GET",
      headers: { Accept: "application/json" },
      redirect: "error",
      signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS),
    });
  } catch {
    throw new Error("No se pudo conectar con NEXARO AI Core en la dirección configurada.");
  }
  if (!response.ok) throw new Error("NEXARO AI Core respondió con HTTP " + response.status + ".");
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("NEXARO AI Core devolvió una respuesta no válida.");
  }
  if (!payload || payload.status !== "ok") {
    throw new Error("NEXARO AI Core no confirmó que el servicio esté activo.");
  }
  return { connected: true, status: "ok", baseUrl: normalized };
}

module.exports = {
  DEFAULT_CORE_URL,
  normalizeCoreBaseUrl,
  readCoreSettings,
  saveCoreSettings,
  checkCoreHealth,
};
