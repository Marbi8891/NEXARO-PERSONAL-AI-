const { app, BrowserWindow, dialog, ipcMain, safeStorage, shell } = require("electron");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const { fileURLToPath } = require("node:url");
const { spawn } = require("node:child_process");
const { createHash } = require("node:crypto");
const { confirmPatchAndApply } = require("./patch-approval.cjs");
const { createWorkspaceState } = require("./workspace-state.cjs");
const { resolveExistingPath, resolveWritePath, writeWorkspaceFileSafely } = require("./workspace-security.cjs");
const { getGitOverview } = require("./git-service.cjs");
const { readCoreSettings, saveCoreSettings, checkCoreHealth } = require("./core-service.cjs");
const { buildDeviceApprovalUrl } = require("./device-approval.cjs");
const {
  assertSecureStorageAvailable,
  saveDeviceCredential,
  readDeviceCredential,
  clearDeviceCredential,
} = require("./device-credential.cjs");
const {
  MAX_CHAT_STREAM_BYTES,
  validateChatRequest,
  parseSseFrame,
} = require("./chat-service.cjs");

const MAX_FILE_BYTES = 1024 * 1024;
const MAX_COMMAND_CHARS = 8000;
const MAX_TERMINAL_OUTPUT = 1024 * 1024;
const COMMAND_TIMEOUT_MS = 120000;
let mainWindow;
const workspaceState = createWorkspaceState();
let pendingDevicePairing = null;
const activeChatStreams = new Map();

