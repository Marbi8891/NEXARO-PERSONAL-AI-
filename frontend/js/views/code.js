// NEXARO CODE — primera entrega del Workbench integrado.
// Usa los workspaces aislados que ya existen en Agent Runtime. Solo lectura hasta disponer
// del Patch Engine integrado en main: nunca guarda ni ejecuta código directamente.
import { api } from "../api.js";
import { clear, h } from "../dom.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";

export async function codeView({ container, shell }) {
  shell.setTitle("NEXARO CODE");
  const page = h("section", { class: "page-body code-page" });
  const intro = h("header", { class: "code-intro" },
    h("div", {},
      h("p", { class: "eyebrow" }, "DEVELOPMENT WORKSPACE"),
      h("h2", {}, "Tu espacio de código"),
      h("p", { class: "muted" }, "Explora los archivos de tus proyectos y consulta su contenido desde NEXARO."),
    ),
    h("span", { class: "code-mode-pill", role: "status" }, "Solo lectura · Fase inicial"),
  );
  const projectSelect = h("select", { class: "input code-project-select", "aria-label": "Seleccionar proyecto" },
    h("option", { value: "" }, "Selecciona un proyecto"),
  );
  const refresh = h("button", { class: "button secondary", type: "button" }, "Actualizar");
  const toolbar = h("div", { class: "code-toolbar" },
    h("label", { class: "code-project-label" }, "Proyecto", projectSelect),
    h("div", { class: "code-toolbar-actions" }, refresh),
  );
  const workspace = h("div", { class: "code-workspace" });
  const explorer = h("aside", { class: "code-explorer", "aria-label": "Explorador de archivos" });
  const editor = h("section", { class: "code-editor", "aria-label": "Editor de código" });
  workspace.append(explorer, editor);
  page.append(intro, toolbar, workspace);
  container.append(page);

  let projects = [];
  let selectedProject = null;
  let currentPath = "";

  function showEditor(title, content = "", language = "Archivo") {
    clear(editor).append(
      h("div", { class: "code-editor-head" },
        h("span", { class: "code-file-dot", "aria-hidden": "true" }),
        h("strong", {}, title),
        h("span", { class: "code-language" }, language),
      ),
      h("pre", { class: "code-source", tabindex: "0", "aria-label": "Contenido de " + title }, content),
    );
  }

  function showEmpty(message, detail = "") {
    clear(editor).append(emptyState({ title: message, text: detail }));
  }

  function fileLanguage(path) {
    const ext = path.split(".").pop()?.toLowerCase();
    return ({ py: "Python", js: "JavaScript", mjs: "JavaScript", ts: "TypeScript", html: "HTML", css: "CSS", json: "JSON", md: "Markdown", rs: "Rust", yml: "YAML", yaml: "YAML", toml: "TOML", sql: "SQL", sh: "Shell", ps1: "PowerShell" })[ext] || "Texto";
  }

  async function openFile(path) {
    showEditor(path, "Cargando archivo…", fileLanguage(path));
    try {
      const file = await api.projectWorkspaceFile(selectedProject.id, path);
      showEditor(path, file.content, fileLanguage(path));
    } catch (error) {
      showEditor(path, error.message, "Error");
      toast(error.message, { error: true });
    }
  }

  async function openDirectory(path = "") {
    currentPath = path;
    clear(explorer).append(
      h("div", { class: "code-explorer-head" }, h("strong", {}, "EXPLORADOR"), h("span", {}, selectedProject.name)),
      breadcrumb(path),
      loadingState("Leyendo workspace…"),
    );
    try {
      const result = await api.projectWorkspaceFiles(selectedProject.id, path);
      const entries = [...(result.entries || [])].sort((a, b) => {
        if (a.kind !== b.kind) return a.kind === "directory" ? -1 : 1;
        return a.name.localeCompare(b.name, "es");
      });
      const list = h("div", { class: "code-file-list", role: "list" });
      if (!entries.length) list.append(h("p", { class: "code-empty-folder" }, "Esta carpeta está vacía."));
      for (const entry of entries) {
        const fullPath = path ? path + "/" + entry.name : entry.name;
        const isDirectory = ["directory", "dir", "folder"].includes(entry.kind);
        list.append(h("button", {
          class: "code-file-row" + (isDirectory ? " is-directory" : ""),
          type: "button",
          role: "listitem",
          onclick: () => isDirectory ? openDirectory(fullPath) : openFile(fullPath),
        },
        h("span", { class: "code-file-icon", "aria-hidden": "true" }, isDirectory ? "▸" : "{}"),
        h("span", { class: "code-file-name" }, entry.name),
        !isDirectory ? h("span", { class: "code-file-size" }, formatSize(entry.size)) : null,
        ));
      }
      clear(explorer).append(
        h("div", { class: "code-explorer-head" }, h("strong", {}, "EXPLORADOR"), h("span", {}, selectedProject.name)),
        breadcrumb(path), list,
      );
    } catch (error) {
      clear(explorer).append(errorState(error.message, { onRetry: () => openDirectory(path) }));
    }
  }

  function breadcrumb(path) {
    const nodes = [h("button", { class: "code-crumb", type: "button", onclick: () => openDirectory("") }, selectedProject?.name || "Raíz")];
    const parts = path ? path.split("/") : [];
    let accumulated = "";
    for (const part of parts) {
      accumulated = accumulated ? accumulated + "/" + part : part;
      const target = accumulated;
      nodes.push(h("span", { class: "code-crumb-separator", "aria-hidden": "true" }, "/"));
      nodes.push(h("button", { class: "code-crumb", type: "button", onclick: () => openDirectory(target) }, part));
    }
    return h("nav", { class: "code-breadcrumb", "aria-label": "Ruta actual" }, nodes);
  }

  function formatSize(size) {
    if (!Number.isFinite(size)) return "";
    if (size < 1024) return size + " B";
    if (size < 1024 * 1024) return (size / 1024).toFixed(1) + " KB";
    return (size / (1024 * 1024)).toFixed(1) + " MB";
  }

  async function selectProject(projectId) {
    selectedProject = projects.find((project) => project.id === projectId) || null;
    if (!selectedProject) {
      clear(explorer);
      showEmpty("Selecciona un proyecto", "El explorador mostrará aquí los archivos de su workspace.");
      return;
    }
    showEditor("NEXARO CODE", "Selecciona un archivo en el explorador para consultar su contenido.");
    clear(explorer).append(loadingState("Comprobando workspace…"));
    try {
      const status = await api.projectWorkspace(selectedProject.id);
      if (status.status === "absent") {
        clear(explorer).append(
          h("div", { class: "code-provision" },
            h("h3", {}, "Workspace sin crear"),
            h("p", {}, "NEXARO necesita preparar el espacio aislado del proyecto antes de mostrar sus archivos."),
            h("button", { class: "button primary", type: "button", onclick: provision }, "Crear workspace"),
          ),
        );
        showEmpty("Workspace pendiente", "Al crearlo, podrás navegar por sus archivos.");
        return;
      }
      await openDirectory("");
    } catch (error) {
      clear(explorer).append(errorState(error.message, { onRetry: () => selectProject(projectId) }));
      showEmpty("No se pudo abrir el workspace", "Comprueba el estado del proyecto y vuelve a intentarlo.");
    }
  }

  async function provision() {
    if (!selectedProject) return;
    try {
      await api.provisionProjectWorkspace(selectedProject.id);
      toast("Workspace creado.");
      await openDirectory("");
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  async function loadProjects() {
    clear(explorer).append(loadingState("Cargando proyectos…"));
    try {
      const result = await api.projects();
      projects = result.projects || [];
      projectSelect.replaceChildren(h("option", { value: "" }, "Selecciona un proyecto"), ...projects.map((project) => h("option", { value: project.id }, project.name)));
      if (!projects.length) {
        clear(explorer).append(emptyState({ title: "No hay proyectos", text: "Crea primero un proyecto para usar NEXARO CODE." }));
        showEmpty("Sin proyectos", "Ve a Proyectos y crea tu primer espacio de trabajo.");
        return;
      }
      await selectProject(projects[0].id);
      projectSelect.value = projects[0].id;
    } catch (error) {
      clear(explorer).append(errorState(error.message, { onRetry: loadProjects }));
      showEmpty("No se pudieron cargar los proyectos");
    }
  }

  projectSelect.addEventListener("change", () => selectProject(projectSelect.value));
  refresh.addEventListener("click", () => selectedProject && openDirectory(currentPath));
  await loadProjects();
}
