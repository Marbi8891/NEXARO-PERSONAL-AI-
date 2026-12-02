"use strict";

function createWorkspaceState() {
  let current = null;
  return {
    openLocal(root) {
      if (typeof root !== "string" || !root) {
        throw new Error("La ruta del workspace local no es válida.");
      }
      current = { mode: "local", root };
      return current;
    },
    openRemote() {
      current = { mode: "remote", root: null };
      return current;
    },
    clear() {
      current = null;
    },
    get() {
      return current;
    },
    requireLocal() {
      if (!current || current.mode !== "local" || !current.root) {
        throw new Error("No hay un workspace local abierto.");
      }
      return current.root;
    },
    isLocal(root) {
      return Boolean(current && current.mode === "local" && current.root === root);
    },
  };
}

module.exports = { createWorkspaceState };
