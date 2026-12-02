import { basicSetup, EditorView } from "codemirror";
import { python } from "@codemirror/lang-python";
import { javascript } from "@codemirror/lang-javascript";
import { html } from "@codemirror/lang-html";
import { css } from "@codemirror/lang-css";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";
import { oneDark } from "@codemirror/theme-one-dark";
import "./styles.css";

const desktop = window.nexaroDesktop;
const treeElement = document.querySelector("#file-tree");
const editorElement = document.querySelector("#editor");
const tabsElement = document.querySelector("#tabs");
const statusElement = document.querySelector("#status-message");
const activeFileStatus = document.querySelector("#active-file-status");
const workspaceName = document.querySelector("#workspace-name");
const terminalOutput = document.querySelector("#terminal-output");

let workspace = null;
let editor = null;
let activePath = null;
let workspaceEpoch = 0;
let pendingPatch = null;
let deviceScopes = [];
const requiredWorkspaceScopes = ["workspaces:read", "workspaces:write", "patches:propose", "patches:apply", "factory:instantiate"];
const documents = new Map();
const expandedDirectories = new Set([""]);

function setStatus(message, isError = false) {
  statusElement.textContent = message;
  statusElement.classList.toggle("error", isError);
}

function languageFor(filePath) {
  const extension = filePath.split(".").pop().toLowerCase();
  if (extension === "py") return python();
  if (["js", "mjs", "cjs", "ts", "tsx", "jsx"].includes(extension)) {
    return javascript({ jsx: ["jsx", "tsx"].includes(extension), typescript: ["ts", "tsx"].includes(extension) });
  }
  if (["html", "htm"].includes(extension)) return html();
  if (extension === "css") return css();
  if (extension === "json") return json();
  if (["md", "markdown"].includes(extension)) return markdown();
  return [];
}

function isDirty(filePath) {
  const doc = documents.get(filePath);
  return Boolean(doc && doc.content !== doc.savedContent);
}

function renderTabs() {
  tabsElement.replaceChildren();
  if (documents.size === 0) {
    const placeholder = document.createElement("div");
    placeholder.className = "tab-placeholder";
    placeholder.textContent = "Editor";
    tabsElement.append(placeholder);
    return;
  }
  for (const [filePath] of documents) {
    const tab = document.createElement("button");
    tab.className = "tab" + (filePath === activePath ? " active" : "");
    const label = document.createElement("span");
    label.textContent = filePath.split("/").pop() + (isDirty(filePath) ? " •" : "");
    if (isDirty(filePath)) label.className = "tab-dirty";
    const close = document.createElement("span");
    close.className = "tab-close";
    close.textContent = "×";
    close.title = "Cerrar pestaña";
    close.addEventListener("click", (event) => {
      event.stopPropagation();
      closeTab(filePath);
    });
    tab.append(label, close);
    tab.addEventListener("click", () => activateDocument(filePath));
    tabsElement.append(tab);
  }
}

function createEditor(filePath, content) {
  if (editor) editor.destroy();
  editorElement.replaceChildren();
  editor = new EditorView({
    doc: content,
    parent: editorElement,
    extensions: [
      basicSetup,
      oneDark,
      languageFor(filePath),
      EditorView.updateListener.of((update) => {
        if (!update.docChanged || !activePath) return;
        const doc = documents.get(activePath);
        if (!doc) return;
        doc.content = update.state.doc.toString();
        renderTabs();
        activeFileStatus.textContent = activePath + (isDirty(activePath) ? " · Sin guardar" : "");
      }),
      EditorView.theme({
        "&": { height: "100%", backgroundColor: "#111814", color: "#e4e9e5" },
        ".cm-gutters": { backgroundColor: "#111814", color: "#718077", border: "none" },
        ".cm-activeLineGutter": { backgroundColor: "#1b2820" },
        ".cm-activeLine": { backgroundColor: "#18231c" },
        ".cm-cursor": { borderLeftColor: "#9bd6a9" },
        ".cm-selectionBackground, ::selection": { backgroundColor: "#315d3d !important" },
      }),
    ],
  });
}

function activateDocument(filePath) {
  const doc = documents.get(filePath);
  if (!doc) return;
  activePath = filePath;
  createEditor(filePath, doc.content);
  activeFileStatus.textContent = filePath + (isDirty(filePath) ? " · Sin guardar" : "");
  renderTabs();
}

async function openFile(filePath) {
  if (documents.has(filePath)) {
    activateDocument(filePath);
    return;
  }
  const epoch = workspaceEpoch;
  try {
    const result = workspace.remote
      ? await desktop.readRemoteFile(workspace.id, filePath)
      : await desktop.readFile(filePath);
    if (epoch !== workspaceEpoch) return;
    const content = workspace.remote ? result.content : result;
    documents.set(filePath, {
      content,
      savedContent: content,
      baseSha256: workspace.remote ? result.sha256 : null,
      isNew: false,
    });
    activateDocument(filePath);
    setStatus("Archivo abierto");
  } catch (error) {
    if (epoch === workspaceEpoch) setStatus(error.message, true);
  }
}

