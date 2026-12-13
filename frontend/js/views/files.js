// Archivos (ADR-0030): el almacenamiento común de NEXARO. La misma lista que ven Data Lab, los
// proyectos y Conocimiento: aquí se suben, se ordenan por proyecto, se descargan y se borran.
import { api } from "../api.js";
import { confirmDialog, promptDialog } from "../components/dialog.js";
import { pageHeader } from "../components/page-header.js";
import { popover } from "../components/popover.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";
import { clear, h, shortDate } from "../dom.js";
import { navigate } from "../router.js";
import { setDatalabFile } from "../state.js";

export const ACCEPT = ".csv,.tsv,.json,.txt,.md,.pdf,text/csv,text/tab-separated-values,application/json,text/plain,text/markdown,application/pdf";
const KIND_LABELS = { data: "Datos", document: "Documento" };
const SOURCE_LABELS = { files: "Archivos", datalab: "Data Lab", writing: "Writing", chat: "Chat", knowledge: "Conocimiento", research: "Research", agents: "Agentes", workspace: "Workspace" };
const WRITABLE = new Set(["owner", "admin", "member"]);

export function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toLocaleString("es-ES", { maximumFractionDigits: 1 })} KB`;
  return `${(bytes / (1024 * 1024)).toLocaleString("es-ES", { maximumFractionDigits: 1 })} MB`;
}

/** Abre un archivo de datos en Data Lab (el procesamiento sigue en el navegador). */
export function openInDatalab(fileId) {
  setDatalabFile(fileId);
  navigate("/datalab");
}

/** Menú «Añadir a Conocimiento»: copia el texto del archivo en una organización donde puedes escribir. */
export function knowledgeMenu(file, cleanups) {
  const menu = popover({
    trigger: { class: "button secondary small", "aria-label": `Añadir a Conocimiento: ${file.name}`, content: ["Conocimiento"] },
    panelClass: "menu knowledge-menu",
    panelLabel: "Añadir a Conocimiento",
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
      panel.replaceChildren(organizations.length
        ? h("p", { class: "picker-group" }, "Se copia el texto; la verán los miembros de la organización.")
        : h("p", { class: "picker-status" }, "No puedes añadir documentos en ninguna organización."),
      ...organizations.map((o) => h("button", { class: "menu-item", type: "button", onclick: async () => {
        menu.close();
        try {
          await api.fileToKnowledge(o.id, file.id);
          toast(`Añadido a los documentos de ${o.name}.`);
        } catch (error) {
          toast(error.message, { error: true });
        }
      } }, o.name)));
    },
  });
  cleanups.push(menu.destroy);
  return menu.element;
}

export async function filesView({ container, shell }) {
  shell.setTitle("Archivos");
  const body = h("div", { class: "page-body stack files-page" });
  container.append(body);
  let rowCleanups = []; // menús de la lista actual: se liberan al volver a pintarla
  let projects = [];
  let filter = { projectId: "", kind: "" };

  const input = h("input", { id: "files-input", type: "file", accept: ACCEPT, multiple: true, class: "visually-hidden", onchange: () => uploadAll([...input.files]) });
  const uploadButton = h("label", { class: "button primary", for: "files-input" }, "Subir archivos");
  const zipInput = h("input", { id: "files-zip-input", type: "file", accept: ".zip,application/zip", class: "visually-hidden", onchange: async () => {
    const file = zipInput.files?.[0];
    if (!file) return;
    if (file.size > 100 * 1024 * 1024) {
      toast("El ZIP supera el límite de 100 MB.", { error: true });
      zipInput.value = "";
      return;
    }
    try {
      const result = await api.importZip(file, { projectId: filter.projectId || null });
      toast(`Importados ${result.imported} archivos; omitidos ${result.skipped}.`);
      await load();
    } catch (error) {
      toast(error.message, { error: true });
    } finally {
      zipInput.value = "";
    }
  } });
  const zipButton = h("label", { class: "button secondary", for: "files-zip-input", title: "ZIP de hasta 100 MB" }, "Importar ZIP");
  const list = h("div", { class: "files-list" });
  const usageLine = h("p", { class: "hint", role: "status" });

  async function uploadAll(chosen) {
    for (const file of chosen) {
      try {
        await api.uploadFile(file, file.name, { projectId: filter.projectId || null });
        toast(`«${file.name}» guardado.`);
      } catch (error) {
        toast(`${file.name}: ${error.message}`, { error: true });
      }
    }
    input.value = "";
    await load();
  }

  const projectFilter = h("select", { id: "files-project", "aria-label": "Proyecto", onchange: (e) => { filter.projectId = e.target.value; load(); } });
  const kindFilter = h("select", { id: "files-kind", "aria-label": "Tipo", onchange: (e) => { filter.kind = e.target.value; load(); } },
    h("option", { value: "" }, "Todos los tipos"), h("option", { value: "data" }, "Datos"), h("option", { value: "document" }, "Documentos"));

  function row(file) {
    const project = h("select", { "aria-label": `Proyecto de ${file.name}`, onchange: async (e) => {
      try {
        await api.updateFile(file.id, { project_id: e.target.value || null });
        toast("Archivo movido.");
        await load();
      } catch (error) {
        toast(error.message, { error: true });
      }
    } }, h("option", { value: "" }, "Sin proyecto"), projects.map((p) => h("option", { value: p.id, selected: p.id === file.project_id }, p.name)));
    const rename = async () => {
      const name = await promptDialog({ title: "Renombrar archivo", label: "Nombre", value: file.name, maxLength: 200 });
      if (!name || name === file.name) return;
      try {
        await api.updateFile(file.id, { name });
        await load();
      } catch (error) {
        toast(error.message, { error: true });
      }
    };
    const remove = async () => {
      if (!(await confirmDialog({ title: "Eliminar archivo", message: `Se eliminará «${file.name}». Lo copiado a Conocimiento se conserva.`, confirmLabel: "Eliminar", danger: true }))) return;
      try {
        await api.deleteFile(file.id);
        toast("Archivo eliminado.");
        await load();
      } catch (error) {
        toast(error.message, { error: true });
      }
    };
    return h("tr", {},
      h("th", { scope: "row" }, h("span", { class: "file-name" }, file.name), h("small", { class: "file-meta" }, `${KIND_LABELS[file.kind]}, desde ${SOURCE_LABELS[file.source] ?? file.source}`)),
      h("td", {}, project),
      h("td", { class: "num" }, formatBytes(file.size_bytes)),
      h("td", {}, h("time", { datetime: file.updated_at }, shortDate(file.updated_at))),
      h("td", {}, h("div", { class: "file-actions" },
        file.kind === "data" ? h("button", { class: "button secondary small", type: "button", "aria-label": `Abrir en Data Lab: ${file.name}`, onclick: () => openInDatalab(file.id) }, "Abrir en Data Lab") : null,
        h("a", { class: "button secondary small", href: api.fileUrl(file.id), download: file.name, "aria-label": `Descargar ${file.name}` }, "Descargar"),
        knowledgeMenu(file, rowCleanups),
        h("button", { class: "button secondary small", type: "button", "aria-label": `Renombrar ${file.name}`, onclick: rename }, "Renombrar"),
        h("button", { class: "button danger small", type: "button", "aria-label": `Eliminar ${file.name}`, onclick: remove }, "Eliminar"))));
  }

  async function load() {
    for (const cleanup of rowCleanups) cleanup();
    rowCleanups = [];
    clear(list).append(loadingState("Cargando archivos..."));
    try {
      const data = await api.files({ projectId: filter.projectId || null, kind: filter.kind || null });
      const { usage } = data;
      usageLine.textContent = `${formatBytes(usage.used_bytes)} de ${formatBytes(usage.quota_bytes)} usados, ${usage.files} ${usage.files === 1 ? "archivo" : "archivos"}. Máximo ${formatBytes(usage.max_file_bytes)} por archivo.`;
      clear(list).append(data.files.length
        ? h("div", { class: "table-scroll" }, h("table", { class: "table files-table" },
          h("thead", {}, h("tr", {}, ["Archivo", "Proyecto", "Tamaño", "Modificado", ""].map((t) => h("th", { scope: "col" }, t)))),
          h("tbody", {}, data.files.map(row))))
        : emptyState({ title: filter.projectId || filter.kind ? "Ningún archivo con este filtro" : "Aún no hay archivos", text: "CSV, TSV, JSON, TXT, Markdown o PDF. Data Lab, los proyectos y Conocimiento los comparten." }));
    } catch (error) {
      clear(list).append(errorState(error.message, { onRetry: load }));
    }
  }

  try {
    ({ projects } = await api.projects());
  } catch {
    projects = [];
  }
  projectFilter.append(h("option", { value: "" }, "Todos los proyectos"), ...projects.map((p) => h("option", { value: p.id }, p.name)));
  body.append(
    pageHeader({ description: "Archivos de todo NEXARO: los usan Data Lab, los proyectos y Conocimiento.", actions: [input, uploadButton, zipInput, zipButton] }),
    h("div", { class: "datalab-filter" }, projectFilter, kindFilter, usageLine),
    list,
  );
  await load();
  return () => {
    for (const cleanup of rowCleanups) cleanup();
  };
}
