const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("nexaroDesktop", Object.freeze({
  openWorkspace: () => ipcRenderer.invoke("workspace:open"),
  setRemoteWorkspaceMode: () => ipcRenderer.invoke("workspace:set-remote-mode"),
  getWorkspace: () => ipcRenderer.invoke("workspace:get"),
  listDirectory: (relativePath = "") => ipcRenderer.invoke("workspace:list", relativePath),
  readFile: (relativePath) => ipcRenderer.invoke("workspace:read", relativePath),
  createFile: (relativePath) => ipcRenderer.invoke("workspace:create", relativePath),
  writeFile: (relativePath, content) => ipcRenderer.invoke("workspace:write", relativePath, content),
  getGitOverview: () => ipcRenderer.invoke("git:overview"),
  getCoreSettings: () => ipcRenderer.invoke("core:get-settings"),
  setCoreBaseUrl: (baseUrl) => ipcRenderer.invoke("core:set-base-url", baseUrl),
  checkCoreHealth: () => ipcRenderer.invoke("core:check-health"),
  getDeviceStatus: () => ipcRenderer.invoke("device:get-status"),
  startDevicePairing: () => ipcRenderer.invoke("device:start-pairing"),
  pollDevicePairing: () => ipcRenderer.invoke("device:poll-pairing"),
  disconnectDevice: () => ipcRenderer.invoke("device:disconnect"),
  cancelDevicePairing: () => ipcRenderer.invoke("device:cancel-pairing"),
  listRemoteWorkspaces: () => ipcRenderer.invoke("remote-workspace:list"),
  createRemoteWorkspace: (name, projectId = null) => ipcRenderer.invoke("remote-workspace:create", name, projectId),
  listRemoteFiles: (workspaceId, relativePath = "") => ipcRenderer.invoke("remote-workspace:list-files", workspaceId, relativePath),
  readRemoteFile: (workspaceId, relativePath) => ipcRenderer.invoke("remote-workspace:read-file", workspaceId, relativePath),
  listProjectTemplates: () => ipcRenderer.invoke("project-factory:list-templates"),
  previewProjectTemplate: (templateId, version) => ipcRenderer.invoke("project-factory:preview-template", templateId, version),
  instantiateProjectTemplate: (templateId, version, name, projectId = null) => ipcRenderer.invoke("project-factory:instantiate-template", templateId, version, name, projectId),
  generatePatch: (workspaceId, prompt, paths = [], allowCloud = false) => ipcRenderer.invoke("patch:generate", workspaceId, prompt, paths, allowCloud),
  proposePatch: (workspaceId, summary, operation) => ipcRenderer.invoke("patch:propose", workspaceId, summary, operation),
  getPatch: (workspaceId, patchId) => ipcRenderer.invoke("patch:get", workspaceId, patchId),
  approveAndApplyPatch: (workspaceId, patchId, patchHash) => ipcRenderer.invoke("patch:approve-apply", workspaceId, patchId, patchHash),
  listConversations: () => ipcRenderer.invoke("chat:list-conversations"),
  getConversation: (conversationId) => ipcRenderer.invoke("chat:get-conversation", conversationId),
  startChatStream: (payload) => ipcRenderer.invoke("chat:start-stream", payload),
  cancelChatStream: (streamId) => ipcRenderer.invoke("chat:cancel-stream", streamId),
  onChatStreamEvent: (callback) => {
    if (typeof callback !== "function") throw new TypeError("callback must be a function");
    const listener = (_event, payload) => callback(payload);
    ipcRenderer.on("chat:stream:event", listener);
    return () => ipcRenderer.removeListener("chat:stream:event", listener);
  },
  runPowerShell: (command) => ipcRenderer.invoke("terminal:run", command),
}));
