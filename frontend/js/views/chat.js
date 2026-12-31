// Chat: la pantalla principal. Cabecera con el título y el selector de modelo; conversación con
// ancho de lectura; composer con herramientas (adjuntar, documentos), agente y enviar/detener.
// Sin conversación activa, saludo y composer centrados con sugerencias que usan agentes reales.
import { api, uploadWithProgress } from "../api.js";
import { aiErrorText } from "../components/ai-status.js";
import { icon } from "../components/icons.js";
import { popover } from "../components/popover.js";
import { toast } from "../components/toast.js";
import { clear, h } from "../dom.js";
import { renderMarkdown } from "../markdown.js";
import { navigate } from "../router.js";
import { rememberAgent, rememberConversation, rememberModel, rememberRouterPrefs, rememberTemperature, rememberedAgent, rememberedConversation, rememberedModel, rememberedRouterPrefs, rememberedTemperature, setCareerPrefillUrl, takeChatDraft, takeChatProject } from "../state.js";
import { formatBytes } from "./models.js";
import { ACCEPT as ATTACH_ACCEPT, formatBytes as fileSize } from "./files.js";

const PLACEHOLDERS = { tutor: "Cuéntame tu ejercicio o pega tu código..." };
const DEFAULT_PLACEHOLDER = "Escribe un mensaje";
const AGENT_ICONS = { general: "chat", developer: "developer", security: "security", research: "search", productivity: "dashboard", data: "finance", devops: "factory", architect: "organizations", tutor: "library", milo: "library" };
const TOOL_LABELS = { documents: "Consulta documentos" };
// Temáticas de NEXARO Router (ADR-0049). El servidor manda sus nombres en /api/models; estos
// solo se usan si aún no han llegado.
let TASK_NAMES = { cybersecurity: "ciberseguridad", coding: "programación", data: "datos", science: "ciencias", research: "investigación", writing: "redacción", reasoning: "razonamiento", general: "general" };
const MAX_ATTACHMENTS = 5; // igual que el servidor (ADR-0030); los tipos y tamaños los valida /api/files
const titleFrom = (text) => {
  const clean = String(text ?? "").replace(/\s+/g, " ").trim();
  return clean.length > 60 ? `${clean.slice(0, 57)}...` : clean || "Nueva conversación";
};

// Primer enlace http(s) de un mensaje, sin la puntuación final que suele acompañarlo.
export function firstUrl(text) {
  const match = /https?:\/\/[^\s<>"']+/i.exec(text);
  return match ? match[0].replace(/[).,;:!?»]+$/, "") : null;
}

