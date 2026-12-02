const { app, BrowserWindow, dialog, ipcMain, shell } = require("electron");
const fs = require("node:fs/promises");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { resolveExistingPath, resolveWritePath } = require("./workspace-security.cjs");

const MAX_FILE_BYTES = 1024 * 1024;
const MAX_COMMAND_CHARS = 8000;
const MAX_TERMINAL_OUTPUT = 1024 * 1024;
const COMMAND_TIMEOUT_MS = 120000;
let mainWindow;
let workspaceRoot = null;

function requireWorkspace() {
  if (!workspaceRoot) throw new Error("Abre primero una carpeta de proyecto.");
  return workspaceRoot;
}

function registerWorkspaceHandlers() {
  ipcMain.handle("workspace:open", async () => {
    const result = await dialog.showOpenDialog(mainWindow, { title: "Abrir proyecto", properties: ["openDirectory"] });
    if (result.canceled || !result.filePaths[0]) return null;
    workspaceRoot = await fs.realpath(result.filePaths[0]);
    return { name: path.basename(workspaceRoot), root: workspaceRoot };
  });
  ipcMain.handle("workspace:get", () => workspaceRoot ? { name: path.basename(workspaceRoot), root: workspaceRoot } : null);
  ipcMain.handle("workspace:list", async (_event, relativePath = "") => {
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
  ipcMain.handle("workspace:read", async (_event, relativePath) => {
    const filePath = resolveExistingPath(requireWorkspace(), relativePath);
    const stat = await fs.stat(filePath);
    if (!stat.isFile()) throw new Error("La ruta no es un archivo.");
    if (stat.size > MAX_FILE_BYTES) throw new Error("El archivo supera el límite de 1 MB.");
    const content = await fs.readFile(filePath, "utf8");
    if (content.includes("\0")) throw new Error("El archivo parece binario y no se puede abrir en el editor.");
    return content;
  });
  ipcMain.handle("workspace:create", async (_event, relativePath) => {
    const filePath = resolveWritePath(requireWorkspace(), relativePath);
    const handle = await fs.open(filePath, "wx", 0o600);
    await handle.close();
    return { created: true };
  });
  ipcMain.handle("workspace:write", async (_event, relativePath, content) => {
    if (typeof content !== "string" || Buffer.byteLength(content, "utf8") > MAX_FILE_BYTES) throw new Error("El contenido supera el límite de 1 MB.");
    const filePath = resolveWritePath(requireWorkspace(), relativePath);
    const stat = await fs.lstat(filePath);
    if (!stat.isFile() || stat.isSymbolicLink()) throw new Error("Solo se pueden guardar archivos normales.");
    await fs.writeFile(filePath, content, { encoding: "utf8", mode: 0o600 });
    return { saved: true };
  });
}

function killProcessTree(child) {
  if (process.platform === "win32" && child.pid) {
    const killer = spawn("taskkill.exe", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
    killer.on("error", () => child.kill());
  } else {
    child.kill();
  }
}

function runPowerShell(command) {
  requireWorkspace();
  if (typeof command !== "string" || !command.trim() || command.length > MAX_COMMAND_CHARS) {
    throw new Error("Escribe un comando de PowerShell de hasta 8.000 caracteres.");
  }
  return new Promise((resolve, reject) => {
    const child = spawn("powershell.exe", ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command], {
      cwd: workspaceRoot, windowsHide: true, shell: false, env: process.env,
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
    const allowed = app.isPackaged ? url.startsWith("file://") : url.startsWith("http://127.0.0.1:5173/");
    if (!allowed) event.preventDefault();
  });
  if (app.isPackaged) mainWindow.loadFile(path.join(__dirname, "../dist/index.html"));
  else mainWindow.loadURL("http://127.0.0.1:5173/");
}

app.whenReady().then(() => {
  registerWorkspaceHandlers();
  ipcMain.handle("terminal:run", (_event, command) => runPowerShell(command));
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});
app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