async function requestCoreJson(baseUrl, endpoint, options = {}) {
  const { maxResponseBytes = 1024 * 1024, timeoutMs = 5000, ...fetchOptions } = options;
  let response;
  try {
    response = await fetch(baseUrl + endpoint, {
      ...fetchOptions,
      headers: {
        Accept: "application/json",
        ...(fetchOptions.body ? { "Content-Type": "application/json" } : {}),
        ...(fetchOptions.headers ?? {}),
      },
      redirect: "error",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    throw new Error("No se pudo conectar con NEXARO AI Core.");
  }
  if (!response.ok) {
    let detail = "";
    try {
      const errorBytes = await response.arrayBuffer();
      if (errorBytes.byteLength <= 8192) {
        const payload = JSON.parse(new TextDecoder().decode(errorBytes));
        if (typeof payload.detail === "string") detail = payload.detail;
      }
    } catch {
      // Se conserva el error HTTP genérico si el backend no devuelve JSON.
    }
    if (response.status === 401) throw new Error(detail || "La solicitud de dispositivo no es válida o ha caducado.");
    if (response.status === 403) throw new Error(detail || "NEXARO AI Core rechazó la solicitud por origen o permisos.");
    throw new Error(detail || "NEXARO AI Core respondió con HTTP " + response.status + ".");
  }
  const declaredLength = Number(response.headers.get("content-length") || 0);
  if (declaredLength > maxResponseBytes) {
    throw new Error("La respuesta de NEXARO AI Core supera el tamaño permitido.");
  }
  try {
    const bytes = await response.arrayBuffer();
    if (bytes.byteLength > maxResponseBytes) {
      throw new Error("La respuesta de NEXARO AI Core supera el tamaño permitido.");
    }
    return JSON.parse(new TextDecoder().decode(bytes));
  } catch (error) {
    if (error instanceof Error && error.message.includes("supera el tamaño permitido")) throw error;
    throw new Error("NEXARO AI Core devolvió una respuesta no válida.");
  }
}

async function startDevicePairing(event) {
  assertTrustedSender(event);
  assertSecureStorageAvailable(safeStorage);
  const userDataPath = app.getPath("userData");
  if (await readDeviceCredential(userDataPath, safeStorage)) {
    throw new Error("Este equipo ya tiene una cuenta vinculada.");
  }
  if (pendingDevicePairing && Date.parse(pendingDevicePairing.expiresAt) > Date.now()) {
    await shell.openExternal(pendingDevicePairing.approvalUrl);
    return { expiresAt: pendingDevicePairing.expiresAt, browserOpened: true };
  }

  const settings = await readCoreSettings(userDataPath);
  const result = await requestCoreJson(settings.baseUrl, "/api/desktop/pairings", {
    method: "POST",
    headers: { "X-NEXARO-Desktop": "1" },
    body: JSON.stringify({ device_name: (os.hostname() || "NEXARO IDE").slice(0, 80) }),
  });
  if (
    typeof result.pairing_id !== "string" ||
    typeof result.verifier !== "string" ||
    typeof result.approval_token !== "string" ||
    !/^[A-Za-z0-9_-]{32,128}$/.test(result.approval_token) ||
    typeof result.expires_at !== "string"
  ) {
    throw new Error("NEXARO AI Core devolvió datos de autorización incompletos.");
  }

  const approvalUrl = buildDeviceApprovalUrl(settings.baseUrl, result.approval_token);
  pendingDevicePairing = {
    pairingId: result.pairing_id,
    verifier: result.verifier,
    expiresAt: result.expires_at,
    baseUrl: settings.baseUrl,
    approvalUrl,
    issuedToken: null,
  };
  try {
    await shell.openExternal(approvalUrl);
  } catch {
    pendingDevicePairing = null;
    throw new Error("No se pudo abrir el navegador para aprobar el dispositivo.");
  }
  return { expiresAt: result.expires_at, browserOpened: true };
}

async function pollDevicePairing(event) {
  assertTrustedSender(event);
  assertSecureStorageAvailable(safeStorage);
  const pending = pendingDevicePairing;
  if (!pending) throw new Error("No hay ninguna solicitud de emparejamiento pendiente.");
  if (Date.parse(pending.expiresAt) <= Date.now()) {
    pendingDevicePairing = null;
    return { status: "expired" };
  }

  if (pending.issuedToken) {
    await saveDeviceCredential(app.getPath("userData"), pending.issuedToken, safeStorage);
    pendingDevicePairing = null;
    return { status: "authorized" };
  }

  const result = await requestCoreJson(pending.baseUrl, "/api/desktop/pairings/consume", {
    method: "POST",
    headers: { "X-NEXARO-Desktop": "1" },
    body: JSON.stringify({ pairing_id: pending.pairingId, verifier: pending.verifier }),
  });
  if (result.status === "authorized") {
    if (typeof result.device_token !== "string" || !result.device_token.startsWith("nxr_d_")) {
      pendingDevicePairing = null;
      throw new Error("El Core no devolvió una credencial de dispositivo válida.");
    }
    pending.issuedToken = result.device_token;
    await saveDeviceCredential(app.getPath("userData"), pending.issuedToken, safeStorage);
    pendingDevicePairing = null;
    return { status: "authorized" };
  }
  if (["expired", "rejected", "consumed", "invalid"].includes(result.status)) {
    pendingDevicePairing = null;
  }
  return { status: result.status };
}

async function getDeviceStatus(event) {
  assertTrustedSender(event);
  try {
    assertSecureStorageAvailable(safeStorage);
  } catch (error) {
    return { storageAvailable: false, paired: false, error: error.message };
  }
  const token = await readDeviceCredential(app.getPath("userData"), safeStorage);
  if (!token) return { storageAvailable: true, paired: false, authenticated: false };

  try {
    const settings = await readCoreSettings(app.getPath("userData"));
    const identity = await requestCoreJson(settings.baseUrl, "/api/desktop/me", {
      method: "GET",
      headers: { Authorization: "Bearer " + token },
    });
    return {
      storageAvailable: true,
      paired: true,
      authenticated: true,
      email: identity.user?.email ?? null,
      scopes: Array.isArray(identity.scopes) ? identity.scopes : [],
    };
  } catch (error) {
    if (error.message.includes("no es válida") || error.message.includes("HTTP 401")) {
      return { storageAvailable: true, paired: true, authenticated: false };
    }
    return { storageAvailable: true, paired: true, authenticated: null, error: error.message };
  }
}

async function disconnectDevice(event) {
  assertTrustedSender(event);
  pendingDevicePairing = null;
  for (const stream of activeChatStreams.values()) stream.controller.abort();
  await clearDeviceCredential(app.getPath("userData"));
  return { disconnected: true };
}

async function cancelDevicePairing(event) {
  assertTrustedSender(event);
  pendingDevicePairing = null;
  return { cancelled: true };
}

async function getDeviceApiContext(event) {
  assertTrustedSender(event);
  const token = await readDeviceCredential(app.getPath("userData"), safeStorage);
  if (!token) throw new Error("Vincula una cuenta NEXARO antes de usar el chat.");
  const settings = await readCoreSettings(app.getPath("userData"));
  return { token, baseUrl: settings.baseUrl };
}

async function requestDeviceApi(event, endpoint, options = {}) {
  const { token, baseUrl } = await getDeviceApiContext(event);
  const headers = options.headers ?? {};
  return requestCoreJson(baseUrl, endpoint, {
    ...options,
    headers: {
      ...headers,
      Origin: baseUrl,
      Authorization: "Bearer " + token,
    },
  });
}

async function listRemoteWorkspaces(event) {
  return requestDeviceApi(event, "/api/workspaces", { method: "GET" });
}

async function createRemoteWorkspace(event, name, projectId = null) {
  return requestDeviceApi(event, "/api/workspaces", {
    method: "POST",
    body: JSON.stringify({ name, project_id: projectId }),
  });
}

async function listRemoteFiles(event, workspaceId, relativePath = "") {
  const query = relativePath ? "?path=" + encodeURIComponent(relativePath) : "";
  return requestDeviceApi(
    event,
    "/api/workspaces/" + encodeURIComponent(workspaceId) + "/files" + query,
    { method: "GET" },
  );
}

async function readRemoteFile(event, workspaceId, relativePath) {
  const query = "?path=" + encodeURIComponent(relativePath);
  return requestDeviceApi(
    event,
    "/api/workspaces/" + encodeURIComponent(workspaceId) + "/files/content" + query,
    { method: "GET", maxResponseBytes: 512 * 1024 },
  );
}

async function listProjectTemplates(event) {
  return requestDeviceApi(event, "/api/factory/templates", { method: "GET" });
}

async function previewProjectTemplate(event, templateId, version) {
  return requestDeviceApi(
    event,
    "/api/factory/templates/" + encodeURIComponent(templateId) + "/" + encodeURIComponent(version),
    { method: "GET", maxResponseBytes: 1024 * 1024 },
  );
}

async function instantiateProjectTemplate(event, templateId, version, name, projectId = null) {
  return requestDeviceApi(
    event,
    "/api/factory/templates/" + encodeURIComponent(templateId) + "/" +
      encodeURIComponent(version) + "/instantiate",
    {
      method: "POST",
      body: JSON.stringify({ name, project_id: projectId }),
      maxResponseBytes: 512 * 1024,
    },
  );
}

async function generateRemotePatch(event, workspaceId, prompt, paths = [], allowCloud = false) {
  assertTrustedSender(event);
  if (allowCloud) {
    const confirmation = await dialog.showMessageBox(mainWindow, {
      type: "warning",
      title: "Permitir proveedor cloud",
      message: "El contenido seleccionado del workspace puede enviarse a un proveedor cloud.",
      detail: "NEXARO enviará el texto de los archivos seleccionados y tu instrucción para generar una propuesta. No se enviará el token de este dispositivo.",
      buttons: ["Permitir y generar", "Cancelar"],
      defaultId: 1,
      cancelId: 1,
      noLink: true,
    });
    if (confirmation.response !== 0) return { cancelled: true };
  }
  return requestDeviceApi(
    event,
    "/api/workspaces/" + encodeURIComponent(workspaceId) + "/patches/generate",
    {
      method: "POST",
      body: JSON.stringify({ prompt, paths, allow_cloud: allowCloud }),
      timeoutMs: 180000,
      maxResponseBytes: 2 * 1024 * 1024,
    },
  );
}

async function proposeRemotePatch(event, workspaceId, summary, operation) {
  assertTrustedSender(event);
  if (
    !operation ||
    typeof operation.path !== "string" ||
    !["add", "modify", "delete"].includes(operation.operation)
  ) {
    throw new Error("La operación del archivo no es válida.");
  }
  if (operation.operation !== "delete" && typeof operation.content !== "string") {
    throw new Error("El contenido del archivo no es válido.");
  }
  if (
    ["modify", "delete"].includes(operation.operation) &&
    !/^[a-f0-9]{64}$/.test(operation.base_sha256 || "")
  ) {
    throw new Error("Falta el hash del archivo original.");
  }
  if (operation.operation === "add" && operation.base_sha256 != null) {
    throw new Error("Un archivo nuevo no puede tener hash base.");
  }
  const contentHash = operation.operation === "delete"
    ? null
    : createHash("sha256").update(operation.content, "utf8").digest("hex");
  const payload = {
    summary,
    operations: [{
      operation: operation.operation,
      path: operation.path,
      content: operation.operation === "delete" ? null : operation.content,
      content_sha256: contentHash,
      base_sha256: operation.base_sha256 ?? null,
      reason: operation.reason || "Edición realizada en NEXARO IDE",
    }],
  };
  return requestDeviceApi(
    event,
    "/api/workspaces/" + encodeURIComponent(workspaceId) + "/patches",
    {
      method: "POST",
      body: JSON.stringify(payload),
      maxResponseBytes: 2 * 1024 * 1024,
    },
  );
}

async function getRemotePatch(event, workspaceId, patchId) {
  return requestDeviceApi(
    event,
    "/api/workspaces/" + encodeURIComponent(workspaceId) + "/patches/" + encodeURIComponent(patchId),
    { method: "GET", maxResponseBytes: 2 * 1024 * 1024 },
  );
}

async function approveAndApplyRemotePatch(event, workspaceId, patchId, expectedHash) {
  assertTrustedSender(event);
  const details = await getRemotePatch(event, workspaceId, patchId);
  if (details.patch_hash !== expectedHash) {
    throw new Error("El PatchSet ha cambiado. Vuelve a revisar la propuesta.");
  }
  return confirmPatchAndApply({
    dialog,
    window: mainWindow,
    patch: details,
    approve: (patchHash) => {
      if (details.status === "approved") return Promise.resolve(details);
      if (details.status !== "pending_approval") {
        throw new Error("El PatchSet ya no está pendiente de aprobación.");
      }
      return requestDeviceApi(
        event,
        "/api/workspaces/" + encodeURIComponent(workspaceId) + "/patches/" +
          encodeURIComponent(patchId) + "/approve",
        { method: "POST", body: JSON.stringify({ patch_hash: patchHash }) },
      );
    },
    apply: (patchHash) => requestDeviceApi(
      event,
      "/api/workspaces/" + encodeURIComponent(workspaceId) + "/patches/" +
        encodeURIComponent(patchId) + "/apply",
      { method: "POST", body: JSON.stringify({ patch_hash: patchHash }), timeoutMs: 30000 },
    ),
  });
}

async function listDeviceConversations(event) {
  const { token, baseUrl } = await getDeviceApiContext(event);
  return requestCoreJson(baseUrl, "/api/conversations", {
    method: "GET",
    headers: { Authorization: "Bearer " + token },
    maxResponseBytes: 256 * 1024,
  });
}

async function getDeviceConversation(event, conversationId) {
  assertTrustedSender(event);
  if (
    typeof conversationId !== "string" ||
    !/^[a-zA-Z0-9_-]{1,64}$/.test(conversationId)
  ) {
    throw new Error("Identificador de conversación no válido.");
  }
  const { token, baseUrl } = await getDeviceApiContext(event);
  return requestCoreJson(baseUrl, "/api/conversations/" + encodeURIComponent(conversationId), {
    method: "GET",
    headers: { Authorization: "Bearer " + token },
    maxResponseBytes: 2 * 1024 * 1024,
  });
}

function sendChatStreamEvent(state, streamId, payload) {
  if (!state.sender.isDestroyed()) {
    state.sender.send("chat:stream:event", {
      streamId,
      event: payload.event,
      payload,
    });
  }
}

async function consumeDeviceChatStream(streamId, state, baseUrl, token, body) {
  const timeout = setTimeout(() => state.controller.abort(), 120000);
  let completed = false;
  try {
    const response = await fetch(baseUrl + "/api/chat/stream", {
      method: "POST",
      headers: {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
        Authorization: "Bearer " + token,
      },
      body: JSON.stringify(body),
      redirect: "error",
      signal: state.controller.signal,
    });
    if (!response.ok) {
      let detail = "NEXARO AI Core respondió con HTTP " + response.status + ".";
      try {
        const payload = await response.json();
        if (typeof payload.detail === "string") detail = payload.detail;
      } catch {
        // Mantener el error HTTP genérico si el Core no devuelve JSON.
      }
      const error = new Error(detail);
      error.status = response.status;
      throw error;
    }
    if (!response.headers.get("content-type")?.toLowerCase().includes("text/event-stream")) {
      throw new Error("NEXARO AI Core no devolvió un flujo SSE.");
    }
    if (!response.body) throw new Error("NEXARO AI Core devolvió un flujo vacío.");

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let receivedBytes = 0;
    try {
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        receivedBytes += chunk.value.byteLength;
        if (receivedBytes > MAX_CHAT_STREAM_BYTES) {
          throw new Error("La respuesta superó el límite de 5 MB.");
        }
        buffer += decoder.decode(chunk.value, { stream: true });
        let boundary;
        const frameBoundary = /\r?\n\r?\n/;
        while ((boundary = frameBoundary.exec(buffer)) !== null) {
          const frame = buffer.slice(0, boundary.index);
          buffer = buffer.slice(boundary.index + boundary[0].length);
          const payload = parseSseFrame(frame);
          if (!payload) continue;
          sendChatStreamEvent(state, streamId, payload);
          if (payload.event === "done" || payload.event === "error") {
            completed = true;
            break;
          }
        }
        if (completed) {
          await reader.cancel().catch(() => {});
          break;
        }
      }
      buffer += decoder.decode();
      if (!completed && buffer.trim()) {
        const payload = parseSseFrame(buffer);
        if (payload) {
          sendChatStreamEvent(state, streamId, payload);
          completed = payload.event === "done" || payload.event === "error";
        }
      }
    } finally {
      reader.releaseLock();
    }
    if (!completed) {
      throw new Error("El flujo de respuesta terminó antes de recibir el evento final.");
    }
  } catch (error) {
    const message = state.controller.signal.aborted
      ? "Generación detenida o se alcanzó el tiempo máximo."
      : error instanceof Error
        ? error.message
        : "Error desconocido al generar la respuesta.";
    sendChatStreamEvent(state, streamId, {
      event: "error",
      message,
      ...(Number.isInteger(error.status) ? { status: error.status } : {}),
    });
  } finally {
    clearTimeout(timeout);
    state.sender.removeListener("destroyed", state.onDestroyed);
    activeChatStreams.delete(streamId);
  }
}

async function startDeviceChatStream(event, payload) {
  assertTrustedSender(event);
  const validated = validateChatRequest(payload);
  if (activeChatStreams.has(validated.streamId)) {
    throw new Error("Ya existe una generación con ese identificador.");
  }
  if ([...activeChatStreams.values()].some((stream) => stream.sender === event.sender)) {
    throw new Error("Ya hay una generación activa en este IDE.");
  }
  const { token, baseUrl } = await getDeviceApiContext(event);
  const state = {
    sender: event.sender,
    controller: new AbortController(),
    onDestroyed: null,
  };
  state.onDestroyed = () => state.controller.abort();
  event.sender.once("destroyed", state.onDestroyed);
  activeChatStreams.set(validated.streamId, state);
  void consumeDeviceChatStream(validated.streamId, state, baseUrl, token, validated.body);
  return { started: true, streamId: validated.streamId };
}

function cancelDeviceChatStream(event, streamId) {
  assertTrustedSender(event);
  if (typeof streamId !== "string") return { cancelled: false };
  const state = activeChatStreams.get(streamId);
  if (!state || state.sender !== event.sender) return { cancelled: false };
  state.controller.abort();
  return { cancelled: true };
}

function requireWorkspace() {
  return workspaceState.requireLocal();
}

function isTrustedRendererUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    if (app.isPackaged) {
      if (parsed.protocol !== "file:") return false;
      const expectedPath = path.resolve(__dirname, "../dist/index.html");
      return path.normalize(fileURLToPath(parsed)) === path.normalize(expectedPath);
    }
    return parsed.protocol === "http:" && parsed.hostname === "127.0.0.1" && parsed.port === "5173" && parsed.pathname === "/" && parsed.username === "" && parsed.password === "";
  } catch {
    return false;
  }
}

