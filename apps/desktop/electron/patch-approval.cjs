"use strict";

function approvalOptions(patch) {
  if (
    !patch ||
    typeof patch.patch_hash !== "string" ||
    !/^[a-f0-9]{64}$/.test(patch.patch_hash) ||
    !patch.patch ||
    !Array.isArray(patch.patch.operations)
  ) {
    throw new Error("El PatchSet no contiene los datos necesarios para aprobarlo.");
  }
  const changes = patch.patch.operations.map((item) => {
    const verb = item.operation === "delete"
      ? "BORRAR"
      : item.operation === "add"
        ? "AÑADIR"
        : "MODIFICAR";
    return verb + "  " + String(item.path || "(ruta desconocida)");
  }).join("\n");
  return {
    type: "warning",
    title: "Aprobar cambios de código",
    message: String(patch.summary || "NEXARO propone cambios en el workspace."),
    detail: changes + "\n\nSHA-256: " + patch.patch_hash + "\n\n" +
      String(patch.diff || "").slice(0, 7000),
    buttons: ["Aprobar y aplicar", "Cancelar"],
    defaultId: 1,
    cancelId: 1,
    noLink: true,
  };
}

async function confirmPatchAndApply({ dialog, window, patch, approve, apply }) {
  if (!dialog || typeof dialog.showMessageBox !== "function") {
    throw new Error("No está disponible el diálogo nativo de aprobación.");
  }
  if (typeof approve !== "function" || typeof apply !== "function") {
    throw new Error("No están disponibles las acciones del backend.");
  }
  const options = approvalOptions(patch);
  const result = window
    ? await dialog.showMessageBox(window, options)
    : await dialog.showMessageBox(options);
  if (result.response !== 0) return { approved: false, cancelled: true };
  await approve(patch.patch_hash);
  return apply(patch.patch_hash);
}

module.exports = { approvalOptions, confirmPatchAndApply };