async function saveActiveDocument() {
  if (!activePath || !editor) return;
  const filePath = activePath;
  const doc = documents.get(filePath);
  if (!doc) return;
  const epoch = workspaceEpoch;
  const contentSnapshot = editor.state.doc.toString();
  doc.content = contentSnapshot;
  try {
    if (workspace.remote) {
      if (pendingPatch) {
        setStatus("Ya hay una propuesta abierta. Revísala o cierra su panel antes de crear otra.", true);
        return;
      }
      const patch = await desktop.proposePatch(
        workspace.id,
        "Editar " + filePath,
        {
          operation: doc.isNew ? "add" : "modify",
          path: filePath,
          content: contentSnapshot,
          base_sha256: doc.baseSha256,
          reason: "Edición realizada en NEXARO IDE",
        },
      );
      if (epoch !== workspaceEpoch || documents.get(filePath) !== doc) return;
      showPatchReview(patch);
      setStatus("Propuesta creada. Revisa el diff y aprueba para aplicar los cambios.");
      return;
    }
    await desktop.writeFile(filePath, contentSnapshot);
    if (epoch !== workspaceEpoch || documents.get(filePath) !== doc) return;
    doc.savedContent = contentSnapshot;
    renderTabs();
    if (activePath === filePath) {
      activeFileStatus.textContent = filePath + (isDirty(filePath) ? " · Sin guardar" : "");
    }
    setStatus("Archivo guardado");
  } catch (error) {
    if (epoch === workspaceEpoch) setStatus(error.message, true);
  }
}

function closeTab(filePath) {
  if (isDirty(filePath) && !window.confirm("Hay cambios sin guardar en este archivo. ¿Cerrar sin guardar?")) return;
  documents.delete(filePath);
  if (activePath === filePath) {
    activePath = null;
    const next = documents.keys().next();
    if (!next.done) {
      activateDocument(next.value);
    } else {
      if (editor) editor.destroy();
      editor = null;
      editorElement.replaceChildren();
      const empty = document.createElement("div");
      empty.className = "welcome";
      empty.textContent = "Abre un archivo desde el explorador.";
      editorElement.append(empty);
      activeFileStatus.textContent = "Sin archivo";
    }
  }
  renderTabs();
}

async function renderDirectory(relativePath, parentElement, epoch = workspaceEpoch) {
  let entries;
  try {
    if (workspace.remote) {
      const result = await desktop.listRemoteFiles(workspace.id, relativePath);
      entries = result.files.map((item) => ({
        ...item,
        name: item.path.split("/").pop(),
      }));
    } else {
      entries = await desktop.listDirectory(relativePath);
    }
    if (epoch !== workspaceEpoch) return;
  } catch (error) {
    if (epoch === workspaceEpoch) setStatus(error.message, true);
    return;
  }
  for (const entry of entries) {
    if (epoch !== workspaceEpoch) return;
    const row = document.createElement("button");
    row.className = "tree-item";
    const icon = document.createElement("span");
    icon.className = "tree-icon";
    icon.textContent = entry.kind === "directory" ? (expandedDirectories.has(entry.path) ? "▾" : "▸") : "·";
    const name = document.createElement("span");
    name.textContent = entry.name;
    row.append(icon, name);
    if (entry.path === activePath) row.classList.add("selected");
    parentElement.append(row);

    if (entry.kind === "directory") {
      row.addEventListener("click", async () => {
        if (expandedDirectories.has(entry.path)) expandedDirectories.delete(entry.path);
        else expandedDirectories.add(entry.path);
        await refreshTree();
      });
      if (expandedDirectories.has(entry.path)) {
        const children = document.createElement("div");
        children.className = "tree-children";
        parentElement.append(children);
        await renderDirectory(entry.path, children, epoch);
      }
    } else {
      row.addEventListener("click", () => openFile(entry.path));
    }
  }
}

async function refreshTree() {
  if (!workspace) return;
  const epoch = workspaceEpoch;
  treeElement.replaceChildren();
  await renderDirectory("", treeElement, epoch);
}

async function refreshGitOverview() {
  const output = document.querySelector("#git-overview");
  if (!workspace) {
    output.textContent = "Abre un proyecto antes de consultar Git.";
    return;
  }
  if (workspace.remote) {
    output.textContent = "Git local no está disponible para el workspace remoto.";
    return;
  }
  const epoch = workspaceEpoch;
  output.textContent = "Consultando repositorio…";
  try {
    const result = await desktop.getGitOverview();
    if (epoch !== workspaceEpoch) return;
    output.textContent = [
      "ESTADO",
      result.status,
      "",
      "CAMBIOS",
      result.diffStat || "Sin cambios en archivos versionados.",
      "",
      "ÚLTIMOS COMMITS",
      result.recentCommits || "Sin commits.",
    ].join("\\n");
    setStatus("Estado de Git actualizado");
  } catch (error) {
    if (epoch !== workspaceEpoch) return;
    output.textContent = error.message;
    setStatus(error.message, true);
  }
}