function assertTrustedSender(event) {
  if (!mainWindow || event.sender !== mainWindow.webContents || event.senderFrame !== mainWindow.webContents.mainFrame) {
    throw new Error("Emisor IPC no autorizado.");
  }
  if (!isTrustedRendererUrl(event.senderFrame.url)) throw new Error("Origen IPC no autorizado.");
}


function registerWorkspaceHandlers() {
  ipcMain.handle("workspace:open", async (event) => {
    assertTrustedSender(event);
    const result = await dialog.showOpenDialog(mainWindow, { title: "Abrir proyecto", properties: ["openDirectory"] });
    if (result.canceled || !result.filePaths[0]) return null;
    const root = await fs.realpath(result.filePaths[0]);
    workspaceState.openLocal(root);
    return { name: path.basename(root), root };
  });
  ipcMain.handle("workspace:get", (event) => {
    assertTrustedSender(event);
    const current = workspaceState.get();
    return current?.mode === "local" && current.root
      ? { name: path.basename(current.root), root: current.root }
      : null;
  });
  ipcMain.handle("workspace:set-remote-mode", (event) => {
    assertTrustedSender(event);
    workspaceState.openRemote();
    return { mode: "remote" };
  });
  ipcMain.handle("workspace:list", async (event, relativePath = "") => {
    assertTrustedSender(event);
    const directory = resolveExistingPath(requireWorkspace(), relativePath);
    const entries = await fs.readdir(directory, { withFileTypes: true });
    return entries
      .filter((entry) => entry.name !== ".git" && entry.name !== "node_modules" && !entry.name.startsWith("."))
      .map((entry) => ({
        name: entry.name,
        path: path.posix.join(relativePath.replace(/\\/g, "/"), entry.name),
        kind: entry.isDirectory() ? "directory" : entry.isFile() ? "file" : "other",
      }))
      .filter((entry) => entry.kind !== "other")
      .sort((a, b) => a.kind !== b.kind ? (a.kind === "directory" ? -1 : 1) : a.name.localeCompare(b.name, "es"));
  });
  ipcMain.handle("workspace:read", async (event, relativePath) => {
    assertTrustedSender(event);
    const filePath = resolveExistingPath(requireWorkspace(), relativePath);
    const stat = await fs.stat(filePath);
    if (!stat.isFile()) throw new Error("La ruta no es un archivo.");
    if (stat.size > MAX_FILE_BYTES) throw new Error("El archivo supera el límite de 1 MB.");
    const content = await fs.readFile(filePath, "utf8");
    if (content.includes("\0")) throw new Error("El archivo parece binario y no se puede abrir en el editor.");
    return content;
  });
  ipcMain.handle("workspace:create", async (event, relativePath) => {
    assertTrustedSender(event);
    const filePath = resolveWritePath(requireWorkspace(), relativePath);
    const handle = await fs.open(filePath, "wx", 0o600);
    await handle.close();
    return { created: true };
  });
  ipcMain.handle("workspace:write", async (event, relativePath, content) => {
    assertTrustedSender(event);
    if (typeof content !== "string" || Buffer.byteLength(content, "utf8") > MAX_FILE_BYTES) throw new Error("El contenido supera el límite de 1 MB.");
    await writeWorkspaceFileSafely(requireWorkspace(), relativePath, content);
    return { saved: true };
  });
  ipcMain.handle("git:overview", async (event) => {
    assertTrustedSender(event);
    return getGitOverview(requireWorkspace());
  });
  ipcMain.handle("core:get-settings", (event) => {
    assertTrustedSender(event);
    return readCoreSettings(app.getPath("userData"));
  });
  ipcMain.handle("core:set-base-url", async (event, baseUrl) => {
    assertTrustedSender(event);
    return saveCoreSettings(app.getPath("userData"), baseUrl);
  });
  ipcMain.handle("core:check-health", async (event) => {
    assertTrustedSender(event);
    const settings = await readCoreSettings(app.getPath("userData"));
    return checkCoreHealth(settings.baseUrl);
  });
  ipcMain.handle("device:get-status", getDeviceStatus);
  ipcMain.handle("device:start-pairing", startDevicePairing);
  ipcMain.handle("device:poll-pairing", pollDevicePairing);
  ipcMain.handle("device:disconnect", disconnectDevice);
  ipcMain.handle("device:cancel-pairing", cancelDevicePairing);
  ipcMain.handle("remote-workspace:list", listRemoteWorkspaces);
  ipcMain.handle("remote-workspace:create", (event, name, projectId) => createRemoteWorkspace(event, name, projectId));
  ipcMain.handle("remote-workspace:list-files", (event, workspaceId, relativePath) => listRemoteFiles(event, workspaceId, relativePath));
  ipcMain.handle("remote-workspace:read-file", (event, workspaceId, relativePath) => readRemoteFile(event, workspaceId, relativePath));
  ipcMain.handle("project-factory:list-templates", listProjectTemplates);
  ipcMain.handle("project-factory:preview-template", (event, templateId, version) => previewProjectTemplate(event, templateId, version));
  ipcMain.handle("project-factory:instantiate-template", (event, templateId, version, name, projectId) => instantiateProjectTemplate(event, templateId, version, name, projectId));
  ipcMain.handle("patch:generate", (event, workspaceId, prompt, paths, allowCloud) => generateRemotePatch(event, workspaceId, prompt, paths, allowCloud));
  ipcMain.handle("patch:propose", (event, workspaceId, summary, operation) => proposeRemotePatch(event, workspaceId, summary, operation));
  ipcMain.handle("patch:get", (event, workspaceId, patchId) => getRemotePatch(event, workspaceId, patchId));
  ipcMain.handle("patch:approve-apply", (event, workspaceId, patchId, patchHash) => approveAndApplyRemotePatch(event, workspaceId, patchId, patchHash));
  ipcMain.handle("chat:list-conversations", listDeviceConversations);
  ipcMain.handle("chat:get-conversation", getDeviceConversation);
  ipcMain.handle("chat:start-stream", startDeviceChatStream);
  ipcMain.handle("chat:cancel-stream", cancelDeviceChatStream);
}

