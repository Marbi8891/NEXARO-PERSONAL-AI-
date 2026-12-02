const { contextBridge, ipcRenderer } = require("electron");
contextBridge.exposeInMainWorld("nexaroDesktop", Object.freeze({
  openWorkspace: () => ipcRenderer.invoke("workspace:open"),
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