async function openWorkspace() {
  if ([...documents.keys()].some(isDirty) && !window.confirm("Hay archivos sin guardar. ¿Cambiar de proyecto y descartarlos?")) return;
  try {
    const selected = await desktop.openWorkspace();
    if (!selected) return;
    workspaceEpoch += 1;
    workspace = { ...selected, remote: false };
    remoteWorkspaceSelect.value = "";
    closePatchReview();
    documents.clear();
    activePath = null;
    if (editor) editor.destroy();
    editor = null;
    editorElement.replaceChildren();
    const empty = document.createElement("div");
    empty.className = "welcome";
    empty.textContent = "Abre un archivo desde el explorador.";
    editorElement.append(empty);
    renderTabs();
    activeFileStatus.textContent = "Sin archivo";
    workspaceName.textContent = selected.name;
    document.querySelector("#terminal-command").disabled = false;
    document.querySelector("#terminal-form button").disabled = false;
    document.querySelector("#git-refresh").disabled = false;
    expandedDirectories.clear();
    expandedDirectories.add("");
    await refreshTree();
    setStatus("Proyecto abierto: " + selected.root);
  } catch (error) {
    setStatus(error.message, true);
  }
}

async function createNewFile() {
  if (!workspace) {
    setStatus("Abre un proyecto antes de crear archivos.", true);
    return;
  }
  const filePath = window.prompt("Ruta del nuevo archivo, relativa al proyecto:");
  if (!filePath) return;
  if (documents.has(filePath)) {
    activateDocument(filePath);
    return;
  }
  try {
    if (workspace.remote) {
      documents.set(filePath, {
        content: "",
        savedContent: "",
        baseSha256: null,
        isNew: true,
      });
      activateDocument(filePath);
      setStatus("Archivo nuevo. Al guardar se creará una propuesta para el backend.");
      return;
    }
    await desktop.createFile(filePath);
    await refreshTree();
    await openFile(filePath);
    setStatus("Archivo creado");
  } catch (error) {
    setStatus(error.message, true);
  }
}

let coreRequestId = 0;

function setCoreConnectionStatus(message, state = "idle") {
  const status = document.querySelector("#core-connection-status");
  const dot = document.querySelector("#core-status-dot");
  status.textContent = message;
  status.classList.toggle("connected", state === "connected");
  status.classList.toggle("failed", state === "failed");
  dot.classList.toggle("connected", state === "connected");
  dot.classList.toggle("failed", state === "failed");
  dot.title = state === "connected" ? "Conectado" : state === "failed" ? "Sin conexión" : "Sin comprobar";
}

async function checkCoreConnection() {
  const requestId = ++coreRequestId;
  setCoreConnectionStatus("Comprobando NEXARO AI Core…");
  try {
    const result = await desktop.checkCoreHealth();
    if (requestId !== coreRequestId) return;
    setCoreConnectionStatus("Conectado · " + result.baseUrl, "connected");
  } catch (error) {
    if (requestId !== coreRequestId) return;
    setCoreConnectionStatus(error.message, "failed");
  }
}

async function initializeCoreConnection() {
  try {
    const settings = await desktop.getCoreSettings();
    document.querySelector("#core-base-url").value = settings.baseUrl;
    await checkCoreConnection();
  } catch (error) {
    setCoreConnectionStatus(error.message, "failed");
  }
}

document.querySelector("#core-connection-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.querySelector("#core-base-url");
  try {
    const settings = await desktop.setCoreBaseUrl(input.value);
    input.value = settings.baseUrl;
    await checkCoreConnection();
  } catch (error) {
    setCoreConnectionStatus(error.message, "failed");
  }
});
document.querySelector("#core-check").addEventListener("click", checkCoreConnection);
initializeCoreConnection();

const deviceStatus = document.querySelector("#device-auth-status");
const deviceConnectButton = document.querySelector("#device-connect");
const devicePairingPanel = document.querySelector("#device-pairing");
const devicePairingExpiry = document.querySelector("#device-pairing-expiry");
const devicePairingCheck = document.querySelector("#device-pairing-check");
const devicePairingCancel = document.querySelector("#device-pairing-cancel");
const deviceDisconnectButton = document.querySelector("#device-disconnect");
const chatStatus = document.querySelector("#chat-status");
const chatMessages = document.querySelector("#chat-messages");
const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatSendButton = document.querySelector("#chat-send");
const chatCancelButton = document.querySelector("#chat-cancel");
const chatNewButton = document.querySelector("#chat-new");
const chatConversations = document.querySelector("#chat-conversations");