function killProcessTree(child) {
  if (process.platform === "win32" && child.pid) {
    const killer = spawn("taskkill.exe", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
    killer.on("error", () => child.kill());
  } else {
    child.kill();
  }
}

async function runPowerShell(event, command) {
  assertTrustedSender(event);
  const root = requireWorkspace();
  if (typeof command !== "string" || !command.trim() || command.length > MAX_COMMAND_CHARS) {
    throw new Error("Escribe un comando de PowerShell de hasta 8.000 caracteres.");
  }
  const confirmation = await dialog.showMessageBox(mainWindow, {
    type: "warning",
    title: "Confirmar ejecución de PowerShell",
    message: "¿Quieres ejecutar este comando en el workspace?",
    detail: "Directorio: " + root + "\n\nComando:\n" + command + "\n\nEl comando tendrá los permisos de tu usuario de Windows.",
    buttons: ["Cancelar", "Ejecutar comando"],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  });
  if (confirmation.response !== 1) return { stdout: "", stderr: "Ejecución cancelada por el usuario.", exitCode: null, timedOut: false, outputTruncated: false, cancelled: true };
  // The approval dialog is asynchronous: the user may have switched workspaces
  // while it was open. Never execute an approved command in a different folder.
  if (!workspaceState.isLocal(root)) {
    return { stdout: "", stderr: "El proyecto cambió durante la confirmación. Vuelve a revisar el comando.", exitCode: null, timedOut: false, outputTruncated: false, cancelled: true };
  }

  return new Promise((resolve, reject) => {
    const child = spawn("powershell.exe", ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command], {
      cwd: root, windowsHide: true, shell: false, env: process.env,
    });
    let stdout = "";
    let stderr = "";
    let outputBytes = 0;
    let timedOut = false;
    let settled = false;
    const append = (target, chunk) => {
      const value = chunk.toString("utf8");
      outputBytes += Buffer.byteLength(value, "utf8");
      if (outputBytes > MAX_TERMINAL_OUTPUT) {
        killProcessTree(child);
        return target;
      }
      return target + value;
    };
    const timeout = setTimeout(() => { timedOut = true; killProcessTree(child); }, COMMAND_TIMEOUT_MS);
    child.stdout.on("data", (chunk) => { stdout = append(stdout, chunk); });
    child.stderr.on("data", (chunk) => { stderr = append(stderr, chunk); });
    child.on("error", (error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      reject(new Error("No se pudo iniciar PowerShell: " + error.message));
    });
    child.on("close", (code) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      resolve({ stdout, stderr, exitCode: code, timedOut, outputTruncated: outputBytes > MAX_TERMINAL_OUTPUT });
    });
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440, height: 900, minWidth: 980, minHeight: 640,
    backgroundColor: "#101512", title: "NEXARO IDE",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("https://")) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (!isTrustedRendererUrl(url)) event.preventDefault();
  });
  if (app.isPackaged) mainWindow.loadFile(path.join(__dirname, "../dist/index.html"));
  else mainWindow.loadURL("http://127.0.0.1:5173/");
}

app.whenReady().then(() => {
  registerWorkspaceHandlers();
  ipcMain.handle("terminal:run", (event, command) => runPowerShell(event, command));
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});
app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