export async function chatView({ container, params, shell }) {
  let conversationId = params[0] || null;
  // Proyecto (ADR-0027): el de la conversación abierta o, en una nueva, el elegido en su página.
  const pendingProject = conversationId ? null : takeChatProject();
  let project = pendingProject ? { id: pendingProject.id, name: pendingProject.name, instructions: Boolean(pendingProject.instructions) } : null;
  let sending = false;
  let controller = null;
  const destroyers = [];

  // ---------- Conversación ----------
  const messages = h("div", { class: "messages", role: "log", "aria-live": "polite" });
  const input = h("textarea", { id: "message", rows: "1", placeholder: DEFAULT_PLACEHOLDER, "aria-label": "Mensaje", "aria-describedby": "message-keys", maxlength: "8000" });
  const autosize = () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, Math.round(window.innerHeight * 0.4))}px`;
  };

  function setTitle(text) {
    shell.setTitle(text || "Nueva conversación");
  }

  // ---------- Agente (selector en el composer) ----------
  // La lista llega de GET /api/agents; hasta entonces, el general. Se recuerda entre visitas.
  let agents = [{ id: "general", name: "Asistente general", description: "", tools: ["documents"] }];
  let agentId = "general";
  const agentHint = h("span", { class: "visually-hidden", id: "chat-agent-hint" });
  const agentLabel = h("span", { class: "chip-label" });
  const agentPicker = popover({
    trigger: { class: "chip agent-trigger", "aria-label": "Agente", "aria-describedby": "chat-agent-hint", content: [icon("agents", { size: 16 }), agentLabel, icon("chevron", { size: 14 })] },
    panelClass: "picker agent-picker",
    panelLabel: "Elegir agente",
    placement: "up-start",
  });
  destroyers.push(agentPicker.destroy);
  const agentList = h("fieldset", { id: "chat-agent", class: "picker-list" }, h("legend", { class: "visually-hidden" }, "Agente"));
  agentPicker.panel.append(agentList, h("a", { class: "picker-footer", href: "#/agents" }, "Gestionar agentes"));
  const currentAgent = () => agents.find((a) => a.id === agentId) || agents[0];

  function renderAgents(selected) {
    agentId = agents.some((a) => a.id === selected) ? selected : "general";
    agentList.replaceChildren(agentList.firstChild, ...agents.map((agent) => {
      const tools = agent.tools ?? [];
      return h("label", { class: "picker-option" },
        h("input", { type: "radio", name: "chat-agent", value: agent.id, checked: agent.id === agentId, onchange: () => { agentId = agent.id; applyAgent(); agentPicker.close(); } }),
        h("span", { class: "picker-icon", "aria-hidden": "true" }, icon(agent.custom ? "agents" : AGENT_ICONS[agent.id] ?? "agents", { size: 16 })),
        h("span", { class: "picker-text" },
          h("span", { class: "picker-name" }, agent.name, agent.scope === "organization" ? h("span", { class: "picker-meta" }, ` (${agent.organization_name})`) : null),
          agent.description ? h("span", { class: "picker-desc" }, agent.description) : null,
          tools.length ? h("span", { class: "picker-tags" }, tools.map((tool) => h("span", { class: "tag" }, TOOL_LABELS[tool] ?? tool))) : null,
        ),
      );
    }));
    applyAgent();
  }

  // Las herramientas dependen del agente: sin «documents», no se consultan documentos.
  function applyAgent() {
    const agent = currentAgent();
    for (const radio of agentList.querySelectorAll("input")) radio.checked = radio.value === agent.id;
    input.placeholder = PLACEHOLDERS[agent.id] || DEFAULT_PLACEHOLDER;
    agentHint.textContent = agent.description;
    agentLabel.textContent = agent.name;
    const canRead = (agent.tools ?? []).includes("documents");
    useDocuments.disabled = !canRead;
    documentsOrg.disabled = !canRead;
    if (!canRead) useDocuments.checked = false;
    documentsBar.title = canRead ? "" : "Este agente no consulta documentos";
    renderContextChips();
    rememberAgent(agent.id);
  }
  function chooseAgent(id) {
    if (!agents.some((a) => a.id === id)) return false;
    agentId = id;
    applyAgent();
    return true;
  }

  async function loadAgents() {
    try {
      const data = await api.agents();
      if (data.agents?.length) agents = data.agents;
    } catch {
      // Sin la lista: el chat sigue con el agente general.
    }
    renderAgents(rememberedAgent());
  }

  // ---------- Modelo (selector en la cabecera) ----------
  // La lista se descubre en el proveedor (GET /api/models), nunca está fija aquí. «auto» = el
  // configurado con sus respaldos. Un modelo elegido no se cambia por otro: si deja de estar
  // instalado, el servidor responde con un error claro.
  let modelInfo = null;
  let model = "auto";
  const modelHint = h("p", { class: "picker-status", id: "chat-model-hint" });
  const modelLabel = h("span", { class: "chip-label" });
  const modelPicker = popover({
    trigger: { class: "chip model-trigger", "aria-label": "Modelo", "aria-describedby": "chat-model-hint", content: [modelLabel, icon("chevron", { size: 14 })] },
    panelClass: "picker model-picker",
    panelLabel: "Elegir modelo",
    placement: "down-end",
  });
  destroyers.push(modelPicker.destroy);
  modelPicker.element.hidden = true;
  const modelList = h("fieldset", { id: "chat-model", class: "picker-list" }, h("legend", { class: "visually-hidden" }, "Modelo"));
  // Temperatura (ADR-0032): null = la del modelo. Se envía en cada mensaje; es preferencia local.
  let temperature = rememberedTemperature();
  const temperatureRange = h("input", { id: "chat-temperature", type: "range", min: "0", max: "2", step: "0.1", "aria-describedby": "chat-temperature-hint" });
  const temperatureValue = h("output", { for: "chat-temperature", class: "temperature-value" });
  const temperatureReset = h("button", { type: "button", class: "link-button", onclick: () => setTemperature(null) }, "Usar la del modelo");
  const temperatureBox = h("div", { class: "temperature-control" },
    h("label", { for: "chat-temperature", class: "temperature-label" }, "Temperatura"),
    h("div", { class: "temperature-row" }, temperatureRange, temperatureValue),
    h("p", { class: "picker-desc", id: "chat-temperature-hint" }, "Baja: respuestas más previsibles. Alta: más variadas. Se aplica con Ollama."),
    temperatureReset,
  );
  temperatureRange.addEventListener("input", () => setTemperature(Number(temperatureRange.value)));
  function setTemperature(value) {
    temperature = value;
    rememberTemperature(value);
    renderTemperature();
  }
  function renderTemperature() {
    temperatureRange.value = String(temperature ?? 0.8);
    temperatureValue.textContent = temperature === null ? "Del modelo" : temperature.toFixed(1);
    temperatureReset.hidden = temperature === null;
  }
  renderTemperature();
  // Preferencias del router (ADR-0049): modelo por temática y respaldo. Locales por usuario; el
  // servidor solo las aplica si el modelo está instalado.
  // Se leen del almacenamiento cada vez (al pintar y al enviar): así valen igual en todas las
  // pestañas y vistas abiertas, no solo en la que las cambió.
  const routerFallback = h("input", { id: "router-fallback", type: "checkbox", onchange: () => saveRouterPrefs() });
  const routerRows = h("div", { class: "router-prefs" });
  const routerBox = h("details", { class: "router-box", hidden: true },
    h("summary", {}, "Preferencias del router"),
    h("p", { class: "picker-desc" }, "Elige un modelo para una temática o deja que decida el router."),
    routerRows,
    h("label", { class: "router-fallback" }, routerFallback, h("span", {}, "Si el modelo elegido falla, responder con otro instalado")),
  );
  function saveRouterPrefs() {
    const preferences = {};
    for (const select of routerRows.querySelectorAll("select")) if (select.value) preferences[select.name] = select.value;
    rememberRouterPrefs({ preferences, fallback: routerFallback.checked });
  }
  function renderRouterPrefs() {
    const routerPrefs = rememberedRouterPrefs();
    routerFallback.checked = routerPrefs.fallback;
    const installed = (modelInfo?.models ?? []).map((m) => m.name);
    const tasks = modelInfo?.router?.tasks ?? Object.keys(TASK_NAMES);
    routerRows.replaceChildren(...tasks.map((task) => {
      const wanted = routerPrefs.preferences[task] ?? "";
      const options = [h("option", { value: "" }, "Que decida el router"), ...installed.map((name) => h("option", { value: name, selected: name === wanted }, name))];
      // Una preferencia guardada de un modelo que ya no está: se muestra y no se aplica.
      if (wanted && !installed.includes(wanted)) options.push(h("option", { value: wanted, selected: true }, `${wanted} (no instalado)`));
      return h("label", { class: "router-pref" }, h("span", {}, TASK_NAMES[task] ?? task), h("select", { name: task, onchange: saveRouterPrefs }, options));
    }));
    routerBox.hidden = model !== "router" || !modelInfo?.router?.available;
  }
  modelPicker.panel.append(modelList, modelHint, routerBox, temperatureBox, h("a", { class: "picker-footer", href: "#/models" }, "Ver todos los modelos"));

  function modelOption(value, name, details) {
    return h("label", { class: "picker-option" },
      h("input", { type: "radio", name: "chat-model", value, checked: value === model, onchange: () => { setModel(value); modelPicker.close(); } }),
      h("span", { class: "picker-text" }, h("span", { class: "picker-name" }, name), details ? h("span", { class: "picker-desc" }, details) : null),
    );
  }

  function renderModels(selected) {
    model = selected || "auto";
    const installed = modelInfo?.models ?? [];
    const where = modelInfo?.cloud === true ? "Nube" : modelInfo?.cloud === false ? "Local" : null;
    const heading = [where, modelInfo?.provider].filter(Boolean).join(", ");
    const rows = [modelOption("auto", "Automático", `${modelInfo?.default_model ?? "Modelo predeterminado"}${modelInfo?.fallback?.length ? ", con respaldo" : ""}`)];
    if (modelInfo?.router?.task_names) TASK_NAMES = modelInfo.router.task_names;
    if (modelInfo?.router?.available) rows.push(modelOption("router", "Según la tarea", "NEXARO Router elige en cada mensaje según la temática, entre los instalados"));
    for (const m of installed) rows.push(modelOption(m.name, m.name, [m.parameter_size, m.quantization, m.size_bytes > 1 ? formatBytes(m.size_bytes) : null].filter(Boolean).join(", ")));
    if (!["auto", "router"].includes(model) && !installed.some((m) => m.name === model)) rows.push(modelOption(model, model, "No instalado"));
    modelList.replaceChildren(modelList.firstChild, heading ? h("p", { class: "picker-group" }, heading) : null, ...rows);
    applyModel();
  }

  function applyModel() {
    let warning = true;
    if (modelInfo && modelInfo.available === false) modelHint.textContent = "El proveedor de modelos no responde.";
    else if (model === "auto") {
      modelHint.textContent = `Activo: ${modelInfo?.default_model ?? "predeterminado"}${modelInfo?.fallback?.length ? ` (respaldo: ${modelInfo.fallback.join(", ")})` : ""}`;
      warning = false;
    } else if (model === "router") {
      modelHint.textContent = modelInfo?.router?.available ? "NEXARO Router elige el modelo en cada mensaje según la temática y solo cambia si compensa; si no hay uno adecuado, usa el automático." : "Este proveedor no permite elegir modelo: se usa el automático.";
      warning = !modelInfo?.router?.available;
    } else if (!(modelInfo?.models ?? []).some((m) => m.name === model)) modelHint.textContent = `«${model}» no está instalado: elige otro.`;
    else {
      modelHint.textContent = `Activo: ${model}`;
      warning = false;
    }
    modelHint.classList.toggle("is-warning", warning);
    modelLabel.textContent = model === "auto" ? modelInfo?.default_model ?? "Modelo" : model === "router" ? "Según la tarea" : model;
    modelPicker.button.classList.toggle("is-warning", warning);
    renderRouterPrefs();
  }
  function setModel(value) {
    model = value;
    for (const radio of modelList.querySelectorAll("input")) radio.checked = radio.value === value;
    applyModel();
    if (!conversationId) rememberModel(value);
  }

  async function loadModels() {
    try {
      modelInfo = await api.models();
    } catch {
      modelInfo = null; // sin la lista, el chat sigue en automático
    }
    modelPicker.element.hidden = !modelInfo?.selectable;
    renderModels(conversationId ? model : rememberedModel());
  }

  // ---------- Herramientas: adjuntos (almacenamiento común) y documentos de una organización ----------
  // Los adjuntos son archivos de Archivos (/api/files, ADR-0030): se suben allí (o se eligen de
  // los ya guardados) y el mensaje solo envía sus ids. Consultar los documentos de una
  // organización (Conocimiento) es otra herramienta, opt-in por mensaje.
  let organizations = [];
  const useDocuments = h("input", { id: "use-documents", type: "checkbox", onchange: () => renderContextChips() });
  const documentsOrg = h("select", { id: "documents-org", "aria-label": "Organización de los documentos", onchange: () => renderContextChips() });
  const documentsBar = h("label", { class: "docs-toggle", hidden: true }, useDocuments, h("span", {}, "Consultar documentos de"), documentsOrg);
  const attachInput = h("input", { id: "chat-attach", type: "file", accept: ATTACH_ACCEPT, multiple: true, class: "visually-hidden", tabindex: "-1", onchange: () => { addFiles([...attachInput.files]); attachInput.value = ""; } });
  const attachButton = h("button", { class: "menu-item", type: "button", onclick: () => { toolsPicker.close(); attachInput.click(); } }, icon("attach", { size: 16 }), "Adjuntar archivos");
  const pickButton = h("button", { class: "menu-item", type: "button", onclick: () => { toolsPicker.close(); filePicker.open(); } }, icon("files", { size: 16 }), "Elegir de Archivos");
  const toolsPicker = popover({
    trigger: { class: "icon-button tools-trigger", "aria-label": "Adjuntar y herramientas", title: "Adjuntar y herramientas", content: [icon("plus", { size: 18 })] },
    panelClass: "picker tools-picker",
    panelLabel: "Herramientas",
    placement: "up-start",
  });
  destroyers.push(toolsPicker.destroy);
  const noTools = h("p", { class: "picker-status" }, "Consultar documentos requiere pertenecer a una organización.");
  toolsPicker.panel.append(attachButton, pickButton, h("p", { class: "picker-status" }, "CSV, TSV, JSON, TXT, Markdown o PDF. Se guardan en Archivos."), documentsBar, noTools, h("a", { class: "picker-footer", href: "#/documents" }, "Gestionar documentos"));
  const contextChips = h("div", { class: "composer-context" });
  const attachmentTray = h("ul", { class: "composer-files", "aria-label": "Adjuntos", hidden: true });

  // Adjuntos pendientes: { key, name, size, type, fileId, status: uploading|ready|error, progress, error, abort, file }
  let queued = [];
  let sequence = 0;
  const uploading = () => queued.some((a) => a.status === "uploading");

  function startUpload(item) {
    item.status = "uploading";
    item.progress = 0;
    item.error = null;
    const task = uploadWithProgress(item.file, item.name, { projectId: project?.id ?? null, source: "chat", onProgress: (value) => { item.progress = value; renderTray(); } });
    item.abort = task.abort;
    renderTray();
    task.promise.then((stored) => {
      Object.assign(item, { status: "ready", fileId: stored.id, size: stored.size_bytes, type: stored.mime_type, abort: null });
      renderTray();
    }, (error) => {
      if (!queued.includes(item)) return; // quitado mientras subía
      Object.assign(item, { status: "error", error: error.message, abort: null });
      renderTray();
    });
  }

  function addFiles(files) {
    const room = MAX_ATTACHMENTS - queued.length;
    if (files.length > room) toast(`Como máximo ${MAX_ATTACHMENTS} adjuntos por mensaje.`, { error: true });
    for (const file of files.slice(0, Math.max(0, room))) {
      const item = { key: ++sequence, name: file.name, size: file.size, type: file.type, file, fileId: null };
      queued.push(item);
      startUpload(item);
    }
    input.focus();
  }

  function addStored(stored) {
    if (queued.some((a) => a.fileId === stored.id)) return toast("Ese archivo ya está adjunto.");
    if (queued.length >= MAX_ATTACHMENTS) return toast(`Como máximo ${MAX_ATTACHMENTS} adjuntos por mensaje.`, { error: true });
    queued.push({ key: ++sequence, name: stored.name, size: stored.size_bytes, type: stored.mime_type, fileId: stored.id, status: "ready", file: null });
    renderTray();
  }

  function removeAttachment(item) {
    item.abort?.(); // cancela la subida si sigue en curso
    queued = queued.filter((a) => a !== item);
    renderTray();
    input.focus();
  }

  function renderTray() {
    attachmentTray.hidden = queued.length === 0;
    attachmentTray.replaceChildren(...queued.map((item) => {
      const label = item.status === "uploading" ? `Subiendo ${Math.round(item.progress * 100)} %` : item.status === "error" ? item.error : fileSize(item.size);
      return h("li", { class: `composer-file is-${item.status}` },
        icon("attach", { size: 14 }),
        h("span", { class: "composer-file-copy" }, h("span", { class: "composer-file-name" }, item.name), h("span", { class: "composer-file-meta", role: item.status === "error" ? "alert" : null }, label)),
        item.status === "uploading" ? h("progress", { max: "1", value: String(item.progress), "aria-label": `Progreso de ${item.name}` }) : null,
        item.status === "error" && item.file ? h("button", { type: "button", class: "composer-file-retry", "aria-label": `Reintentar ${item.name}`, onclick: () => startUpload(item) }, "Reintentar") : null,
        h("button", { type: "button", class: "chip-remove", "aria-label": item.status === "uploading" ? `Cancelar la subida de ${item.name}` : `Quitar ${item.name}`, onclick: () => removeAttachment(item) }, icon("close", { size: 12 })));
    }));
  }

  // Elegir de Archivos: búsqueda y filtro sobre los archivos propios (no se duplica nada).
  const pickSearch = h("input", { id: "chat-file-search", type: "search", placeholder: "Buscar archivos", "aria-label": "Buscar archivos", autocomplete: "off" });
  const pickKind = h("select", { id: "chat-file-kind", "aria-label": "Tipo de archivo" }, h("option", { value: "" }, "Todos"), h("option", { value: "data" }, "Datos"), h("option", { value: "document" }, "Documentos"));
  const pickList = h("div", { class: "file-pick-list" });
  let stored = [];
  function renderPickList() {
    const query = pickSearch.value.trim().toLowerCase();
    const shown = stored.filter((f) => (!pickKind.value || f.kind === pickKind.value) && (!query || f.name.toLowerCase().includes(query)));
    pickList.replaceChildren(...(shown.length
      ? shown.map((f) => h("button", { class: "menu-item", type: "button", onclick: () => { addStored(f); filePicker.close(); input.focus(); } },
        h("span", {}, f.name), h("span", { class: "picker-desc" }, `${fileSize(f.size_bytes)}, ${f.kind === "data" ? "datos" : "documento"}`)))
      : [h("p", { class: "picker-status" }, stored.length ? "Ningún archivo coincide." : "Aún no tienes archivos guardados.")]));
  }
  pickSearch.addEventListener("input", renderPickList);
  pickKind.addEventListener("change", renderPickList);
  const filePicker = popover({
    trigger: { class: "visually-hidden", "aria-hidden": "true", tabindex: "-1" }, // se abre desde «Elegir de Archivos»
    panelClass: "picker file-picker",
    panelLabel: "Elegir de Archivos",
    placement: "up-start",
    onOpen: async () => {
      pickList.replaceChildren(h("p", { class: "picker-status" }, "Cargando..."));
      try {
        ({ files: stored } = await api.files());
      } catch (error) {
        pickList.replaceChildren(h("p", { class: "picker-status" }, error.message));
        return;
      }
      renderPickList();
      pickSearch.focus();
    },
  });
  destroyers.push(filePicker.destroy);
  filePicker.panel.append(h("div", { class: "file-pick-filters" }, pickSearch, pickKind), pickList, h("a", { class: "picker-footer", href: "#/files" }, "Gestionar archivos"));

  const selectedOrg = () => organizations.find((o) => o.id === documentsOrg.value);
  function renderContextChips() {
    const chips = [];
    if (useDocuments.checked && !useDocuments.disabled && selectedOrg()) {
      chips.push(h("span", { class: "context-chip" }, icon("documents", { size: 14 }), `Documentos de ${selectedOrg().name}`,
        h("button", { type: "button", class: "chip-remove", "aria-label": "Dejar de consultar documentos", onclick: () => { useDocuments.checked = false; renderContextChips(); } }, icon("close", { size: 12 }))));
    }
    contextChips.replaceChildren(...chips);
    contextChips.hidden = chips.length === 0;
  }

  async function loadOrganizations() {
    try {
      ({ organizations } = await api.organizations());
    } catch {
      organizations = []; // sin organizaciones o sin permiso: el chat funciona igual
    }
    if (!organizations.length) return renderContextChips();
    documentsOrg.replaceChildren(...organizations.map((o) => h("option", { value: o.id }, o.name)));
    documentsOrg.hidden = organizations.length < 2;
    documentsBar.hidden = false;
    noTools.hidden = true;
    renderContextChips();
  }

  // ---------- Contexto (cabecera): qué acompaña a tus mensajes ----------
  // Se calcula con el estado de la pantalla y se confirma con lo que devuelve el servidor en
  // `start.context` al enviar. No muestra contenido, solo qué se usa.
  const contextPicker = popover({
    trigger: { class: "chip context-trigger", "aria-label": "Contexto de la conversación", title: "Qué recibe el modelo", content: [icon("context", { size: 16 }), h("span", { class: "chip-label context-label" }, "Contexto")] },
    panelClass: "picker context-panel",
    panelLabel: "Contexto de la conversación",
    placement: "down-end",
    onOpen: () => renderContext(),
  });
  destroyers.push(contextPicker.destroy);
  const contextLabel = contextPicker.button.querySelector(".context-label");
  function renderContext() {
    const providerInfo = modelInfo?.provider ? `${modelInfo.provider}, ${modelInfo.cloud ? "en la nube" : "local"}` : "Sin datos del proveedor";
    const docsOn = useDocuments.checked && !useDocuments.disabled && selectedOrg();
    const row = (label, value, note) => h("div", { class: "context-row" }, h("dt", {}, label), h("dd", {}, value, note ? h("span", { class: "picker-desc" }, note) : null));
    contextPicker.panel.replaceChildren(
      h("p", { class: "picker-group" }, "Con cada mensaje se envía"),
      h("dl", { class: "context-list" },
        row("Historial", "Esta conversación", "Los mensajes recientes, no los de otras conversaciones."),
        row("Proyecto", project ? project.name : "Ninguno", project ? (project.instructions ? "Con sus instrucciones." : "Sin instrucciones.") : null),
        row("Documentos", docsOn ? selectedOrg().name : "No se consultan", docsOn ? "Solo los fragmentos relevantes para el mensaje." : null),
        row("Agente", currentAgent().name),
        row("Modelo", model === "auto" ? `Automático (${modelInfo?.default_model ?? "predeterminado"})` : model === "router" ? "Según la tarea (NEXARO Router)" : model, providerInfo),
      ),
      project ? h("a", { class: "picker-footer", href: `#/projects/${encodeURIComponent(project.id)}` }, "Abrir el proyecto") : null,
    );
  }
  function renderContextLabel() {
    contextLabel.textContent = project ? project.name : "Contexto";
    contextPicker.button.classList.toggle("has-project", Boolean(project));
  }

  // ---------- Menú de la conversación (cabecera) ----------
  const chatMenu = popover({
    trigger: { class: "icon-button", "aria-label": "Opciones de la conversación", title: "Opciones de la conversación", content: [icon("more", { size: 18 })] },
    panelClass: "menu",
    panelLabel: "Opciones de la conversación",
    placement: "down-end",
    onOpen: (panel) => {
      panel.replaceChildren(
        h("button", { class: "menu-item", type: "button", onclick: () => { chatMenu.close(); startNew(); } }, icon("plus", { size: 16 }), "Nueva conversación"),
        conversationId ? h("button", { class: "menu-item", type: "button", onclick: renameCurrent }, icon("edit", { size: 16 }), "Renombrar") : null,
        conversationId ? moveMenu : null,
        conversationId ? h("button", { class: "menu-item danger", type: "button", onclick: () => { chatMenu.close(); shell.history.remove(conversationId); } }, icon("trash", { size: 16 }), "Eliminar") : null,
      );
    },
  });
  destroyers.push(chatMenu.destroy);
  // Mover a un proyecto: la lista se pide al abrir el menú (proyectos reales del usuario).
  const moveMenu = h("div", { class: "menu-group move-menu" });
  chatMenu.button.addEventListener("click", async () => {
    if (!conversationId || chatMenu.panel.hidden) return;
    moveMenu.replaceChildren(h("p", { class: "picker-group" }, "Proyecto"));
    let list = [];
    try {
      ({ projects: list } = await api.projects());
    } catch {
      moveMenu.append(h("p", { class: "picker-status" }, "No se pudieron cargar los proyectos."));
      return;
    }
    for (const item of list) {
      if (item.id === project?.id) continue;
      moveMenu.append(h("button", { class: "menu-item", type: "button", onclick: () => moveTo(item) }, icon("projects", { size: 16 }), `Mover a «${item.name}»`));
    }
    if (project) moveMenu.append(h("button", { class: "menu-item", type: "button", onclick: () => moveTo(null) }, icon("close", { size: 16 }), "Quitar del proyecto"));
    if (!list.length) moveMenu.append(h("a", { class: "menu-item", href: "#/projects" }, icon("plus", { size: 16 }), "Crear un proyecto"));
  });
  async function moveTo(target) {
    chatMenu.close();
    try {
      await api.moveConversation(conversationId, target?.id ?? null);
    } catch (error) {
      toast(error.message, { error: true });
      return;
    }
    project = target ? { id: target.id, name: target.name, instructions: Boolean(target.has_instructions) } : null;
    renderContextLabel();
    toast(target ? `Movida a «${target.name}».` : "Quitada del proyecto.");
  }
  async function renameCurrent() {
    chatMenu.close();
    const title = await shell.history.rename(conversationId, document.getElementById("page-title")?.textContent ?? "");
    if (title) setTitle(title);
  }
  shell.setControls(contextPicker.element, modelPicker.element, chatMenu.element);
  renderContextLabel();

  // ---------- Mensajes ----------
  function startNew() {
    rememberConversation(null);
    navigate("/chat");
  }

  const welcome = () => h("div", { class: "welcome" },
    h("h2", {}, "¿En qué puedo ayudarte hoy?"),
    h("p", {}, "Tus conversaciones se guardan en tu cuenta y solo tú puedes verlas."),
  );
  // Sugerencias bajo el composer, solo sin conversación. Usan agentes y herramientas reales.
  const suggestions = h("ul", { class: "suggestions", "aria-label": "Sugerencias" }, [
    ["documents", "Analizar un documento", () => { toolsPicker.open(); attachButton.focus(); }],
    ["developer", "Escribir código", () => chooseAgent("developer") && input.focus()],
    ["search", "Investigar un tema", () => chooseAgent("research") && input.focus()],
    ["agents", "Elegir un agente", () => agentPicker.open()],
  ].map(([name, label, run]) => h("li", {}, h("button", { type: "button", class: "suggestion", onclick: run }, icon(name, { size: 16 }), label))));
  function showWelcome() {
    clear(messages).append(welcome());
    chatMain.classList.add("is-empty");
    setTitle("Nueva conversación");
  }

  function addMessage(role, text, { copy = false, files = [], messageId = null, rating = null } = {}) {
    messages.querySelector(".welcome")?.remove();
    chatMain.classList.remove("is-empty");
    const markdown = role === "assistant";
    const node = h("div", { class: `message ${role}${markdown ? " md" : ""}` });
    if (markdown) node.append(...renderMarkdown(text));
    else node.textContent = text;
    if (files.length) node.append(messageFiles(files));
    if (copy && text) addCopy(node, () => text);
    if (role === "assistant" && messageId) addFeedback(node, messageId, rating);
    messages.append(node);
    messages.scrollTop = messages.scrollHeight;
    return node;
  }

  // Copia el texto original del mensaje (no el HTML pintado). Solo con la API del portapapeles:
  // si el navegador la bloquea (contexto no seguro, permisos), se avisa en lugar de fallar en silencio.
  function addCopy(node, getText) {
    const label = h("span", { class: "visually-hidden" }, "Copiar");
    const button = h("button", { class: "message-copy", type: "button", "aria-label": "Copiar mensaje", title: "Copiar mensaje" }, icon("copy", { size: 15 }), label);
    let timer = null;
    button.addEventListener("click", async () => {
      try {
        if (!navigator.clipboard?.writeText) throw new Error("sin portapapeles");
        await navigator.clipboard.writeText(getText());
      } catch {
        toast("No se pudo copiar. Selecciona el texto y cópialo manualmente.", { error: true });
        return;
      }
      button.replaceChildren(icon("check", { size: 15 }), label);
      label.textContent = "Copiado";
      button.setAttribute("aria-label", "Copiado");
      clearTimeout(timer);
      timer = setTimeout(() => {
        button.replaceChildren(icon("copy", { size: 15 }), label);
        label.textContent = "Copiar";
        button.setAttribute("aria-label", "Copiar mensaje");
      }, 1600);
    });
    node.append(h("div", { class: "message-actions" }, button));
  }

  // Valoración de una respuesta (ADR-0057): útil / no útil y, si no lo fue, un motivo de una lista
  // cerrada (sin texto libre). Pulsar otra vez la misma valoración la quita. Los botones usan
  // aria-pressed para que el estado se anuncie; los motivos son botones normales, sin menús.
  // Clase propia `message-rate`, no `message-copy`: los selectores del botón de copiar no deben
  // encontrarlos (fallo detectado en el test de Chromium, PR #168).
  const REASONS = [
    ["incorrect", "Incorrecta"],
    ["incomplete", "Incompleta"],
    ["ignored_instructions", "No siguió las instrucciones"],
    ["unsafe", "Insegura"],
    ["too_slow", "Demasiado lenta"],
    ["other", "Otro motivo"],
  ];
  function addFeedback(node, messageId, initial) {
    let current = initial; // { rating, reason } | null
    const make = (rating, name, label) => h("button", { class: "message-rate", type: "button", "aria-label": label, title: label, "aria-pressed": "false", "data-rating": rating }, icon(name, { size: 15 }));
    const up = make("up", "thumbUp", "Respuesta útil");
    const down = make("down", "thumbDown", "Respuesta no útil");
    const reasons = h("div", { class: "message-reasons", role: "group", "aria-label": "¿Qué falló?", hidden: true },
      REASONS.map(([value, text]) => h("button", { class: "message-reason", type: "button", "aria-pressed": "false", "data-reason": value, onclick: () => save("down", value) }, text)));
    function render() {
      up.setAttribute("aria-pressed", String(current?.rating === "up"));
      down.setAttribute("aria-pressed", String(current?.rating === "down"));
      reasons.hidden = current?.rating !== "down";
      for (const b of reasons.children) b.setAttribute("aria-pressed", String(current?.reason === b.dataset.reason));
    }
    // Los envíos van en cola: dos peticiones simultáneas podrían llegar al servidor en otro orden
    // y la última pulsación se perdería. `saved` es lo que el servidor ha confirmado.
    let saved = initial;
    let queue = Promise.resolve();
    function save(rating, reason = null) {
      const clearing = reason === null && current?.rating === rating;
      const next = clearing ? null : { rating, reason };
      current = next;
      render();
      queue = queue.then(async () => {
        try {
          if (next) await api.rateMessage(messageId, next.rating, next.reason);
          else await api.clearMessageRating(messageId);
          saved = next;
        } catch (error) {
          current = saved;
          render();
          toast(error.message || "No se pudo guardar la valoración.", { error: true });
        }
      });
    }
    up.addEventListener("click", () => save("up"));
    down.addEventListener("click", () => save("down"));
    let bar = node.querySelector(":scope > .message-actions");
    if (!bar) {
      bar = h("div", { class: "message-actions" });
      node.append(bar);
    }
    bar.append(up, down);
    node.append(reasons);
    render();
  }

  // Adjuntos de un mensaje: nombre (descargable si el archivo sigue existiendo), tamaño y, si no
  // entró entero en el contexto, el motivo. Viene de la conversación guardada o del evento
  // `attachments` del envío.
  function messageFiles(files) {
    return h("ul", { class: "message-files", "aria-label": "Adjuntos" }, files.map((f) => h("li", { class: `message-file${f.included === false ? " is-skipped" : ""}` },
      icon("attach", { size: 14 }),
      f.file_id ? h("a", { href: api.fileUrl(f.file_id), download: f.name ?? "" }, f.name ?? "archivo") : h("span", {}, "Archivo eliminado"),
      f.size_bytes ? h("span", { class: "message-file-meta" }, fileSize(f.size_bytes)) : null,
      f.note ? h("span", { class: "message-file-note" }, f.included === false ? `No se envió: ${f.note}` : f.note) : null)));
  }

  function addNote(parent, text, kind = "note") {
    parent.append(h("div", { class: `message-note ${kind}` }, text));
  }

  // El chat no abre enlaces (el modelo solo ve el texto). Para una oferta, Empleo sí la lee.
  function addLinkNotice(parent, url) {
    const open = h("a", { href: "#/career/new", onclick: () => setCareerPrefillUrl(url) }, "Analizar el enlace en Empleo");
    parent.append(h("div", { class: "message-note" }, "El chat no abre enlaces: el asistente solo ve el texto que escribes. Si es una oferta de empleo, ", open, "."));
  }

  function addSources(parent, sources) {
    if (!sources.length) return addNote(parent, "No hay fragmentos relevantes en tus documentos para este mensaje.");
    parent.append(
      h("details", { class: "message-sources" },
        h("summary", {}, `Fuentes (${sources.length})`),
        h("ol", { class: "sources" }, sources.map((s) => h("li", {}, h("strong", {}, s.title), h("span", { class: "hint" }, `, fragmento ${s.ordinal + 1}`), h("p", {}, s.snippet)))),
      ),
    );
  }

  // Qué decidió NEXARO Router (ADR-0049): una línea y, al desplegarla, temática, confianza,
  // motivo, respaldo y descartados. Solo metadatos: el servidor no devuelve el mensaje.
  function addRouting(parent, routing, served) {
    const task = TASK_NAMES[routing.task] ?? routing.task;
    const answered = served?.model || routing.model;
    const usedFallback = Boolean(served?.fallbacks_used);
    const summary = routing.fallback
      ? `Según la tarea (${task}): sin modelo compatible instalado, respondió ${answered}.`
      : usedFallback
        ? `Según la tarea (${task}): ${routing.model} falló y respondió ${answered} (respaldo).`
        : `Según la tarea (${task}): respondió ${answered}${routing.switched ? ` (antes ${routing.previous})` : ""}.`;
    let detected = task;
    if (routing.ambiguous) detected = "general (mensaje ambiguo)";
    else if (routing.mixed && routing.secondary) detected = `${task} y ${TASK_NAMES[routing.secondary] ?? routing.secondary}`;
    const row = (label, value) => [h("dt", {}, label), h("dd", {}, value)];
    parent.append(
      h("details", { class: "message-sources message-routing" },
        h("summary", {}, summary),
        h("dl", { class: "details routing-details" },
          ...row("Temática detectada", `${detected}, confianza ${Math.round((routing.confidence ?? 1) * 100)} %`),
          ...row("Modelo seleccionado", routing.model),
          ...row("Motivo", routing.reason),
          ...row("Respaldo", routing.fallbacks?.length ? routing.fallbacks.join(", ") : "Sin respaldo"),
          ...row("Estado", usedFallback ? `Respondió ${answered} tras ${served.fallbacks_used} respaldo(s)` : "Disponible"),
          ...(routing.discarded?.length ? row("Descartados", routing.discarded.map((d) => `${d.model}: ${d.reason}`).join("; ")) : []),
        ),
      ),
    );
  }

  // Solo se repinta el mensaje en curso, como mucho cada ~60 ms, no todo el historial.
  function liveRenderer(node) {
    let text = "";
    let timer = null;
    const paint = () => {
      timer = null;
      node.replaceChildren(...renderMarkdown(text));
      messages.scrollTop = messages.scrollHeight;
    };
    return {
      push(piece) {
        text += piece;
        if (timer === null) timer = setTimeout(paint, 60);
      },
      flush() {
        if (timer !== null) clearTimeout(timer);
        if (text) paint();
      },
      get text() {
        return text;
      },
    };
  }

  // ---------- Composer ----------
  const sendLabel = h("span", { class: "visually-hidden" }, "Enviar");
  const send = h("button", { class: "send-button", type: "submit", "aria-label": "Enviar mensaje", title: "Enviar (Intro)" }, icon("send", { size: 18 }), sendLabel);
  function setSending(value) {
    sending = value;
    sendLabel.textContent = value ? "Detener" : "Enviar";
    send.replaceChildren(icon(value ? "stop" : "send", { size: 18 }), sendLabel);
    send.type = value ? "button" : "submit";
    send.classList.toggle("is-stop", value);
    send.setAttribute("aria-label", value ? "Detener la respuesta" : "Enviar mensaje");
    send.title = value ? "Detener" : "Enviar (Intro)";
  }

  // Turno de pantalla: un envío, o una apertura posterior, invalida a una apertura que aún espera al
  // servidor. Al entrar en /chat se restaura la última conversación en segundo plano; si el usuario
  // ya ha enviado un mensaje, esa restauración no debe borrarlo ni cortar la respuesta en curso.
  let screenTurn = 0;

  async function openConversation(id) {
    const turn = ++screenTurn;
    const superseded = () => turn !== screenTurn;
    try {
      const data = await api.conversation(id);
      if (superseded()) return;
      conversationId = id;
      rememberConversation(id);
      shell.history.setActive(id);
      clear(messages);
      chatMain.classList.remove("is-empty");
      setTitle(data.conversation.title || titleFrom(data.messages.find((m) => m.role === "user")?.content));
      project = data.conversation.project ?? null;
      renderContextLabel();
      for (const message of data.messages) addMessage(message.role === "user" ? "user" : "assistant", message.content, { copy: true, files: message.attachments ?? [], messageId: message.id, rating: message.feedback ?? null });
      // Al reabrir una conversación se continúa con su modelo y con el agente de la última respuesta.
      await modelsReady;
      if (superseded()) return;
      renderModels(data.conversation.model || "auto");
      await agentsReady;
      if (superseded()) return;
      const last = [...data.messages].reverse().find((m) => m.role === "assistant" && m.agent);
      if (last) chooseAgent(last.agent);
    } catch (error) {
      // Ya no existe: se olvida (si sigue siendo la recordada; un envío posterior pudo cambiarla).
      if (error.status === 404 && rememberedConversation() === id) rememberConversation(null);
      if (superseded()) return;
      if (error.status === 404) {
        conversationId = null;
        showWelcome();
        // Solo se corrige la dirección: volver a montar la vista (navigate) borraba lo que el
        // usuario estuviera haciendo, sin aportar nada (la bienvenida ya está en pantalla).
        history.replaceState(null, "", "#/chat");
        return;
      }
      clear(messages);
      addMessage("assistant error", error.message);
    }
  }

  async function onSubmit(event) {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || sending) return;
    if (uploading()) return toast("Espera a que terminen de subirse los adjuntos.", { error: true });
    if (queued.some((a) => a.status === "error")) return toast("Hay adjuntos con error: reinténtalos o quítalos antes de enviar.", { error: true });
    const sentFiles = queued.map((a) => ({ file_id: a.fileId, name: a.name, size_bytes: a.size }));
    const fileIds = sentFiles.map((f) => f.file_id);
    queued = [];
    renderTray();
    screenTurn++; // lo que muestra la pantalla ahora es este envío (ver openConversation)
    setSending(true);
    input.value = "";
    autosize();
    const userNode = addMessage("user", text, { copy: true, files: sentFiles });
    const pending = addMessage("assistant", "Pensando...");
    pending.classList.add("generating");
    pending.setAttribute("aria-busy", "true");
    const live = liveRenderer(pending);
    let started = false;
    let failure = null;
    let truncated = false;
    let aborted = false;
    let sources = null;
    let routing = null; // NEXARO Router: qué modelo eligió (se muestra al terminar)
    let served = null; // modelo que respondió y respaldos usados (fragmento final)
    let answerId = null; // id de la respuesta guardada: permite valorarla (ADR-0057)
    const documentOrganizationId = !documentsBar.hidden && !useDocuments.disabled && useDocuments.checked ? documentsOrg.value : null;
    controller = new AbortController();
    try {
      await api.chatStream(text, conversationId, {
        signal: controller.signal,
        documentOrganizationId,
        agent: agentId,
        model: modelPicker.element.hidden ? null : model,
        router: rememberedRouterPrefs(),
        temperature,
        projectId: project?.id ?? null,
        fileIds,
        onEvent(item) {
          if (item.event === "start") {
            if (item.context) {
              project = item.context.project ?? null;
              renderContextLabel();
            }
            const isNew = item.conversation_id !== conversationId;
            conversationId = item.conversation_id;
            rememberConversation(conversationId);
            shell.history.setActive(conversationId);
            if (isNew) {
              history.replaceState(null, "", `#/chat/${encodeURIComponent(conversationId)}`);
              setTitle(titleFrom(text));
            }
          } else if (item.event === "routing") routing = item.routing;
          else if (item.event === "attachments") {
            // Qué entró realmente en el contexto: sustituye a la lista provisional.
            const byId = new Map(sentFiles.map((f) => [f.file_id, f]));
            userNode.querySelector(".message-files")?.replaceWith(messageFiles(item.attachments.map((a) => ({ ...a, size_bytes: byId.get(a.file_id)?.size_bytes }))));
          } else if (item.event === "sources") sources = item.sources;
          else if (item.event === "token") {
            if (!started) {
              started = true;
              pending.replaceChildren();
            }
            live.push(item.content);
          } else if (item.event === "done") {
            truncated = Boolean(item.truncated);
            served = item.metrics ?? null;
            answerId = item.message_id ?? null;
          }
          else if (item.event === "error") failure = aiErrorText(item);
        },
      });
    } catch (error) {
      if (error?.name === "AbortError") aborted = true;
      else failure = aiErrorText(error);
    } finally {
      live.flush();
      pending.classList.remove("generating");
      pending.removeAttribute("aria-busy");
      controller = null;
    }
    if (aborted) {
      if (!started) pending.replaceChildren();
      addNote(pending, "Respuesta detenida.");
    } else if (failure) {
      if (!started) {
        pending.className = "message assistant error";
        pending.textContent = failure;
      } else addNote(pending, failure, "error");
    } else if (truncated) addNote(pending, "Respuesta cortada por el límite de longitud. Pídeme que continúe.");
    if (sources && !failure) addSources(pending, sources);
    if (routing && started) addRouting(pending, routing, served);
    if (live.text) addCopy(pending, () => live.text);
    if (answerId && !failure) addFeedback(pending, answerId, null);
    const link = firstUrl(text);
    if (link && !aborted) addLinkNotice(pending, link);
    setSending(false);
    input.focus();
    await shell.history.refresh();
    shell.refreshHealth();
  }

  send.addEventListener("click", () => {
    if (sending) controller?.abort();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!sending) send.click();
    }
  });
  input.addEventListener("input", autosize);

  const composer = h("form", { class: "composer", onsubmit: onSubmit },
    contextChips,
    attachmentTray,
    input,
    h("div", { class: "composer-bar" },
      toolsPicker.element,
      filePicker.element,
      agentPicker.element,
      h("span", { class: "composer-spacer" }),
      send,
    ),
  );
  // Arrastrar y soltar archivos sobre el composer: misma subida que el selector.
  composer.addEventListener("dragover", (event) => {
    if (!event.dataTransfer?.types?.includes("Files")) return;
    event.preventDefault();
    composer.classList.add("is-dropping");
  });
  composer.addEventListener("dragleave", () => composer.classList.remove("is-dropping"));
  composer.addEventListener("drop", (event) => {
    const files = [...(event.dataTransfer?.files ?? [])];
    composer.classList.remove("is-dropping");
    if (!files.length) return;
    event.preventDefault();
    addFiles(files);
  });

  const chatMain = h("div", { class: "chat-main" },
    messages,
    h("div", { class: "composer-wrap" },
      composer,
      suggestions,
      attachInput,
      agentHint,
      h("p", { class: "composer-note", id: "message-keys" }, "Intro envía. Mayús + Intro, salto de línea."),
    ),
  );
  container.append(chatMain);

  // En paralelo con la conversación: no retrasan ni pisan lo que el usuario ya esté escribiendo.
  const agentsReady = loadAgents();
  const modelsReady = loadModels();
  const organizationsReady = loadOrganizations();
  // El historial vive en la barra lateral; se refresca al entrar por si cambió en otra pestaña.
  const historyReady = shell.history.refresh();

  // Restaurar la última conversación al entrar en /chat sin id.
  if (!conversationId) {
    const remembered = rememberedConversation();
    if (remembered) {
      await openConversation(remembered);
      if (conversationId) history.replaceState(null, "", `#/chat/${encodeURIComponent(conversationId)}`);
    } else showWelcome();
  } else await openConversation(conversationId);
  await Promise.all([agentsReady, modelsReady, organizationsReady, historyReady]);
  if (pendingProject && !conversationId) {
    if (pendingProject.agent) chooseAgent(pendingProject.agent);
    if (pendingProject.model) renderModels(pendingProject.model); // sin guardarlo como preferencia general
    // La organización se propone, pero la consulta de documentos sigue siendo opt-in.
    if (pendingProject.document_organization_id && organizations.some((o) => o.id === pendingProject.document_organization_id)) {
      documentsOrg.value = pendingProject.document_organization_id;
      renderContextChips();
    }
    setTitle(`Nueva conversación en ${pendingProject.name}`);
  }
  // Borrador preparado desde la biblioteca de prompts o el Learning Hub: se coloca en el cuadro,
  // no se envía solo. Si esta vista ya se sustituyó (el usuario navegó a otra mientras cargaba),
  // el borrador se deja para la vista siguiente en lugar de perderlo.
  if (input.isConnected) {
    const draft = takeChatDraft();
    if (draft) input.value = draft;
  }
  autosize();
  input.focus();

  return () => {
    controller?.abort();
    for (const destroy of destroyers) destroy();
  };
}