let pairingPollTimer = null;
let pairingPollBusy = false;
let chatAvailable = false;
let activeChatStreamId = null;
let activeAssistantMessage = null;
let currentConversationId = null;

const remoteWorkspaceSelect = document.querySelector("#remote-workspace-select");
const remoteWorkspaceStatus = document.querySelector("#workspace-backend-status");
const templateSelect = document.querySelector("#template-select");
const templatePreviewContent = document.querySelector("#template-preview-content");
const patchPrompt = document.querySelector("#patch-prompt");
const patchAllowCloud = document.querySelector("#patch-allow-cloud");
const patchReview = document.querySelector("#patch-review");
const patchSummary = document.querySelector("#patch-summary");
const patchDiff = document.querySelector("#patch-diff");
const patchApproveButton = document.querySelector("#patch-approve-apply");
let remoteWorkspaces = [];

function setRemoteAccessEnabled(enabled) {
  for (const selector of [
    "#remote-workspace-select",
    "#remote-workspace-refresh",
    "#remote-workspace-create",
    "#template-select",
    "#template-preview",
    "#template-create",
    "#patch-prompt",
    "#patch-allow-cloud",
    "#patch-generate",
    "#patch-approve-apply",
  ]) {
    const element = document.querySelector(selector);
    if (element) element.disabled = !enabled;
  }
}

function showPatchReview(patch) {
  pendingPatch = patch;
  patchReview.hidden = false;
  patchSummary.textContent = patch.summary || "Propuesta de cambios";
  patchDiff.textContent = patch.diff || "No hay diff disponible.";
  patchApproveButton.disabled = patch.status !== "pending_approval";
}

function closePatchReview() {
  pendingPatch = null;
  patchReview.hidden = true;
  patchSummary.textContent = "";
  patchDiff.textContent = "";
}

async function loadRemoteWorkspaces(selectedId = null) {
  const result = await desktop.listRemoteWorkspaces();
  remoteWorkspaces = Array.isArray(result.workspaces) ? result.workspaces : [];
  remoteWorkspaceSelect.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Selecciona un workspace";
  remoteWorkspaceSelect.append(placeholder);
  for (const item of remoteWorkspaces) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.name;
    remoteWorkspaceSelect.append(option);
  }
  const wanted = selectedId || (workspace?.remote ? workspace.id : "");
  remoteWorkspaceSelect.value = remoteWorkspaces.some((item) => item.id === wanted) ? wanted : "";
}

async function openSelectedRemoteWorkspace() {
  const selected = remoteWorkspaces.find((item) => item.id === remoteWorkspaceSelect.value);
  if (!selected) return;
  if ([...documents.keys()].some(isDirty) && !window.confirm("Hay archivos sin guardar. ¿Cambiar de workspace y descartar esos cambios?")) {
    remoteWorkspaceSelect.value = workspace?.remote ? workspace.id : "";
    return;
  }
  workspaceEpoch += 1;
  workspace = { ...selected, remote: true };
  closePatchReview();
  documents.clear();
  activePath = null;
  if (editor) editor.destroy();
  editor = null;
  editorElement.replaceChildren();
  const empty = document.createElement("div");
  empty.className = "welcome";
  empty.textContent = "Abre un archivo desde el workspace NEXARO.";
  editorElement.append(empty);
  renderTabs();
  activeFileStatus.textContent = "Sin archivo";
  workspaceName.textContent = selected.name + " · NEXARO";
  expandedDirectories.clear();
  expandedDirectories.add("");
  document.querySelector("#terminal-command").disabled = true;
  document.querySelector("#terminal-form button").disabled = true;
  document.querySelector("#git-refresh").disabled = true;
  await refreshTree();
  remoteWorkspaceStatus.textContent = "Workspace remoto abierto. Guardar crea una propuesta; el backend escribe solo tras aprobación.";
  setStatus("Workspace NEXARO abierto: " + selected.name);
}

async function createRemoteWorkspace() {
  const name = window.prompt("Nombre del nuevo workspace:");
  if (!name) return;
  try {
    const created = await desktop.createRemoteWorkspace(name);
    await loadRemoteWorkspaces(created.id);
    await openSelectedRemoteWorkspace();
    remoteWorkspaceStatus.textContent = "Workspace creado por el backend.";
  } catch (error) {
    remoteWorkspaceStatus.textContent = error.message;
    setStatus(error.message, true);
  }
}

async function loadProjectTemplates() {
  const result = await desktop.listProjectTemplates();
  const templates = Array.isArray(result.templates) ? result.templates : [];
  templateSelect.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Selecciona una plantilla";
  templateSelect.append(placeholder);
  for (const template of templates) {
    const option = document.createElement("option");
    option.value = template.id + "@" + template.version;
    option.textContent = template.title + " · " + template.version;
    templateSelect.append(option);
  }
}

