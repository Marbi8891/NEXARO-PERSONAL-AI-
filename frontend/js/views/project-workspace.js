// Workspace del proyecto (APEX M1-M3): archivos aislados por proyecto y ejecución en el servicio
// `executor`. Cada ejecución muestra la operación EXACTA y exige aprobarla aquí. El navegador nunca
// envía «approved»: el servidor crea la aprobación, la decide (solo con sesión y Origin válidos) y
// la consume una sola vez para esa operación (ADR-0050, ADR-0051).
import { api } from "../api.js";
import { confirmDialog } from "../components/dialog.js";
import { toast } from "../components/toast.js";
import { append, clear, h } from "../dom.js";
import { formatBytes as kb } from "./files.js";

const TOOL = "python";
const join = (dir, name) => (dir ? `${dir}/${name}` : name);
const parent = (path) => path.split("/").slice(0, -1).join("/");

function commandFor(operation, params) {
  return operation === "python.unittest" ? "python3 -m unittest" : `python3 ./${params.path}`;
}

// Por qué no se puede ejecutar ahora mismo (null = se puede).
function executionBlocker(status) {
  if (!status?.enabled) return "La ejecución está desactivada en este servidor (AGENT_EXECUTION_ENABLED).";
  if (!status.executor?.reachable) return "El servicio ejecutor no responde: no se ejecuta nada.";
  if (!status.executor.verified) return "El ejecutor no ha podido verificar su aislamiento: no se ejecuta nada.";
  return null;
}

