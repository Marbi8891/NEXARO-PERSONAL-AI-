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
import { rememberedTemperature } from "../state.js";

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

// NEXARO Natural Writing Engine (ADR-0034).
const NW_MODES = [
  ["natural_rewrite", "Natural"],
  ["editorial", "Edición a fondo"],
  ["professional", "Profesional"],
  ["academic", "Académico"],
  ["technical", "Técnico"],
  ["personal_voice", "Mi voz"],
  ["minimal", "Cambios mínimos"],
];
const NW_LEVELS = [["light", "Ligero"], ["balanced", "Equilibrado"], ["deep", "Profundo"]];
const NW_TONES = [["auto", "Tono original"], ...TONES];
const NW_LANGUAGES = [["auto", "Idioma del texto"], ["es", "Español"], ["en", "Inglés"]];
const NW_MAX = 6_000;
const FIDELITY_TYPES = { cifra: "cifra", fecha: "fecha", url: "enlace", email: "correo", cita: "cita", nombre: "nombre" };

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
      // Con la vista previa abierta, aplicar o deshacer una propuesta también debe verse ahí.
      if (!preview.hidden) preview.replaceChildren(...renderMarkdown(text.value));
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
        const snapshot = text.value; // el texto al pedir: si cambia, la propuesta ya no encaja
        const result = await api.assistWriting(doc.id, { action, text: source, ...extra });
        showProposal(result, { action, start, end, selection, source, snapshot });
      } catch (error) {
        proposalBox.replaceChildren(errorState(error.message));
      } finally {
        busy = false;
      }
    }

    // Una propuesta se calcula sobre el texto de ese momento: si el usuario lo ha editado después,
    // aplicarla pisaría sus cambios (o el rango ya no apunta a lo mismo). Se rechaza y se avisa.
    function stale(snapshot) {
      if (text.value === snapshot) return false;
      toast("El texto ha cambiado desde que pediste la propuesta: pídela de nuevo o copia lo que te sirva.", { error: true });
      return true;
    }

    function showProposal(result, { action, start, end, selection, source, snapshot }) {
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
        if (stale(snapshot)) return;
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

    // ----- Redacción natural: análisis + reescritura + comprobación de datos (ADR-0034) -----
    const select = (id, label, options, value) => h("select", { id, "aria-label": label }, options.map(([v, text]) => h("option", { value: v, selected: v === value }, text)));
    const nwMode = select("nw-mode", "Modo", NW_MODES, "natural_rewrite");
    const nwLevel = select("nw-level", "Nivel de edición", NW_LEVELS, "balanced");
    const nwTone = select("nw-tone", "Tono", NW_TONES, "auto");
    const nwLanguage = select("nw-language", "Idioma", NW_LANGUAGES, "auto");
    const nwProfile = select("nw-style-profile", "Perfil de estilo", [["", "Sin perfil"]], "");
    const nwProfileName = h("input", { type: "text", maxlength: "80", placeholder: "Nombre del perfil", "aria-label": "Nombre del perfil" });
    const nwProfileDescription = h("input", { type: "text", maxlength: "300", placeholder: "Descripción (opcional)", "aria-label": "Descripción del perfil" });
    const nwProfileInstructions = h("textarea", { maxlength: "2000", rows: "3", placeholder: "Describe tus preferencias: tono, longitud de frases, vocabulario, estructura...", "aria-label": "Preferencias de estilo" });
    let styleProfiles = [];
    async function loadStyleProfiles(selectedId = "") {
      try {
        const result = await api.writingStyleProfiles();
        styleProfiles = result.profiles ?? [];
        nwProfile.replaceChildren(
          h("option", { value: "" }, "Sin perfil"),
          ...styleProfiles.map((profile) => h("option", { value: profile.id, selected: profile.id === selectedId }, profile.name)),
        );
        fillStyleProfile(nwProfile.value);
      } catch (error) {
        toast(error.message, { error: true });
      }
    }
    function fillStyleProfile(profileId) {
      const profile = styleProfiles.find((item) => item.id === profileId);
      nwProfileName.value = profile?.name ?? "";
      nwProfileDescription.value = profile?.description ?? "";
      nwProfileInstructions.value = profile?.instructions ?? "";
    }
    nwProfile.addEventListener("change", () => fillStyleProfile(nwProfile.value));
    const nwProfileCreate = h("button", { class: "button secondary small", type: "button", onclick: async () => {
      try {
        const created = await api.createWritingStyleProfile({
          name: nwProfileName.value,
          description: nwProfileDescription.value,
          instructions: nwProfileInstructions.value,
        });
        await loadStyleProfiles(created.id);
        toast("Perfil de estilo creado.");
      } catch (error) { toast(error.message, { error: true }); }
    } }, "Crear perfil");
    const nwProfileSave = h("button", { class: "button secondary small", type: "button", onclick: async () => {
      if (!nwProfile.value) return toast("Selecciona un perfil para guardar los cambios.", { error: true });
      try {
        const updated = await api.updateWritingStyleProfile(nwProfile.value, {
          name: nwProfileName.value,
          description: nwProfileDescription.value,
          instructions: nwProfileInstructions.value,
        });
        await loadStyleProfiles(updated.id);
        toast("Perfil de estilo actualizado.");
      } catch (error) { toast(error.message, { error: true }); }
    } }, "Guardar cambios");
    const nwProfileDelete = h("button", { class: "button danger small", type: "button", onclick: async () => {
      if (!nwProfile.value) return toast("Selecciona un perfil para eliminar.", { error: true });
      if (!await confirmDialog({ title: "Eliminar perfil", message: "Se eliminarán sus preferencias de estilo. Los documentos no cambiarán.", confirmLabel: "Eliminar" })) return;
      try {
        await api.deleteWritingStyleProfile(nwProfile.value);
        await loadStyleProfiles();
        toast("Perfil eliminado.");
      } catch (error) { toast(error.message, { error: true }); }
    } }, "Eliminar");
    const nwProfileManager = h("details", { class: "nw-profile-manager" },
      h("summary", {}, "Gestionar perfiles de estilo"),
      h("label", {}, "Nombre", nwProfileName),
      h("label", {}, "Descripción", nwProfileDescription),
      h("label", {}, "Preferencias", nwProfileInstructions),
      h("div", { class: "proposal-actions" }, nwProfileCreate, nwProfileSave, nwProfileDelete),
      h("p", { class: "hint" }, "Guarda instrucciones de estilo escritas por ti. NEXARO no almacena textos de muestra en estos perfiles."),
    );
    loadStyleProfiles();
    const nwModel = h("select", { id: "nw-model", "aria-label": "Modelo" }, h("option", { value: "" }, "Modelo del proyecto o automático"), h("option", { value: "router" }, "Según la tarea"));
    const nwSamples = h("select", { id: "nw-samples", multiple: true, size: "3", "aria-label": "Muestras de tu estilo (hasta 3 archivos)" });
    const nwSamplesField = h("label", { class: "nw-field", hidden: true }, h("span", {}, "Muestras de tu estilo, de Archivos (hasta 3)"), nwSamples);
    const nwAnalysis = h("input", { id: "nw-analysis", type: "checkbox", checked: true });
    let samplesLoaded = false;
    nwMode.addEventListener("change", async () => {
      nwSamplesField.hidden = nwMode.value !== "personal_voice";
      if (nwSamplesField.hidden || samplesLoaded) return;
      samplesLoaded = true;
      try {
        const { files } = await api.files({ kind: "document" });
        nwSamples.replaceChildren(...files.map((f) => h("option", { value: f.id }, f.name)));
        if (!files.length) nwSamplesField.append(h("span", { class: "hint" }, "Sube a Archivos textos tuyos (.txt, .md o .pdf) para usarlos como muestra."));
      } catch (error) {
        samplesLoaded = false; // se reintenta al volver a elegir «Mi voz»
        toast(error.message, { error: true });
      }
    });
    api.models().then((info) => {
      for (const m of info.models ?? []) nwModel.append(h("option", { value: m.name }, m.name));
    }, () => {});
    let undo = null; // texto anterior a aplicar una propuesta de redacción natural

    async function naturalize() {
      if (busy) return;
      const start = text.selectionStart;
      const end = text.selectionEnd;
      const selection = end > start ? text.value.slice(start, end) : "";
      const source = selection || text.value;
      if (!source.trim()) return toast("Escribe algo antes de mejorarlo.", { error: true });
      if (source.length > NW_MAX) return toast(`La redacción natural trabaja con ${NW_MAX} caracteres como máximo: selecciona una parte.`, { error: true });
      const samples = [...nwSamples.selectedOptions].map((o) => o.value);
      if (nwMode.value === "personal_voice" && samples.length > 3) return toast("Elige como máximo 3 muestras.", { error: true });
      busy = true;
      proposalBox.hidden = false;
      proposalBox.replaceChildren(loadingState("Analizando y mejorando la redacción..."));
      try {
        const snapshot = text.value;
        const result = await api.naturalizeWriting({
          text: source,
          kind: kind.value,
          mode: nwMode.value,
          tone: nwTone.value,
          edit_level: nwLevel.value,
          language: nwLanguage.value,
          analysis: nwAnalysis.checked,
          sample_file_ids: nwMode.value === "personal_voice" ? samples : [],
          project_id: project.value || null,
          style_profile_id: nwProfile.value || null,
          model: nwModel.value || null,
          temperature: rememberedTemperature(),
        });
        showNatural(result, { start, end, selection, source, snapshot });
      } catch (error) {
        proposalBox.replaceChildren(errorState(error.message));
      } finally {
        busy = false;
      }
    }

    function diffView(segments) {
      return h("p", { class: "proposal-text nw-diff" }, segments.map((s) => (s.op === "equal" ? s.text : h(s.op === "insert" ? "ins" : "del", {}, s.text))));
    }

    function analysisView(analysis) {
      const original = analysis.original.detected_patterns;
      const remaining = analysis.rewritten.detected_patterns;
      const list = (items) => h("ul", { class: "nw-patterns" }, items.map((p) => h("li", {}, h("strong", {}, p.label), ` «${p.excerpt}»`)));
      return h("div", { class: "nw-analysis" },
        h("p", { class: "hint" }, original.length ? `${original.length} patrones en el original, ${analysis.resolved.length} resueltos, ${remaining.length} siguen.` : "El análisis no encontró patrones de redacción artificial."),
        original.length ? list(original) : null,
        remaining.length ? h("p", { class: "picker-group" }, "Siguen en la propuesta") : null,
        remaining.length ? list(remaining) : null,
        h("p", { class: "hint" }, analysis.original.note));
    }

    function showNatural(result, { start, end, selection, source, snapshot }) {
      if (result.refused) return proposalBox.replaceChildren(h("p", { class: "message-note" }, result.message));
      const proposal = result.rewritten_text;
      const warnings = [];
      const describe = (items) => items.map((i) => `${FIDELITY_TYPES[i.type] ?? i.type} «${i.value}»`).join(", ");
      if (result.fidelity.missing.length) warnings.push(`Revisa: en la propuesta falta ${describe(result.fidelity.missing)}.`);
      if (result.fidelity.added.length) warnings.push(`Revisa: la propuesta añade ${describe(result.fidelity.added)}, que no está en el original.`);
      if (result.truncated) warnings.push("La respuesta se cortó por longitud: mejora el texto por partes.");
      const views = {
        result: h("p", { class: "proposal-text" }, proposal),
        changes: diffView(result.changes.segments),
        analysis: result.analysis ? analysisView(result.analysis) : null,
      };
      const body = h("div", { class: "nw-view" }, views.result);
      const tabs = [["result", "Resultado"], ["changes", "Cambios"], ...(views.analysis ? [["analysis", "Análisis"]] : [])];
      const tabButtons = tabs.map(([key, label]) => h("button", { class: "chip", type: "button", "aria-pressed": String(key === "result"), onclick: (event) => {
        body.replaceChildren(views[key]);
        for (const b of event.target.parentElement.children) b.setAttribute("aria-pressed", String(b === event.target));
      } }, label));
      const apply = () => {
        if (stale(snapshot)) return;
        undo = text.value;
        text.value = selection ? `${text.value.slice(0, start)}${proposal}${text.value.slice(end)}` : proposal;
        const applied = text.value; // deshacer solo si no se ha seguido editando
        refresh();
        text.focus();
        proposalBox.replaceChildren(
          h("p", { class: "hint" }, "Propuesta aplicada. Guarda para conservarla."),
          h("div", { class: "proposal-actions" }, h("button", { class: "button secondary small", type: "button", onclick: () => {
            if (undo === null) return;
            if (text.value !== applied) return toast("Has seguido editando: deshacer borraría esos cambios. Usa Versiones si necesitas el texto anterior.", { error: true });
            text.value = undo;
            undo = null;
            refresh();
            proposalBox.hidden = true;
            toast("Cambio deshecho.");
          } }, "Deshacer")),
        );
      };
      const copy = async () => {
        try {
          await navigator.clipboard.writeText(proposal);
          toast("Copiado.");
        } catch {
          toast("No se ha podido copiar: selecciona el texto y cópialo a mano.", { error: true });
        }
      };
      const model = result.routing ? `Según la tarea: ${result.model_used}` : result.model_used;
      // replaceChildren escribiría «null» como texto: solo nodos reales.
      proposalBox.replaceChildren(...[
        h("p", { class: "picker-group" }, selection ? "Redacción natural de la selección" : "Redacción natural del documento"),
        ...warnings.map((w) => h("p", { class: "nw-warning", role: "alert" }, w)),
        result.changes.unchanged ? h("p", { class: "hint" }, "El texto ya estaba bien: no hay cambios que proponer.") : null,
        h("div", { class: "nw-tabs", role: "group", "aria-label": "Vista" }, tabButtons),
        body,
        h("p", { class: "hint" }, `${result.changes.changes} cambios. Modelo: ${model}.`),
        h("div", { class: "proposal-actions" },
          h("button", { class: "button primary small", type: "button", onclick: apply, disabled: result.changes.unchanged }, "Aplicar"),
          h("button", { class: "button secondary small", type: "button", onclick: copy }, "Copiar"),
          h("button", { class: "button secondary small", type: "button", onclick: naturalize }, "Regenerar"),
          h("button", { class: "button secondary small", type: "button", onclick: () => { proposalBox.hidden = true; } }, "Descartar"),
        ),
      ].filter(Boolean));
    }

    const naturalSection = h("details", { class: "nw" },
      h("summary", {}, "Redacción natural"),
      h("p", { class: "hint" }, "Quita relleno, exageraciones y frases de plantilla sin tocar tus datos. Comprueba cifras, fechas, enlaces, citas y nombres."),
      h("div", { class: "nw-grid" }, nwMode, nwLevel, nwTone, nwLanguage),
      nwProfile,
      nwProfileManager,
      nwModel,
      nwSamplesField,
      h("label", { class: "nw-check" }, nwAnalysis, h("span", {}, "Incluir análisis")),
      h("button", { class: "button secondary small", type: "button", onclick: naturalize }, "Mejorar redacción natural"),
    );

    const assistPanel = h("aside", { class: "assist", "aria-label": "Asistente" },
      h("h2", {}, "Asistente"),
      scope,
      agentLine,
      h("div", { class: "assist-actions" }, ACTIONS.map(([action, label]) => h("button", { class: "chip assist-action", type: "button", onclick: () => run(action) }, label))),
      h("div", { class: "assist-row" }, toneSelect, h("button", { class: "button secondary small", type: "button", onclick: () => run("tone", { tone: toneSelect.value }) }, "Cambiar tono")),
      h("form", { class: "assist-row", onsubmit: (event) => { event.preventDefault(); run("custom", { instruction: instruction.value }); } }, instruction, h("button", { class: "button secondary small", type: "submit" }, "Pedir")),
      naturalSection,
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