function selectedTemplate() {
  const [templateId, version] = templateSelect.value.split("@");
  return templateId && version ? { templateId, version } : null;
}

async function previewSelectedTemplate() {
  const selected = selectedTemplate();
  if (!selected) {
    remoteWorkspaceStatus.textContent = "Selecciona una plantilla.";
    return;
  }
  try {
    const template = await desktop.previewProjectTemplate(selected.templateId, selected.version);
    templatePreviewContent.textContent = [
      template.title + " · " + template.version,
      template.description,
      "",
      "Archivos:",
      ...(template.files || []).map((item) => "• " + item.path),
      "",
      "SHA-256: " + template.checksum,
    ].join("\n");
    templatePreviewContent.hidden = false;
    remoteWorkspaceStatus.textContent = "Vista previa cargada. No se ha creado ningún archivo.";
  } catch (error) {
    remoteWorkspaceStatus.textContent = error.message;
  }
}

async function instantiateSelectedTemplate() {
  const selected = selectedTemplate();
  if (!selected) {
    remoteWorkspaceStatus.textContent = "Selecciona una plantilla.";
    return;
  }
  const name = window.prompt("Nombre del proyecto:");
  if (!name) return;
  try {
    const result = await desktop.instantiateProjectTemplate(
      selected.templateId,
      selected.version,
      name,
    );
    await loadRemoteWorkspaces(result.workspace.id);
    await openSelectedRemoteWorkspace();
    remoteWorkspaceStatus.textContent =
      "Proyecto creado desde " + result.template.id + "@" + result.template.version + ".";
  } catch (error) {
    remoteWorkspaceStatus.textContent = error.message;
    setStatus(error.message, true);
  }
}

