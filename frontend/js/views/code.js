// NEXARO CODE — editor propio con cambios supervisados.
// Las ediciones nunca escriben directamente: primero generan un PatchSet,
// muestran el diff y requieren aprobación explícita antes de aplicar.
import { api } from "../api.js";
import { clear, h } from "../dom.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";

export async function codeView({ container, shell }) {
  shell.setTitle("NEXARO CODE");
  const page = h("section", { class: "page-body code-page" });
  const projectSelect = h("select", { class: "input code-project-select", "aria-label": "Seleccionar proyecto" },
    h("option", { value: "" }, "Selecciona un proyecto"),
  );
  const refresh = h("button", { class: "button secondary", type: "button" }, "Actualizar");
  const toolbar = h("div", { class: "code-toolbar" },
    h("label", { class: "code-project-label" }, "Proyecto", projectSelect),
    h("div", { class: "code-toolbar-actions" }, refresh),
  );
  const intro = h("header", { class: "code-intro" },
    h("div", {},
      h("p", { class: "eyebrow" }, "DEVELOPMENT WORKSPACE"),
      h("h2", {}, "Tu espacio de código"),
      h("p", { class: "muted" }, "Edita archivos de tus proyectos y aplica cambios mediante propuestas revisables."),
    ),
    h("span", { class: "code-mode-pill", role: "status" }, "Edición supervisada · Sin ejecución"),
  );
  const workspace = h("div", { class: "code-workspace" });
  const explorer = h("aside", { class: "code-explorer", "aria-label": "Explorador de archivos" });
  const editorPanel = h("section", { class: "code-editor", "aria-label": "Editor de código" });
  workspace.append(explorer, editorPanel);
  page.append(intro, toolbar, workspace);
  container.append(page);

  let projects = [];
  let selectedProject = null;
  let workspaceId = null;
  let currentPath = "";
  let currentFile = null;
  let editorInput = null;
  let pendingPatch = null;
  let assistantPrompt = null;
  let assistantOutput = null;
  let assistantUseButton = null;
  let assistantButton = null;

  function language(path) {
    const ext = path.split(".").pop()?.toLowerCase();
    return ({ py: "Python", js: "JavaScript", mjs: "JavaScript", ts: "TypeScript", html: "HTML", css: "CSS", json: "JSON", md: "Markdown", rs: "Rust", yml: "YAML", yaml: "YAML", toml: "TOML", sql: "SQL", sh: "Shell", ps1: "PowerShell" })[ext] || "Texto";
  }

  async function sha256(value) {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  function showEditorMessage(title, detail = "") {
    currentFile = null;
    editorInput = null;
    pendingPatch = null;
    assistantPrompt = null;
    assistantOutput = null;
    assistantUseButton = null;
    assistantButton = null;
    clear(editorPanel).append(emptyState({ title, text: detail }));
  }

  function breadcrumb(path) {
    const nodes = [h("button", { class: "code-crumb", type: "button", onclick: () => openDirectory("") }, selectedProject?.name || "Raíz")];
    let accumulated = "";
    for (const part of (path ? path.split("/") : [])) {
      accumulated = accumulated ? accumulated + "/" + part : part;
      const target = accumulated;
      nodes.push(h("span", { class: "code-crumb-separator", "aria-hidden": "true" }, "/"));
      nodes.push(h("button", { class: "code-crumb", type: "button", onclick: () => openDirectory(target) }, part));
    }
    return h("nav", { class: "code-breadcrumb", "aria-label": "Ruta actual" }, nodes);
  }

  function renderPatchPanel(panel) {
    clear(panel);
    if (!pendingPatch) return;
    panel.append(
      h("div", { class: "code-patch-heading" },
        h("strong", {}, "Revisión del cambio"),
        h("span", { class: "code-patch-status" }, pendingPatch.status || "pending_approval"),
      ),
      h("p", { class: "muted" }, "Hash SHA-256: " + pendingPatch.patch_hash),
      h("pre", { class: "code-diff", tabindex: "0", "aria-label": "Diff del PatchSet" }, pendingPatch.diff || "No hay diff disponible."),
    );
    if (pendingPatch.status === "pending_approval") {
      panel.append(h("button", {
        class: "button secondary",
        type: "button",
        onclick: approvePatch,
      }, "Aprobar este cambio"));
    } else if (pendingPatch.status === "approved") {
      panel.append(h("p", { class: "code-approval-note" }, "Aprobado. La aplicación modificará únicamente los archivos incluidos en este PatchSet."));
      panel.append(h("button", {
        class: "button primary",
        type: "button",
        onclick: applyPatch,
      }, "Aplicar cambios aprobados"));
    } else if (pendingPatch.status === "applied") {
      panel.append(h("p", { class: "code-approval-note" }, "Cambios aplicados. No se ha ejecutado código."));
    }
  }

  async function loadPatch(patchId) {
    const detail = await api.patchSet(workspaceId, patchId);
    pendingPatch = detail;
    renderPatchPanel(patchPanel);
  }

  async function proposeChanges() {
    if (!currentFile || !editorInput || !workspaceId) return;
    const content = editorInput.value;
    if (content === currentFile.content) {
      toast("No hay cambios que proponer.");
      return;
    }
    proposeButton.disabled = true;
    try {
      const patch = await api.createPatchSet(workspaceId, {
        summary: "Actualizar " + currentFile.path,
        operations: [{
          operation: "modify",
          path: currentFile.path,
          content,
          content_sha256: await sha256(content),
          base_sha256: currentFile.sha256,
          reason: "Cambio preparado y revisado en el editor de NEXARO CODE",
        }],
      });
      pendingPatch = await api.patchSet(workspaceId, patch.id);
      renderPatchPanel(patchPanel);
      toast("Propuesta creada. Revisa el diff antes de aprobar.");
    } catch (error) {
      toast(error.message, { error: true });
    } finally {
      proposeButton.disabled = false;
    }
  }

  function redactSensitive(value) {
    return value
      .replace(/-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/g, "[CLAVE PRIVADA OMITIDA]")
      .replace(/(^|\n)(\s*(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd|secret)\s*[:=]\s*)[^\r\n]+/gi, "$1$2[VALOR OMITIDO]")
      .replace(/((?:["\x27]?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd|secret)["\x27]?)\s*:\s*["\x27]?)[^"\x27,;\r\n]+/gi, "$1[VALOR OMITIDO]");
  }

  async function askMilo() {
    if (!currentFile || !editorInput || !assistantPrompt || !selectedProject) return;
    const requestText = assistantPrompt.value.trim();
    if (!requestText) return toast("Escribe qué cambio necesitas.", { error: true });
    assistantButton.disabled = true;
    assistantOutput.textContent = "Milo está analizando el archivo…";
    assistantUseButton.disabled = true;
    const context = redactSensitive(editorInput.value).slice(0, 12_000);
    const message = [
      "Actúa como asistente de programación dentro de NEXARO CODE.",
      "Analiza el archivo y la petición. Devuelve una propuesta de contenido completo para el archivo, sin ejecutar código y sin afirmar que has guardado cambios.",
      "Si falta información, pregunta antes de inventar APIs o dependencias.",
      "Archivo: " + currentFile.path,
      "Lenguaje: " + language(currentFile.path),
      "Contenido actual (máximo 12.000 caracteres, con patrones de secretos conocidos ocultos):",
      context,
      "Petición del usuario:",
      requestText,
    ].join("\n\n");
    let answer = "";
    let failure = null;
    try {
      await api.chatStream(message, null, {
        projectId: selectedProject.id,
        agent: "general",
        onEvent(item) {
          if (item.event === "token") {
            answer += item.content || "";
            assistantOutput.textContent = answer;
          } else if (item.event === "error") {
            failure = item.message || "No se pudo completar la petición.";
          }
        },
      });
      if (failure) throw new Error(failure);
      if (!answer.trim()) throw new Error("Milo no ha devuelto una propuesta.");
      assistantUseButton.disabled = false;
    } catch (error) {
      assistantOutput.textContent = error.message;
      toast(error.message, { error: true });
    } finally {
      assistantButton.disabled = false;
    }
  }

  function useMiloSuggestion() {
    if (!editorInput || !assistantOutput?.textContent) return;
    const answer = assistantOutput.textContent.trim();
    const cleaned = answer.replace(/^\s*```[a-zA-Z0-9_-]*\s*\n/, "").replace(/\n```\s*$/, "");
    editorInput.value = cleaned;
    assistantUseButton.disabled = true;
    toast("Propuesta colocada en el editor. Revísala y genera un PatchSet.");
  }

  async function approvePatch() {
    if (!pendingPatch) return;
    try {
      await api.approvePatchSet(workspaceId, pendingPatch.id, pendingPatch.patch_hash);
      await loadPatch(pendingPatch.id);
      toast("Propuesta aprobada.");
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  async function applyPatch() {
    if (!pendingPatch || pendingPatch.status !== "approved") return;
    try {
      await api.applyPatchSet(workspaceId, pendingPatch.id, pendingPatch.patch_hash);
      await loadPatch(pendingPatch.id);
      toast("Cambios aplicados al workspace.");
      await openFile(currentFile.path);
      await openDirectory(currentPath);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  const patchPanel = h("section", { class: "code-patch-panel", "aria-live": "polite" });
  const proposeButton = h("button", {
    class: "button primary",
    type: "button",
    onclick: proposeChanges,
  }, "Proponer cambios");

  async function openFile(path) {
    clear(editorPanel).append(loadingState("Leyendo archivo…"));
    try {
      const file = await api.workspaceFile(workspaceId, path);
      currentFile = file;
      pendingPatch = null;
      const head = h("div", { class: "code-editor-head" },
        h("div", { class: "code-file-dot", "aria-hidden": "true" }),
        h("strong", {}, file.path),
        h("span", { class: "code-language" }, language(file.path)),
      );
      editorInput = h("textarea", {
        class: "code-source-input",
        spellcheck: "false",
        autocomplete: "off",
        autocapitalize: "off",
        wrap: "off",
        "aria-label": "Editar " + file.path,
      });
      editorInput.value = file.content;
      const actions = h("div", { class: "code-editor-actions" },
        h("span", { class: "muted" }, "Los cambios no se guardan hasta aprobar y aplicar la propuesta."),
        proposeButton,
      );
      assistantPrompt = h("textarea", {
        class: "code-assistant-prompt",
        rows: "2",
        maxlength: "2000",
        placeholder: "Pide a Milo una mejora, corrección o explicación del archivo…",
        "aria-label": "Instrucciones para Milo",
      });
      assistantOutput = h("pre", { class: "code-assistant-output", "aria-live": "polite" }, "La propuesta de Milo aparecerá aquí. No se aplicará automáticamente.");
      assistantButton = h("button", { class: "button secondary", type: "button", onclick: askMilo }, "Consultar a Milo");
      assistantUseButton = h("button", { class: "button secondary", type: "button", disabled: true, onclick: useMiloSuggestion }, "Usar propuesta en el editor");
      const assistant = h("section", { class: "code-assistant" },
        h("div", { class: "code-assistant-heading" },
          h("strong", {}, "Asistente de código · Milo"),
          h("span", { class: "muted" }, "Revisa secretos antes de enviar; la redacción automática es parcial"),
        ),
        assistantPrompt,
        h("div", { class: "code-assistant-actions" }, assistantButton, assistantUseButton),
        assistantOutput,
      );
      clear(editorPanel).append(head, editorInput, actions, assistant, patchPanel);
      renderPatchPanel(patchPanel);
    } catch (error) {
      clear(editorPanel).append(errorState(error.message, { onRetry: () => openFile(path) }));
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
      const result = await api.workspaceFiles(workspaceId, path);
      const entries = [...(result.files || [])].sort((a, b) => {
        if (a.kind !== b.kind) return a.kind === "directory" ? -1 : 1;
        return a.path.localeCompare(b.path, "es");
      });
      const list = h("div", { class: "code-file-list", role: "list" });
      if (!entries.length) list.append(h("p", { class: "code-empty-folder" }, "Esta carpeta está vacía."));
      for (const entry of entries) {
        const name = entry.path.split("/").pop();
        const isDirectory = entry.kind === "directory";
        list.append(h("button", {
          class: "code-file-row" + (isDirectory ? " is-directory" : ""),
          type: "button",
          role: "listitem",
          onclick: () => isDirectory ? openDirectory(entry.path) : openFile(entry.path),
        },
        h("span", { class: "code-file-icon", "aria-hidden": "true" }, isDirectory ? "▸" : "{}"),
        h("span", { class: "code-file-name" }, name),
        !isDirectory ? h("span", { class: "code-file-size" }, Number.isFinite(entry.size_bytes) ? entry.size_bytes + " B" : "") : null,
        ));
      }
      clear(explorer).append(
        h("div", { class: "code-explorer-head" }, h("strong", {}, "EXPLORADOR"), h("span", {}, selectedProject.name)),
        breadcrumb(path),
        list,
      );
    } catch (error) {
      clear(explorer).append(errorState(error.message, { onRetry: () => openDirectory(path) }));
    }
  }

  async function registerWorkspace() {
    const result = await api.workspaces();
    let workspace = (result.workspaces || []).find((item) => item.project_id === selectedProject.id);
    if (!workspace) workspace = await api.createWorkspace({ name: selectedProject.name, project_id: selectedProject.id });
    workspaceId = workspace.id;
    await openDirectory("");
    showEditorMessage("Selecciona un archivo", "Edita el contenido y genera una propuesta para revisar el diff.");
  }

  async function provision() {
    if (!selectedProject) return;
    try {
      await api.provisionProjectWorkspace(selectedProject.id);
      await registerWorkspace();
      toast("Workspace preparado.");
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  async function selectProject(projectId) {
    selectedProject = projects.find((project) => project.id === projectId) || null;
    workspaceId = null;
    currentFile = null;
    pendingPatch = null;
    if (!selectedProject) {
      clear(explorer);
      showEditorMessage("Selecciona un proyecto", "El editor mostrará los archivos de su workspace.");
      return;
    }
    clear(explorer).append(loadingState("Comprobando workspace…"));
    try {
      const status = await api.projectWorkspace(selectedProject.id);
      if (status.status === "absent") {
        clear(explorer).append(
          h("div", { class: "code-provision" },
            h("h3", {}, "Workspace sin crear"),
            h("p", {}, "NEXARO preparará el directorio aislado del proyecto antes de editar archivos."),
            h("button", { class: "button primary", type: "button", onclick: provision }, "Crear workspace"),
          ),
        );
        showEditorMessage("Workspace pendiente", "Crea el workspace para empezar.");
        return;
      }
      await registerWorkspace();
    } catch (error) {
      clear(explorer).append(errorState(error.message, { onRetry: () => selectProject(projectId) }));
      showEditorMessage("No se pudo abrir el workspace", "Comprueba el estado del proyecto y vuelve a intentarlo.");
    }
  }

  async function loadProjects() {
    clear(explorer).append(loadingState("Cargando proyectos…"));
    try {
      const result = await api.projects();
      projects = result.projects || [];
      projectSelect.replaceChildren(
        h("option", { value: "" }, "Selecciona un proyecto"),
        ...projects.map((project) => h("option", { value: project.id }, project.name)),
      );
      if (!projects.length) {
        clear(explorer).append(emptyState({ title: "No hay proyectos", text: "Crea primero un proyecto para usar NEXARO CODE." }));
        showEditorMessage("Sin proyectos", "Ve a Proyectos y crea tu primer espacio de trabajo.");
        return;
      }
      await selectProject(projects[0].id);
      projectSelect.value = projects[0].id;
    } catch (error) {
      clear(explorer).append(errorState(error.message, { onRetry: loadProjects }));
      showEditorMessage("No se pudieron cargar los proyectos");
    }
  }

  projectSelect.addEventListener("change", () => selectProject(projectSelect.value));
  refresh.addEventListener("click", () => selectedProject && (workspaceId ? openDirectory(currentPath) : selectProject(selectedProject.id)));
  await loadProjects();
}
