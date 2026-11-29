// Writing (ADR-0028): documentos propios con versiones y asistencia. El asistente PROPONE; el
// texto solo cambia cuando el usuario aplica la propuesta, y se guarda cuando el usuario guarda
// (o al salir de la vista con cambios pendientes).
import { api } from "../api.js";
import { confirmDialog } from "../components/dialog.js";
import { icon } from "../components/icons.js";
import { popover } from "../components/popover.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";
import { clear, h, shortDate } from "../dom.js";
import { renderMarkdown } from "../markdown.js";
import { navigate } from "../router.js";

export const KINDS = [
  ["document", "Documento"],
  ["email", "Correo"],
  ["report", "Informe"],
  ["article", "Artículo"],
  ["cv", "Currículum"],
  ["cover_letter", "Carta de presentación"],
  ["proposal", "Propuesta"],
];
const ACTIONS = [
  ["improve", "Mejorar redacción"],
  ["grammar", "Corregir gramática"],
  ["summarize", "Resumir"],
  ["shorten", "Acortar"],
  ["expand", "Ampliar"],
  ["continue", "Continuar"],
];
const TONES = [["formal", "Formal"], ["friendly", "Cercano"], ["neutral", "Neutro"], ["persuasive", "Persuasivo"], ["concise", "Conciso"]];
const MAX_ASSIST = 24_000;

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = h("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const fileName = (title, extension) => `${title.replace(/[\\/:*?"<>|]+/g, "").trim() || "documento"}.${extension}`;

export async function writingView({ container, params, shell }) {
  shell.setTitle("Writing");
  const documentId = params[0] ?? null;
  const layout = h("div", { class: "writing" });
  const list = h("nav", { class: "writing-list", "aria-label": "Documentos" });
  const pane = h("div", { class: "writing-pane" });
  layout.append(list, pane);
  container.append(layout);
  const cleanups = [];

  async function createDocument() {
    try {
      const created = await api.createWriting({ title: "Documento sin título", kind: "document" });
      navigate(`/writing/${encodeURIComponent(created.id)}`);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  async function loadList() {
    clear(list).append(h("button", { class: "button primary writing-new", type: "button", onclick: createDocument }, icon("plus", { size: 16 }), "Nuevo documento"));
    try {
      const { documents } = await api.writings();
      if (!documents.length) return list.append(h("p", { class: "hint" }, "Aún no hay documentos."));
      list.append(h("ul", {}, documents.map((d) => h("li", {}, h("a", {
        href: `#/writing/${encodeURIComponent(d.id)}`,
        class: `writing-link${d.id === documentId ? " active" : ""}`,
        "aria-current": d.id === documentId ? "page" : null,
      }, h("strong", {}, d.title), h("small", {}, `${KINDS.find(([k]) => k === d.kind)?.[1] ?? d.kind}, ${shortDate(d.updated_at)}`))))));
    } catch (error) {
      list.append(h("p", { class: "hint" }, error.message));
    }
  }

  async function openEditor() {
    if (!documentId) {
      clear(pane).append(emptyState({ title: "Escribe con ayuda", text: "Correos, informes, artículos, currículums o propuestas. El asistente propone cambios y tú decides si aplicarlos.", action: h("button", { class: "button primary", type: "button", onclick: createDocument }, "Nuevo documento") }));
      return;
    }
    clear(pane).append(loadingState("Abriendo documento..."));
    let doc;
    let projects = [];
    let agents = [];
    try {
      [doc, { projects }, { agents }] = await Promise.all([
        api.writing(documentId),
        api.projects().catch(() => ({ projects: [] })),
        api.agents().catch(() => ({ agents: [] })),
      ]);
    } catch (error) {
      if (error.status === 404) {
        clear(pane).append(emptyState({ title: "Documento no encontrado", text: "No existe o no es tuyo." }));
        return;
      }
      clear(pane).append(errorState("No se pudo abrir el documento.", { onRetry: openEditor }));
      return;
    }
    shell.setTitle(doc.title);
    pane.replaceChildren(editor(doc, projects, agents));
  }

  function editor(doc, projects, agents) {
    let saved = { title: doc.title, kind: doc.kind, content: doc.content, project_id: doc.project_id };
    const title = h("input", { id: "writing-title", class: "writing-title", value: doc.title, maxlength: "200", "aria-label": "Título" });
    const kind = h("select", { id: "writing-kind", "aria-label": "Tipo" }, KINDS.map(([value, label]) => h("option", { value, selected: value === doc.kind }, label)));
    const project = h("select", { id: "writing-project", "aria-label": "Proyecto" },
      h("option", { value: "" }, "Sin proyecto"),
      projects.map((p) => h("option", { value: p.id, selected: p.id === doc.project_id }, p.name)));
    const text = h("textarea", { id: "writing-text", class: "writing-text", spellcheck: "true", "aria-label": "Texto", placeholder: "Empieza a escribir. Admite Markdown." });
    text.value = doc.content;
    const preview = h("div", { class: "writing-preview md", hidden: true });
    const status = h("span", { class: "writing-status", role: "status" }, "Guardado");
    const counter = h("span", { class: "writing-counter" });

    const current = () => ({ title: title.value.trim() || "Documento sin título", kind: kind.value, content: text.value, project_id: project.value || null });
    const dirty = () => JSON.stringify(current()) !== JSON.stringify(saved);
    function refresh() {
      status.textContent = dirty() ? "Cambios sin guardar" : "Guardado";
      status.classList.toggle("is-dirty", dirty());
      const words = text.value.trim() ? text.value.trim().split(/\s+/).length : 0;
      counter.textContent = `${words} ${words === 1 ? "palabra" : "palabras"}`;
    }
    for (const control of [title, kind, project, text]) control.addEventListener("input", refresh);

    async function save() {
      if (!dirty()) return true;
      status.textContent = "Guardando...";
      try {
        const result = await api.updateWriting(doc.id, current());
        saved = { title: result.title, kind: result.kind, content: result.content, project_id: result.project_id };
        shell.setTitle(result.title);
        refresh();
        await loadList();
        return true;
      } catch (error) {
        toast(error.message, { error: true });
        refresh();
        return false;
      }
    }
    const onKey = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        save();
      }
    };
    document.addEventListener("keydown", onKey);
    // Al salir de la vista con cambios, se guardan (sin preguntar: no se pierde trabajo).
    cleanups.push(() => {
      document.removeEventListener("keydown", onKey);
      if (dirty()) {
        const pending = current();
        api.updateWriting(doc.id, pending).catch((error) => toast(`No se guardaron los últimos cambios de «${pending.title}»: ${error.message}`, { error: true }));
      }
    });

    // ----- Versiones -----
    const versions = popover({
      trigger: { class: "button secondary small", "aria-label": "Versiones", content: ["Versiones"] },
      panelClass: "menu versions-menu",
      panelLabel: "Versiones",
      placement: "down-end",
      onOpen: async (panel) => {
        panel.replaceChildren(h("p", { class: "picker-group" }, "Cargando..."));
        try {
          const { versions: items } = await api.writingVersions(doc.id);
          panel.replaceChildren(h("p", { class: "picker-group" }, "Restaurar crea una versión nueva"),
            ...items.map((v, index) => h("button", { class: "menu-item", type: "button", disabled: index === 0, onclick: () => restore(v.version) },
              h("span", {}, `v${v.version}${index === 0 ? " (actual)" : ""}`), h("span", { class: "picker-desc" }, `${shortDate(v.created_at)}, ${v.characters} caracteres`))));
        } catch (error) {
          panel.replaceChildren(h("p", { class: "picker-status" }, error.message));
        }
      },
    });
    cleanups.push(versions.destroy);
    async function restore(version) {
      versions.close();
      if (dirty() && !(await confirmDialog({ title: "Restaurar versión", message: "Tienes cambios sin guardar que se perderán.", confirmLabel: "Restaurar" }))) return;
      try {
        const result = await api.restoreWriting(doc.id, version);
        saved = { title: result.title, kind: result.kind, content: result.content, project_id: result.project_id };
        title.value = result.title;
        text.value = result.content;
        refresh();
        toast(`Versión ${version} restaurada.`);
        await loadList();
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    // ----- Guardar en Conocimiento (ADR-0029): el servicio de documentos existente -----
    // Solo organizaciones donde el rol permite escribir; el servidor vuelve a comprobarlo.
    const WRITABLE = new Set(["owner", "admin", "member"]);
    const knowledge = popover({
      trigger: { class: "button secondary small", "aria-label": "Guardar en Conocimiento", content: ["Guardar en Conocimiento"] },
      panelClass: "menu knowledge-menu",
      panelLabel: "Guardar en Conocimiento",
      placement: "down-end",
      onOpen: async (panel) => {
        panel.replaceChildren(h("p", { class: "picker-group" }, "Cargando..."));
        let organizations = [];
        try {
          organizations = (await api.organizations()).organizations.filter((o) => WRITABLE.has(o.role));
        } catch (error) {
          panel.replaceChildren(h("p", { class: "picker-status" }, error.message));
          return;
        }
        if (!organizations.length) {
          panel.replaceChildren(h("p", { class: "picker-status" }, "No puedes añadir documentos en ninguna organización."));
          return;
        }
        const preferred = projects.find((p) => p.id === project.value)?.document_organization_id;
        organizations.sort((a, b) => (b.id === preferred) - (a.id === preferred));
        panel.replaceChildren(h("p", { class: "picker-group" }, "Se guarda una copia del texto actual; la verán los miembros de la organización."),
          ...organizations.map((o) => h("button", { class: "menu-item", type: "button", onclick: () => toKnowledge(o) },
            h("span", {}, o.name), o.id === preferred ? h("span", { class: "picker-desc" }, "Documentos del proyecto") : null)));
      },
    });
    cleanups.push(knowledge.destroy);
    async function toKnowledge(organization) {
      knowledge.close();
      if (!text.value.trim()) return toast("El documento está vacío.", { error: true });
      try {
        await api.createDocument(organization.id, { title: current().title, content: text.value, source: "Writing", mime_type: "text/markdown" });
        toast(`Guardado en los documentos de ${organization.name}.`);
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    // ----- Exportar, vista previa y eliminar -----
    const exporter = popover({
      trigger: { class: "button secondary small", "aria-label": "Exportar", content: ["Exportar"] },
      panelClass: "menu",
      panelLabel: "Exportar",
      placement: "down-end",
    });
    cleanups.push(exporter.destroy);
    exporter.panel.append(
      h("button", { class: "menu-item", type: "button", onclick: () => { exporter.close(); download(fileName(current().title, "md"), text.value, "text/markdown;charset=utf-8"); } }, "Markdown (.md)"),
      h("button", { class: "menu-item", type: "button", onclick: () => { exporter.close(); download(fileName(current().title, "txt"), text.value, "text/plain;charset=utf-8"); } }, "Texto (.txt)"),
      h("button", { class: "menu-item", type: "button", onclick: saveToFiles }, "A Archivos (.md)"),
    );
    // Copia en el almacenamiento común (ADR-0030), en el proyecto del documento.
    async function saveToFiles() {
      exporter.close();
      if (!text.value.trim()) return toast("El documento está vacío.", { error: true });
      const name = fileName(current().title, "md");
      try {
        await api.uploadFile(new Blob([text.value], { type: "text/markdown" }), name, { projectId: project.value || null, source: "writing" });
        toast(`«${name}» guardado en Archivos.`);
      } catch (error) {
        toast(error.message, { error: true });
      }
    }
    const previewButton = h("button", { class: "button secondary small", type: "button", "aria-pressed": "false", onclick: () => {
      const on = preview.hidden;
      preview.hidden = !on;
      text.hidden = on;
      previewButton.setAttribute("aria-pressed", String(on));
      previewButton.textContent = on ? "Editar" : "Vista previa";
      if (on) preview.replaceChildren(...renderMarkdown(text.value));
    } }, "Vista previa");
    async function remove() {
      if (!(await confirmDialog({ title: "Eliminar documento", message: `Se eliminará «${doc.title}» con todas sus versiones. No se puede deshacer.`, confirmLabel: "Eliminar", danger: true }))) return;
      try {
        await api.deleteWriting(doc.id);
      } catch (error) {
        toast(error.message, { error: true });
        return;
      }
      saved = current(); // nada que guardar al salir
      toast("Documento eliminado.");
      navigate("/writing");
    }

    // ----- Asistente: propone sobre la selección o el documento -----
    const scope = h("p", { class: "hint assist-scope" });
    // Qué agente propone (ADR-0031): el del proyecto si se puede usar; si no, el de Writing.
    const agentLine = h("p", { class: "hint assist-agent" });
    const updateAgent = () => {
      const preferred = projects.find((p) => p.id === project.value)?.agent;
      const found = preferred && agents.find((a) => a.id === preferred);
      const fallback = agents.find((a) => a.id === "productivity")?.name ?? "productividad";
      agentLine.textContent = found ? `Agente del proyecto: ${found.name}` : `Agente: ${fallback}`;
    };
    project.addEventListener("change", updateAgent);
    updateAgent();
    const updateScope = () => {
      const length = text.selectionEnd - text.selectionStart;
      scope.textContent = length > 0 ? `Sobre la selección (${length} caracteres)` : "Sobre todo el documento";
    };
    for (const type of ["select", "keyup", "mouseup", "focus"]) text.addEventListener(type, updateScope);
    const toneSelect = h("select", { id: "assist-tone", "aria-label": "Tono" }, TONES.map(([value, label]) => h("option", { value }, label)));
    const instruction = h("input", { id: "assist-instruction", type: "text", maxlength: "500", placeholder: "Ej.: conviértelo en una lista de puntos", "aria-label": "Instrucción" });
    const proposalBox = h("div", { class: "proposal", hidden: true, "aria-live": "polite" });
    let busy = false;

    async function run(action, extra = {}) {
      if (busy) return;
      const start = text.selectionStart;
      const end = text.selectionEnd;
      const selection = end > start ? text.value.slice(start, end) : "";
      const source = action === "continue" ? text.value.slice(Math.max(0, (selection ? end : text.value.length) - MAX_ASSIST), selection ? end : text.value.length) : selection || text.value;
      if (!source.trim()) return toast("Escribe algo antes de pedir ayuda.", { error: true });
      if (source.length > MAX_ASSIST) return toast(`El texto supera ${MAX_ASSIST} caracteres: selecciona una parte.`, { error: true });
      busy = true;
      proposalBox.hidden = false;
      proposalBox.replaceChildren(loadingState("Preparando propuesta..."));
      try {
        const result = await api.assistWriting(doc.id, { action, text: source, ...extra });
        showProposal(result, { action, start, end, selection, source });
      } catch (error) {
        proposalBox.replaceChildren(errorState(error.message));
      } finally {
        busy = false;
      }
    }

    function showProposal(result, { action, start, end, selection, source }) {
      if (result.refused) {
        proposalBox.replaceChildren(h("p", { class: "message-note" }, result.proposal));
        return;
      }
      const appendMode = action === "continue";
      const proposal = result.proposal;
      const compare = h("div", { class: "proposal-compare", hidden: true },
        h("div", {}, h("p", { class: "picker-group" }, "Original"), h("p", { class: "proposal-text" }, source)),
        h("div", {}, h("p", { class: "picker-group" }, "Propuesta"), h("p", { class: "proposal-text" }, proposal)));
      const apply = () => {
        if (appendMode) {
          const at = selection ? end : text.value.length;
          const glue = text.value.slice(0, at).endsWith("\n") || !text.value ? "" : "\n\n";
          text.value = `${text.value.slice(0, at)}${glue}${proposal}${text.value.slice(at)}`;
        } else if (selection) {
          text.value = `${text.value.slice(0, start)}${proposal}${text.value.slice(end)}`;
        } else text.value = proposal;
        proposalBox.hidden = true;
        refresh();
        text.focus();
        toast("Propuesta aplicada. Guarda para conservarla.");
      };
      const single = h("p", { class: "proposal-text" }, proposal);
      proposalBox.replaceChildren(
        h("p", { class: "picker-group" }, appendMode ? "Continuación propuesta" : selection ? "Propuesta para la selección" : "Propuesta para el documento"),
        single,
        appendMode ? null : compare,
        h("div", { class: "proposal-actions" },
          h("button", { class: "button primary small", type: "button", onclick: apply }, appendMode ? "Insertar" : "Aplicar"),
          appendMode ? null : h("button", { class: "button secondary small", type: "button", "aria-expanded": "false", onclick: (event) => { compare.hidden = !compare.hidden; single.hidden = !compare.hidden; event.target.setAttribute("aria-expanded", String(!compare.hidden)); } }, "Comparar"),
          h("button", { class: "button secondary small", type: "button", onclick: () => { proposalBox.hidden = true; } }, "Descartar"),
        ),
      );
    }

    const assistPanel = h("aside", { class: "assist", "aria-label": "Asistente" },
      h("h2", {}, "Asistente"),
      scope,
      agentLine,
      h("div", { class: "assist-actions" }, ACTIONS.map(([action, label]) => h("button", { class: "chip assist-action", type: "button", onclick: () => run(action) }, label))),
      h("div", { class: "assist-row" }, toneSelect, h("button", { class: "button secondary small", type: "button", onclick: () => run("tone", { tone: toneSelect.value }) }, "Cambiar tono")),
      h("form", { class: "assist-row", onsubmit: (event) => { event.preventDefault(); run("custom", { instruction: instruction.value }); } }, instruction, h("button", { class: "button secondary small", type: "submit" }, "Pedir")),
      proposalBox,
    );
    updateScope();
    refresh();

    return h("div", { class: "writing-editor" },
      h("div", { class: "writing-toolbar" },
        h("div", { class: "writing-meta" }, kind, project, status, counter),
        h("div", { class: "writing-tools" },
          h("button", { class: "button primary small", type: "button", onclick: save, title: "Guardar (Ctrl+S)" }, "Guardar"),
          versions.element, exporter.element, knowledge.element, previewButton,
          h("button", { class: "button danger small", type: "button", onclick: remove }, "Eliminar")),
      ),
      h("div", { class: "writing-body" }, h("div", { class: "writing-sheet" }, title, text, preview), assistPanel),
    );
  }

  await Promise.all([loadList(), openEditor()]);
  return () => {
    for (const cleanup of cleanups) cleanup();
  };
}