async function generatePatchFromPrompt(event) {
  event.preventDefault();
  if (!workspace?.remote) {
    remoteWorkspaceStatus.textContent = "Abre un workspace NEXARO antes de generar cambios.";
    return;
  }
  if (pendingPatch) {
    remoteWorkspaceStatus.textContent = "Revisa o cierra la propuesta pendiente antes de generar otra.";
    return;
  }
  const prompt = patchPrompt.value.trim();
  if (!prompt) return;
  if ([...documents.keys()].some(isDirty)) {
    remoteWorkspaceStatus.textContent = "Primero guarda y aprueba los cambios del editor. La IA leerá la versión que está en el backend.";
    return;
  }
  const paths = activePath ? [activePath] : [];
  const button = document.querySelector("#patch-generate");
  button.disabled = true;
  remoteWorkspaceStatus.textContent = "NEXARO está preparando una propuesta. No se han modificado archivos.";
  try {
    const patch = await desktop.generatePatch(
      workspace.id,
      prompt,
      paths,
      patchAllowCloud.checked,
    );
    if (patch.cancelled) {
      remoteWorkspaceStatus.textContent = "Generación cancelada.";
      return;
    }
    showPatchReview(patch);
    remoteWorkspaceStatus.textContent = "Propuesta pendiente. Revisa el diff antes de aprobar.";
    patchPrompt.value = "";
  } catch (error) {
    remoteWorkspaceStatus.textContent = error.message;
    setStatus(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function approvePendingPatch() {
  if (!pendingPatch || !workspace?.remote) return;
  patchApproveButton.disabled = true;
  remoteWorkspaceStatus.textContent = "Esperando tu aprobación en el cuadro de confirmación del sistema…";
  try {
    const result = await desktop.approveAndApplyPatch(
      workspace.id,
      pendingPatch.id,
      pendingPatch.patch_hash,
    );
    if (!result.approved && result.cancelled) {
      remoteWorkspaceStatus.textContent = "No se han aplicado cambios.";
      patchApproveButton.disabled = false;
      return;
    }
    if (result.status !== "applied") {
      throw new Error("El backend no confirmó la aplicación del PatchSet.");
    }
    for (const operation of pendingPatch.patch.operations) {
      if (operation.operation === "delete") {
        documents.delete(operation.path);
        if (activePath === operation.path) activePath = null;
      } else if (documents.has(operation.path)) {
        const saved = await desktop.readRemoteFile(workspace.id, operation.path);
        const doc = documents.get(operation.path);
        doc.content = saved.content;
        doc.savedContent = saved.content;
        doc.baseSha256 = saved.sha256;
        doc.isNew = false;
      }
    }
    if (activePath && documents.has(activePath)) activateDocument(activePath);
    else if (editor) {
      editor.destroy();
      editor = null;
      editorElement.replaceChildren();
      activeFileStatus.textContent = "Sin archivo";
    }
    closePatchReview();
    await refreshTree();
    renderTabs();
    remoteWorkspaceStatus.textContent = "Cambios aplicados por el backend.";
    setStatus("PatchSet aplicado");
  } catch (error) {
    remoteWorkspaceStatus.textContent = error.message;
    setStatus(error.message, true);
    patchApproveButton.disabled = false;
  }
}

function setChatAvailability(available, message) {
  chatAvailable = available;
  chatStatus.textContent = message;
  chatInput.disabled = !available || Boolean(activeChatStreamId);
  chatSendButton.disabled = !available || Boolean(activeChatStreamId);
  chatNewButton.disabled = !available || Boolean(activeChatStreamId);
  chatConversations.disabled = !available || Boolean(activeChatStreamId);
}

function stopDevicePairingPolling() {
  if (pairingPollTimer !== null) {
    window.clearInterval(pairingPollTimer);
    pairingPollTimer = null;
  }
}

function showDevicePairing(visible) {
  devicePairingPanel.hidden = !visible;
  deviceConnectButton.hidden = visible;
  if (!visible) stopDevicePairingPolling();
}

async function refreshDeviceStatus() {
  deviceStatus.textContent = "Comprobando cuenta…";
  setChatAvailability(false, "Comprobando la cuenta vinculada…");
  setRemoteAccessEnabled(false);
  deviceScopes = [];
  deviceConnectButton.hidden = true;
  deviceDisconnectButton.hidden = true;
  try {
    const result = await desktop.getDeviceStatus();
    if (!result.storageAvailable) {
      deviceStatus.textContent = result.error || "El almacén seguro del sistema no está disponible.";
      setChatAvailability(false, "El almacén seguro no está disponible.");
      deviceConnectButton.hidden = true;
      return;
    }
    if (!result.paired) {
      deviceStatus.textContent = "No hay una cuenta vinculada. La credencial se guardará cifrada con el almacén del sistema.";
      setChatAvailability(false, "Vincula tu cuenta NEXARO para utilizar el chat.");
      remoteWorkspaceStatus.textContent = "Vincula tu cuenta para acceder a workspaces.";
      deviceConnectButton.hidden = false;
      return;
    }
    if (result.authenticated === true) {
      deviceScopes = Array.isArray(result.scopes) ? result.scopes : [];
      const missingScopes = requiredWorkspaceScopes.filter((scope) => !deviceScopes.includes(scope));
      deviceDisconnectButton.hidden = false;
      setChatAvailability(true, "Conectado al Core local. Las conversaciones se guardan en tu cuenta.");
      await loadChatConversations();
      if (missingScopes.length) {
        deviceStatus.textContent = "Cuenta vinculada: " + (result.email || "autenticada") +
          ". Para usar workspaces y PatchSets, desvincula y vuelve a vincular este equipo.";
        remoteWorkspaceStatus.textContent = "Faltan permisos: " + missingScopes.join(", ") + ". Desvincula y vuelve a vincular el dispositivo.";
        setRemoteAccessEnabled(false);
        return;
      }
      deviceStatus.textContent = result.email ? "Cuenta vinculada: " + result.email : "Cuenta vinculada y autenticada.";
      setRemoteAccessEnabled(true);
      try {
        await Promise.all([loadRemoteWorkspaces(), loadProjectTemplates()]);
        remoteWorkspaceStatus.textContent = "Conectado. Los cambios se aplican desde el backend tras tu aprobación.";
      } catch (error) {
        remoteWorkspaceStatus.textContent = error.message;
      }
      return;
    }
    if (result.authenticated === false) {
      deviceStatus.textContent = "La credencial ha caducado o se ha revocado. Vuelve a vincular la cuenta.";
      remoteWorkspaceStatus.textContent = "Vuelve a vincular la cuenta para acceder a workspaces.";
      setChatAvailability(false, "La credencial ha caducado o se ha revocado.");
      setRemoteAccessEnabled(false);
      deviceConnectButton.hidden = false;
      deviceDisconnectButton.hidden = false;
      return;
    }
    deviceStatus.textContent = "Credencial guardada. No se pudo comprobar el Core: " + (result.error || "sin conexión");
    remoteWorkspaceStatus.textContent = "No se puede conectar con NEXARO AI Core.";
    setChatAvailability(false, "No se puede conectar con NEXARO AI Core.");
    setRemoteAccessEnabled(false);
    deviceDisconnectButton.hidden = false;
  } catch (error) {
    deviceStatus.textContent = error.message;
    remoteWorkspaceStatus.textContent = error.message;
    setChatAvailability(false, "No se ha podido comprobar la cuenta.");
    setRemoteAccessEnabled(false);
    deviceConnectButton.hidden = false;
    deviceDisconnectButton.hidden = false;
  }
}

async function checkDevicePairing() {
  if (pairingPollBusy) return;
  pairingPollBusy = true;
  devicePairingCheck.disabled = true;
  try {
    const result = await desktop.pollDevicePairing();
    if (result.status === "authorized") {
      showDevicePairing(false);
      deviceStatus.textContent = "Dispositivo autorizado. Guardando credencial cifrada…";
      await refreshDeviceStatus();
    } else if (result.status === "pending") {
      deviceStatus.textContent = "Esperando a que confirmes la solicitud en el navegador…";
    } else if (result.status === "expired") {
      showDevicePairing(false);
      deviceStatus.textContent = "La solicitud ha caducado. Inicia una nueva vinculación.";
      deviceConnectButton.hidden = false;
    } else if (result.status === "rejected") {
      showDevicePairing(false);
      deviceStatus.textContent = "La solicitud ha sido rechazada. Puedes iniciar otra vinculación.";
      deviceConnectButton.hidden = false;
    } else {
      showDevicePairing(false);
      deviceStatus.textContent = "La solicitud ya no está disponible. Inicia una nueva vinculación.";
      deviceConnectButton.hidden = false;
    }
  } catch (error) {
    deviceStatus.textContent = "No se pudo consultar la autorización: " + error.message;
  } finally {
    pairingPollBusy = false;
    devicePairingCheck.disabled = false;
  }
}

deviceConnectButton.addEventListener("click", async () => {
  deviceConnectButton.disabled = true;
  deviceStatus.textContent = "Solicitando autorización al backend…";
  try {
    const result = await desktop.startDevicePairing();
    const expiry = new Date(result.expiresAt);
    devicePairingExpiry.textContent = "El enlace caduca a las " + expiry.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }) + ".";
    deviceStatus.textContent = "Se ha abierto el navegador. Inicia sesión si hace falta y aprueba el dispositivo.";
    showDevicePairing(true);
    pairingPollTimer = window.setInterval(checkDevicePairing, 2500);
    void checkDevicePairing();
  } catch (error) {
    deviceStatus.textContent = error.message;
  } finally {
    deviceConnectButton.disabled = false;
  }
});

devicePairingCheck.addEventListener("click", checkDevicePairing);

devicePairingCancel.addEventListener("click", async () => {
  stopDevicePairingPolling();
  try {
    await desktop.cancelDevicePairing();
  } catch (error) {
    deviceStatus.textContent = error.message;
  }
  showDevicePairing(false);
  await refreshDeviceStatus();
});


deviceDisconnectButton.addEventListener("click", async () => {
  const confirmed = window.confirm(
    "Se eliminará la credencial cifrada de este equipo. La credencial seguirá activa en el servidor hasta que la revoques desde Ajustes → Dispositivos conectados en la web. ¿Continuar?",
  );
  if (!confirmed) return;
  deviceDisconnectButton.disabled = true;
  try {
    await desktop.disconnectDevice();
    showDevicePairing(false);
    await refreshDeviceStatus();
  } catch (error) {
    deviceStatus.textContent = error.message;
  } finally {
    deviceDisconnectButton.disabled = false;
  }
});

function appendChatMessage(role, content = "", isError = false) {
  const message = document.createElement("div");
  message.className = "chat-message " + (role === "user" ? "user" : "assistant");
  if (isError) message.classList.add("error");
  message.textContent = content;
  chatMessages.append(message);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  return message;
}

async function loadChatConversations() {
  try {
    const result = await desktop.listConversations();
    const conversations = Array.isArray(result.conversations) ? result.conversations : [];
    chatConversations.replaceChildren();
    const newOption = document.createElement("option");
    newOption.value = "";
    newOption.textContent = "Nueva conversación";
    chatConversations.append(newOption);
    for (const conversation of conversations) {
      const option = document.createElement("option");
      option.value = conversation.id;
      const title = conversation.title || conversation.preview || "Conversación";
      option.textContent = title.slice(0, 72);
      chatConversations.append(option);
    }
    chatConversations.value = currentConversationId || "";
  } catch (error) {
    chatStatus.textContent = "No se pudieron cargar las conversaciones: " + error.message;
  }
}

async function loadChatConversation(conversationId) {
  try {
    const result = await desktop.getConversation(conversationId);
    currentConversationId = conversationId;
    chatMessages.replaceChildren();
    for (const message of result.messages || []) {
      if (message.role === "user" || message.role === "assistant") {
        appendChatMessage(message.role, message.content || "");
      }
    }
    chatConversations.value = conversationId;
    chatStatus.textContent = "Conversación cargada.";
  } catch (error) {
    chatStatus.textContent = "No se pudo abrir la conversación: " + error.message;
  }
}

chatConversations.addEventListener("change", async () => {
  const conversationId = chatConversations.value;
  if (!conversationId) {
    currentConversationId = null;
    chatMessages.replaceChildren();
    chatStatus.textContent = "Nueva conversación.";
    return;
  }
  await loadChatConversation(conversationId);
});

chatNewButton.addEventListener("click", () => {
  currentConversationId = null;
  chatConversations.value = "";
  chatMessages.replaceChildren();
  chatStatus.textContent = "Nueva conversación.";
  chatInput.focus();
});

chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = chatInput.value.trim();
  if (!message || !chatAvailable || activeChatStreamId) return;

  const streamId = window.crypto.randomUUID();
  activeChatStreamId = streamId;
  appendChatMessage("user", message);
  activeAssistantMessage = appendChatMessage("assistant", "");
  chatInput.value = "";
  setChatAvailability(true, "Generando respuesta…");
  chatCancelButton.hidden = false;

  try {
    await desktop.startChatStream({
      streamId,
      message,
      agent: "tutor",
      conversationId: currentConversationId,
    });
  } catch (error) {
    activeChatStreamId = null;
    if (activeAssistantMessage) {
      activeAssistantMessage.textContent = error.message;
      activeAssistantMessage.classList.add("error");
    }
    chatCancelButton.hidden = true;
    setChatAvailability(chatAvailable, "No se pudo iniciar la respuesta.");
  }
});

