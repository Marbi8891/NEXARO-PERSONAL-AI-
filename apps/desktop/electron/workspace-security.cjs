const fs = require("node:fs");
const path = require("node:path");

function isWithinDirectory(root, candidate) {
  const relative = path.relative(root, candidate);
  return relative === "" || (relative !== ".." && !relative.startsWith(".." + path.sep) && !path.isAbsolute(relative));
}
function validateRelativePath(relativePath) {
  if (typeof relativePath !== "string" || relativePath.includes("\0")) throw new Error("Ruta no válida.");
  if (path.isAbsolute(relativePath) || path.win32.isAbsolute(relativePath) || path.win32.parse(relativePath).root) throw new Error("La ruta debe ser relativa al workspace.");
  if (relativePath.split(/[\\/]+/).some((segment) => segment === "..")) throw new Error("La ruta sale del workspace.");
  return relativePath;
}
function resolveExistingPath(workspaceRoot, relativePath) {
  validateRelativePath(relativePath);
  const root = fs.realpathSync(workspaceRoot);
  const candidate = path.resolve(root, relativePath || ".");
  if (!isWithinDirectory(root, candidate)) throw new Error("La ruta sale del workspace.");
  const realCandidate = fs.realpathSync(candidate);
  if (!isWithinDirectory(root, realCandidate)) throw new Error("La ruta apunta fuera del workspace.");
  return realCandidate;
}
function resolveWritePath(workspaceRoot, relativePath) {
  validateRelativePath(relativePath);
  if (!relativePath || relativePath.endsWith("/") || relativePath.endsWith("\\")) throw new Error("Se necesita una ruta de archivo.");
  const root = fs.realpathSync(workspaceRoot);
  const candidate = path.resolve(root, relativePath);
  if (!isWithinDirectory(root, candidate)) throw new Error("La ruta sale del workspace.");
  const parent = fs.realpathSync(path.dirname(candidate));
  if (!isWithinDirectory(root, parent)) throw new Error("El directorio de destino sale del workspace.");
  const target = path.join(parent, path.basename(candidate));
  if (fs.existsSync(target)) {
    const stat = fs.lstatSync(target);
    if (stat.isSymbolicLink() || !stat.isFile()) throw new Error("Solo se pueden sobrescribir archivos normales.");
  }
  return target;
}
module.exports = { isWithinDirectory, validateRelativePath, resolveExistingPath, resolveWritePath };