export function workspaceCard(projectId) {
  const card = h("section", { class: "card workspace-card", "aria-labelledby": "workspace-title" });
  const output = h("div", { class: "workspace-output", "aria-live": "polite" });
  let dir = "";
  let execution = null;

  async function run(operation, params) {
    const command = commandFor(operation, params);
    const confirmed = await confirmDialog({
      title: "Aprobar ejecución",
      message: `Se ejecutará «${command}» en el workspace aislado de este proyecto: sin red, sin acceso a tus datos y con tiempo y memoria limitados. La aprobación vale solo para esta operación y una sola vez.`,
      confirmLabel: "Aprobar y ejecutar",
    });
    if (!confirmed) return;
    clear(output).append(h("p", { class: "hint" }, `Ejecutando ${command}...`));
    try {
      const approval = await api.requestApproval(projectId, { tool: TOOL, operation, params });
      await api.approve(approval.id);
      const result = await api.execute(projectId, { approval_id: approval.id, operation, params });
      showResult(command, result);
    } catch (error) {
      clear(output);
      toast(error.message, { error: true });
    }
    await renderFiles();
  }

  function showResult(command, result) {
    const failed = result.exit_code !== 0;
    const notes = [
      result.timed_out ? "se agotó el tiempo" : null,
      result.truncated ? "la salida se recortó" : null,
      result.signal ? `terminado por la señal ${result.signal}` : null,
    ].filter(Boolean);
    append(clear(output), [
      h("div", { class: "section-heading" },
        h("h3", {}, command),
        h("button", { class: "text-link link-button", type: "button", onclick: () => clear(output) }, "Cerrar")),
      h("p", { class: failed ? "hint error-text" : "hint" },
        `Código de salida ${result.exit_code ?? "ninguno"}, en ${(result.duration_ms / 1000).toLocaleString("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} s`,
        notes.length ? `, ${notes.join(", ")}` : ""),
      result.stdout ? h("pre", { class: "code-block" }, result.stdout) : null,
      result.stderr ? h("pre", { class: "code-block workspace-stderr" }, result.stderr) : null,
      !result.stdout && !result.stderr ? h("p", { class: "hint" }, "Sin salida.") : null,
    ]);
  }

  function editor({ path = "", content = "", isNew = false }) {
    const pathInput = h("input", { id: "workspace-path", type: "text", value: path, required: true, maxlength: "512", readOnly: !isNew, spellcheck: "false" });
    const text = h("textarea", { id: "workspace-content", rows: "16", spellcheck: "false", class: "workspace-editor" });
    text.value = content;
    const canRun = !executionBlocker(execution) && path.endsWith(".py") && !isNew;

    async function save(event) {
      event.preventDefault();
      const target = pathInput.value.trim();
      try {
        await api.writeWorkspaceFile(projectId, target, text.value);
        toast("Archivo guardado.");
        dir = parent(target);
        await renderFiles();
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    async function remove() {
      const confirmed = await confirmDialog({ title: "Eliminar archivo", message: `Se eliminará «${path}» del workspace.`, confirmLabel: "Eliminar", danger: true });
      if (!confirmed) return;
      try {
        await api.deleteWorkspaceFile(projectId, path);
        toast("Archivo eliminado.");
        await renderFiles();
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    return h("form", { class: "stack", onsubmit: save },
      h("div", { class: "field" }, h("label", { for: "workspace-path" }, "Ruta"), pathInput,
        isNew ? h("span", { class: "hint" }, "Relativa al workspace, por ejemplo src/main.py.") : null),
      h("div", { class: "field" }, h("label", { for: "workspace-content" }, "Contenido"), text),
      h("div", { class: "form-actions" },
        h("button", { class: "button primary", type: "submit" }, "Guardar"),
        canRun ? h("button", { class: "button secondary", type: "button", onclick: () => run("python.run", { path }) }, "Ejecutar") : null,
        h("button", { class: "button secondary", type: "button", onclick: () => renderFiles() }, "Volver"),
        isNew ? null : h("button", { class: "button danger", type: "button", onclick: remove }, "Eliminar")),
    );
  }

  async function open(path) {
    try {
      const file = await api.workspaceFile(projectId, path);
      renderBody([editor({ path, content: file.content })]);
    } catch (error) {
      toast(error.status === 415 ? "Es un archivo binario: no se puede editar aquí." : error.message, { error: true });
    }
  }

  // `actions`: enlaces de la cabecera, como «Subir archivos» en la tarjeta de Archivos.
  function renderBody(children, actions = []) {
    // append() de dom.js: descarta los null (el append nativo los escribiría como texto «null»).
    append(clear(card), [h("div", { class: "section-heading" }, h("h2", { id: "workspace-title" }, "Workspace"), h("div", { class: "workspace-actions" }, actions)), children, output]);
  }
  const headingLink = (label, onclick) => h("button", { class: "text-link link-button", type: "button", onclick }, label);

  async function renderFiles() {
    let listing;
    let status;
    try {
      [listing, status] = await Promise.all([api.workspaceFiles(projectId, dir), api.workspace(projectId)]);
    } catch (error) {
      if (dir) {
        dir = "";
        return renderFiles();
      }
      renderBody([h("p", { class: "hint" }, error.message)]);
      return;
    }
    const blocker = executionBlocker(execution);
    const crumbs = dir.split("/").filter(Boolean);
    const breadcrumb = h("nav", { class: "workspace-path", "aria-label": "Carpeta actual" },
      h("button", { class: "text-link link-button", type: "button", onclick: () => { dir = ""; renderFiles(); } }, "workspace"),
      crumbs.map((name, index) => [" / ", h("button", { class: "text-link link-button", type: "button", onclick: () => { dir = crumbs.slice(0, index + 1).join("/"); renderFiles(); } }, name)]));
    const entries = listing.entries.length
      ? h("ul", { class: "recent-list workspace-files" }, listing.entries.map((entry) => {
        const path = join(dir, entry.name);
        const label = entry.kind === "dir" ? `${entry.name}/` : entry.name;
        const action = entry.kind === "dir"
          ? () => { dir = path; renderFiles(); }
          : entry.kind === "file" ? () => open(path) : null;
        return h("li", {},
          action
            ? h("button", { class: "workspace-entry", type: "button", onclick: action },
              h("span", { class: "recent-copy" }, h("strong", {}, label), entry.kind === "file" ? h("small", {}, kb(entry.size)) : null))
            : h("span", { class: "recent-copy" }, h("strong", {}, label), h("small", {}, "enlace u otro tipo: no se abre")),
          entry.kind === "file" && entry.name.endsWith(".py") && !blocker
            ? h("button", { class: "text-link link-button", type: "button", onclick: () => run("python.run", { path }) }, "Ejecutar")
            : null);
      }))
      : h("p", { class: "hint" }, dir ? "Carpeta vacía." : "El workspace está vacío. Crea un archivo para empezar.");
    renderBody([
      h("p", { class: "hint" }, `${kb(status.usage.bytes)} de ${kb(status.limits.quota_bytes)}, ${status.usage.entries} de ${status.limits.max_entries} entradas`),
      breadcrumb,
      entries,
      blocker ? h("p", { class: "hint" }, blocker) : null,
    ], [
      blocker ? null : headingLink("Ejecutar tests", () => run("python.unittest", {})),
      headingLink("Nuevo archivo", () => renderBody([editor({ path: dir ? `${dir}/` : "", isNew: true })])),
    ]);
  }

  async function provision() {
    try {
      await api.provisionWorkspace(projectId);
      await renderFiles();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  async function load() {
    renderBody([h("p", { class: "hint" }, "Cargando workspace...")]);
    let status;
    try {
      [status, execution] = await Promise.all([
        api.workspace(projectId),
        api.executionStatus().catch(() => ({ enabled: false })),
      ]);
    } catch (error) {
      renderBody([h("p", { class: "hint" }, error.message)]);
      return;
    }
    if (status.status === "absent") {
      renderBody([
        h("p", { class: "hint" }, "Un espacio de archivos aislado para este proyecto. Solo tú puedes verlo; entra en las copias de seguridad."),
        h("button", { class: "button secondary", type: "button", onclick: provision }, "Crear workspace")]);
      return;
    }
    await renderFiles();
  }

  load();
  return card;
}