chatCancelButton.addEventListener("click", async () => {
  if (!activeChatStreamId) return;
  chatCancelButton.disabled = true;
  chatStatus.textContent = "Deteniendo generación…";
  try {
    await desktop.cancelChatStream(activeChatStreamId);
  } catch (error) {
    chatStatus.textContent = error.message;
  } finally {
    chatCancelButton.disabled = false;
  }
});

desktop.onChatStreamEvent(({ streamId, event, payload }) => {
  if (streamId !== activeChatStreamId) return;
  if (event === "start") {
    currentConversationId = payload.conversation_id;
    chatConversations.value = currentConversationId;
    chatStatus.textContent = "Respuesta en curso…";
  } else if (event === "token") {
    if (activeAssistantMessage) activeAssistantMessage.textContent += payload.content;
    chatMessages.scrollTop = chatMessages.scrollHeight;
  } else if (event === "done") {
    activeChatStreamId = null;
    chatCancelButton.hidden = true;
    setChatAvailability(chatAvailable, "Respuesta completada.");
    loadChatConversations();
  } else if (event === "error") {
    activeChatStreamId = null;
    chatCancelButton.hidden = true;
    const message = payload.message || payload.error || payload.detail || "Error al generar la respuesta.";
    if (activeAssistantMessage) {
      activeAssistantMessage.textContent = message;
      activeAssistantMessage.classList.add("error");
    }
    setChatAvailability(chatAvailable, message);
    if (payload.status === 401) void refreshDeviceStatus();
  }
});

refreshDeviceStatus();


remoteWorkspaceSelect.addEventListener("change", openSelectedRemoteWorkspace);
document.querySelector("#remote-workspace-refresh").addEventListener("click", async () => {
  try {
    await loadRemoteWorkspaces();
    remoteWorkspaceStatus.textContent = "Lista de workspaces actualizada.";
  } catch (error) {
    remoteWorkspaceStatus.textContent = error.message;
  }
});
document.querySelector("#remote-workspace-create").addEventListener("click", createRemoteWorkspace);
document.querySelector("#template-preview").addEventListener("click", previewSelectedTemplate);
document.querySelector("#template-create").addEventListener("click", instantiateSelectedTemplate);
document.querySelector("#patch-generate-form").addEventListener("submit", generatePatchFromPrompt);
patchApproveButton.addEventListener("click", approvePendingPatch);
document.querySelector("#patch-close").addEventListener("click", closePatchReview);

document.querySelector("#open-workspace").addEventListener("click", openWorkspace);
document.querySelector("#welcome-open").addEventListener("click", openWorkspace);
document.querySelector("#refresh-tree").addEventListener("click", refreshTree);
document.querySelector("#git-refresh").addEventListener("click", refreshGitOverview);
document.querySelector("#new-file").addEventListener("click", createNewFile);
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    saveActiveDocument();
  }
});

document.querySelector("#terminal-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.querySelector("#terminal-command");
  const command = input.value.trim();
  if (!command) return;
  if (!workspace) {
    setStatus("Abre un proyecto antes de usar la terminal.", true);
    return;
  }
  if (workspace.remote) {
    setStatus("La terminal no está habilitada para workspaces remotos.", true);
    return;
  }
  input.value = "";
  terminalOutput.textContent += "\n\nPS> " + command + "\n";
  document.querySelector("#terminal-status").textContent = "Ejecutando…";
  try {
    const result = await desktop.runPowerShell(command);
    terminalOutput.textContent += result.stdout + result.stderr;
    if (result.cancelled) terminalOutput.textContent += "\n[Comando cancelado]";
    if (result.timedOut) terminalOutput.textContent += "\n[Tiempo máximo alcanzado]";
    if (result.outputTruncated) terminalOutput.textContent += "\n[Salida truncada]";
    if (!result.cancelled) terminalOutput.textContent += "\n[exit " + result.exitCode + "]";
    document.querySelector("#terminal-status").textContent = "Finalizado";
  } catch (error) {
    terminalOutput.textContent += "\n" + error.message;
    document.querySelector("#terminal-status").textContent = "Error";
  }
  terminalOutput.scrollTop = terminalOutput.scrollHeight;
});
