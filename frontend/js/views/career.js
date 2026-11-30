// Career Assistant, fase 1 (ADR-0037). «Empleo»: a la izquierda las candidaturas; a la derecha la
// candidatura abierta (oferta, requisitos y encaje) o el perfil profesional (#/career/profile).
// La IA solo PROPONE datos de la oferta, requisitos y veredictos: el usuario revisa y guarda. La
// puntuación la calcula el servidor y se presenta como estimación, no como medida.
import { api } from "../api.js";
import { confirmDialog } from "../components/dialog.js";
import { icon } from "../components/icons.js";
import { aiErrorState, aiErrorText, aiProgress } from "../components/ai-status.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";
import { clear, h } from "../dom.js";
import { navigate } from "../router.js";
import { setCareerAutoExtract, takeCareerAutoExtract, takeCareerPrefillUrl } from "../state.js";

export const STATUS = [
  ["detectada", "Oferta detectada"],
  ["pendiente_analisis", "Pendiente de analizar"],
  ["analizada", "Analizada"],
  ["cv_preparado", "CV preparado"],
  ["candidatura_preparada", "Candidatura preparada"],
  ["aplicada", "Aplicada"],
  ["entrevista", "Entrevista"],
  ["segunda_entrevista", "Segunda entrevista"],
  ["oferta_recibida", "Oferta recibida"],
  ["rechazada", "Rechazada"],
  ["descartada", "Descartada"],
  ["cerrada", "Cerrada"],
];
const CATEGORIES = [
  ["experiencia", "Experiencia"], ["formacion", "Formación"], ["tecnica", "Técnica"], ["herramienta", "Herramienta"],
  ["idioma", "Idioma"], ["personal", "Competencia personal"], ["condicion", "Condición"], ["otro", "Otro"],
];
const VERDICTS = [["cumple", "Cumple"], ["parcial", "Parcial"], ["no_cumple", "No cumple"], ["sin_datos", "Sin datos"]];
const RECOMMENDATION = {
  aplicar_ya: "Aplicar ya",
  aplicar_con_cv_adaptado: "Aplicar con CV adaptado",
  aplicar_si_interes: "Aplicar si te interesa",
  no_priorizar: "No priorizar",
};
const BLOCKS = [["requirements", "Requisitos"], ["experience", "Experiencia"], ["education", "Formación"], ["technical", "Técnica"], ["skills", "Competencias"], ["language", "Idiomas"], ["other", "Otros"], ["conditions", "Condiciones"]];
const CRITERION = { modalidad: "Modalidad", salario: "Salario", vehiculo: "Vehículo", ubicacion: "Ubicación" };
const MODALITY = [["", "Sin indicar"], ["remote", "Teletrabajo"], ["hybrid", "Híbrido"], ["onsite", "Presencial"]];
export const KINDS = [
  ["experience", "Experiencia"], ["education", "Formación"], ["certification", "Certificaciones"],
  ["skill", "Competencias"], ["language", "Idiomas"], ["project", "Proyectos"],
];
const STATUS_OPTIONS = {
  education: [["", "—"], ["completed", "Finalizada"], ["in_progress", "En curso"]],
  certification: [["", "—"], ["obtained", "Obtenida"], ["in_preparation", "En preparación"]],
  project: [["", "—"], ["active", "Activo"], ["completed", "Terminado"], ["archived", "Archivado"]],
};
const LEVEL_OPTIONS = {
  skill: [["", "—"], ["basic", "Básico"], ["intermediate", "Intermedio"], ["advanced", "Avanzado"]],
  language: [["", "—"], ...["A1", "A2", "B1", "B2", "C1", "C2"].map((l) => [l, l]), ["native", "Nativo"]],
};
const statusLabel = Object.fromEntries(STATUS);
const categoryLabel = Object.fromEntries(CATEGORIES);
const verdictLabel = Object.fromEntries(VERDICTS);
const kindLabel = Object.fromEntries(KINDS);
const BATCH = 6; // requisitos por llamada (cabe en la ventana del modelo local)

const select = (attrs, options, current) => h("select", attrs, options.map(([value, label]) => h("option", { value, selected: value === (current ?? "") }, label)));
const euros = (cents) => (cents == null ? "" : String(cents / 100).replace(".", ","));
function cents(text) {
  const trimmed = String(text).trim().replace(/\./g, "").replace(",", ".");
  if (trimmed === "") return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 ? Math.round(value * 100) : NaN;
}
const lines = (text) => text.split("\n").map((l) => l.trim()).filter(Boolean);
const field = (label, control, hint) => h("label", { class: "field" }, h("span", {}, label), control, hint ? h("small", { class: "hint" }, hint) : null);

// Con proveedores en la nube configurados, el servidor pide confirmación (409) antes de enviar el
// perfil o la oferta fuera del equipo.
async function withCloudConsent(call) {
  try {
    return await call(false);
  } catch (error) {
    if (error.status !== 409) throw error;
    const ok = await confirmDialog({ title: "¿Enviar a un proveedor en la nube?", message: `${error.message}. Tu perfil y la oferta son datos personales.`, confirmLabel: "Enviar" });
    if (!ok) throw new Error("Cancelado: no se ha enviado nada.");
    return call(true);
  }
}

export async function careerView({ container, params, shell }) {
  shell.setTitle("Empleo");
  const target = params[0] ?? null;
  const layout = h("div", { class: "writing factory career" });
  const list = h("nav", { class: "writing-list", "aria-label": "Candidaturas" });
  const pane = h("div", { class: "writing-pane" });
  layout.append(list, pane);
  container.append(layout);
  let paneGeneration = 0;

  async function loadList() {
    clear(list).append(
      h("button", { class: "button primary writing-new", type: "button", onclick: showNewForm }, icon("plus", { size: 16 }), "Nueva oferta"),
      h("a", { href: "#/career/profile", class: `writing-link${target === "profile" ? " active" : ""}`, "aria-current": target === "profile" ? "page" : null }, h("strong", {}, "Perfil profesional"), h("small", {}, "La fuente de hechos del análisis")),
    );
    try {
      const { applications } = await api.careerApplications();
      if (!applications.length) return list.append(h("p", { class: "hint" }, "Aún no hay ofertas."));
      list.append(h("ul", {}, applications.map((a) => h("li", {}, h("a", {
        href: `#/career/${encodeURIComponent(a.id)}`,
        class: `writing-link${a.id === target ? " active" : ""}`,
        "aria-current": a.id === target ? "page" : null,
      }, h("strong", {}, a.title || "Oferta sin título"), h("small", {}, [a.company || "Empresa sin indicar", statusLabel[a.status], a.overall == null ? null : `${a.overall} %`].filter(Boolean).join(", ")))))));
    } catch (error) {
      list.append(h("p", { class: "hint" }, error.message));
    }
  }

  function showNewForm() {
    paneGeneration += 1;
    const text = h("textarea", { id: "career-offer-text", rows: "14", maxlength: "60000", placeholder: "Pega aquí el texto completo de la oferta." });
    const url = h("input", { id: "career-offer-url", type: "url", maxlength: "2000", placeholder: "https://...", autocomplete: "url" });
    const submit = h("button", { class: "button primary", type: "submit" }, "Leer oferta");
    const status = h("p", { class: "hint", role: "status" });
    const modeLink = h("input", { type: "radio", name: "career-mode", value: "link", checked: true });
    const modeText = h("input", { type: "radio", name: "career-mode", value: "text" });
    const textField = field("Texto de la oferta", text);
    const urlHint = h("small", { class: "hint" });
    function applyMode() {
      const byLink = modeLink.checked;
      textField.hidden = byLink;
      text.required = !byLink;
      url.required = byLink;
      urlHint.textContent = byLink
        ? "NEXARO lee la página una vez, como un navegador sin sesión. LinkedIn y otros portales con login o JavaScript pueden no dejarla leer: entonces pega el texto."
        : "Opcional: solo como referencia, no se descarga.";
      submit.textContent = byLink ? "Leer oferta" : "Guardar oferta";
    }
    modeLink.addEventListener("change", applyMode);
    modeText.addEventListener("change", applyMode);
    async function onSubmit(event) {
      event.preventDefault();
      submit.disabled = true;
      try {
        if (modeLink.checked) {
          status.replaceChildren("Extrayendo contenido de la URL...");
          const { application, fetch: info } = await api.createCareerApplicationFromUrl(url.value.trim());
          setCareerAutoExtract({ id: application.id, method: info.method, truncated: info.truncated });
          return navigate(`/career/${encodeURIComponent(application.id)}`);
        }
        const created = await api.createCareerApplication({ raw_text: text.value, url: url.value.trim() || null });
        navigate(`/career/${encodeURIComponent(created.id)}`);
      } catch (error) {
        status.replaceChildren();
        submit.disabled = false;
        if (error.status === 409 && error.detail?.application_id) {
          toast("Ya tenías esta oferta: se abre la existente.");
          return navigate(`/career/${encodeURIComponent(error.detail.application_id)}`);
        }
        if (modeLink.checked && String(error.detail?.code ?? "").startsWith("url_")) {
          // La web no se deja leer: se ofrece pegar el texto conservando el enlace como referencia.
          const paste = h("button", { class: "button secondary small", type: "button", onclick: () => {
            modeText.checked = true;
            applyMode();
            status.replaceChildren();
            text.focus();
          } }, "Pegar el texto");
          return status.replaceChildren(h("span", { role: "alert" }, aiErrorText(error)), " ", paste);
        }
        toast(aiErrorText(error), { error: true });
      }
    }
    clear(pane).append(h("form", { class: "writing-sheet factory-form career-new stack", onsubmit: onSubmit },
      h("h2", {}, "Nueva oferta"),
      h("fieldset", { class: "career-modalities" }, h("legend", {}, "Cómo añadirla"),
        h("label", { class: "factory-check" }, modeLink, "Desde su enlace"),
        h("label", { class: "factory-check" }, modeText, "Pegando el texto")),
      h("label", { class: "field" }, h("span", {}, "Enlace de la oferta"), url, urlHint),
      textField,
      h("p", { class: "hint" }, "La oferta se trata como datos: si contiene instrucciones dirigidas a la IA, no se siguen."),
      h("div", { class: "factory-actions" }, submit),
      status));
    applyMode();
    const prefill = takeCareerPrefillUrl();
    if (prefill) {
      url.value = prefill;
      submit.focus();
    } else url.focus();
  }

  async function open(load, render) {
    const generation = ++paneGeneration;
    pane.append(loadingState());
    try {
      const data = await load();
      if (generation === paneGeneration) clear(pane).append(render(data));
    } catch (error) {
      if (generation === paneGeneration) clear(pane).append(errorState(error.message));
    }
  }

  const startGeneration = paneGeneration;
  await loadList();
  if (paneGeneration !== startGeneration) return;
  if (target === "new") showNewForm();
  else if (target === "profile") await open(() => api.careerProfile(), (data) => profileSheet(data, loadList));
  else if (target) await open(async () => [await api.careerApplication(target), await api.careerProfile()], ([app, profile]) => applicationSheet(app, profile.items, loadList));
  else pane.append(emptyState({ title: "Asistente de empleo", text: "Pega una oferta, revisa los requisitos que propone el asistente y compáralos con tu perfil real. Empieza por completar tu perfil profesional.", action: h("button", { class: "button primary", type: "button", onclick: showNewForm }, "Nueva oferta") }));
}

// ---------------------------------------------------------------------------- candidatura

function applicationSheet(app, allItems, reloadList) {
  const sheet = h("div", { class: "writing-sheet factory-sheet career-sheet" });
  const itemTitle = Object.fromEntries(allItems.map((i) => [i.id, `${i.title}${i.organization ? ` (${i.organization})` : ""}`]));
  // Solo lo verificado puede ser evidencia (el servidor también lo impone).
  const items = allItems.filter((i) => !i.needs_verification);
  let reqs = app.offer.requirements.map(({ importance, category, text, origin }) => ({ importance, category, text, origin }));
  let extractedModel = null;

  // ----- Seguimiento -----
  const status = select({ id: "career-status" }, STATUS, app.status);
  const nextStep = h("input", { id: "career-next", maxlength: "300", value: app.next_step });
  const followUp = h("input", { id: "career-follow", type: "date", value: app.follow_up_on ?? "" });
  const applied = h("input", { id: "career-applied", type: "date", value: app.applied_on ?? "" });
  const notes = h("textarea", { id: "career-notes", rows: "3", maxlength: "10000" });
  notes.value = app.notes;
  async function saveTracking() {
    try {
      app = await api.updateCareerApplication(app.id, { status: status.value, next_step: nextStep.value, follow_up_on: followUp.value || null, applied_on: applied.value || null, notes: notes.value });
      toast("Seguimiento guardado.");
      await reloadList();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }
  async function remove() {
    const ok = await confirmDialog({ title: "¿Eliminar esta candidatura?", message: "Se borran la oferta, sus requisitos, los análisis y el historial.", confirmLabel: "Eliminar", danger: true });
    if (!ok) return;
    try {
      await api.deleteCareerApplication(app.id);
      toast("Candidatura eliminada.");
      navigate("/career");
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  // ----- Oferta -----
  const o = app.offer;
  const inputs = {
    company: h("input", { id: "career-company", maxlength: "200", value: o.company }),
    title: h("input", { id: "career-title", maxlength: "200", value: o.title }),
    location: h("input", { id: "career-location", maxlength: "200", value: o.location }),
    sector: h("input", { id: "career-sector", maxlength: "120", value: o.sector }),
    modality: select({ id: "career-modality" }, MODALITY, o.modality),
    contract_type: h("input", { id: "career-contract", maxlength: "80", value: o.contract_type }),
    workday: h("input", { id: "career-workday", maxlength: "80", value: o.workday }),
    salary_min: h("input", { id: "career-salary-min", inputmode: "decimal", value: euros(o.salary_min_cents) }),
    salary_max: h("input", { id: "career-salary-max", inputmode: "decimal", value: euros(o.salary_max_cents) }),
    vehicle: h("input", { id: "career-vehicle", type: "checkbox", checked: Boolean(o.requires_vehicle) }),
  };
  // La propuesta de la IA solo rellena campos VACÍOS: lo escrito por el usuario o leído de los
  // datos estructurados de la página (JobPosting) es más fiable y no se sustituye.
  function applyFields(fields) {
    const fill = (input, value) => { if (value != null && value !== "" && !input.value.trim()) input.value = value; };
    for (const key of ["company", "title", "location", "sector", "contract_type", "workday"]) fill(inputs[key], fields[key]);
    fill(inputs.modality, fields.modality);
    if (fields.salary_min_cents != null) fill(inputs.salary_min, euros(fields.salary_min_cents));
    if (fields.salary_max_cents != null) fill(inputs.salary_max, euros(fields.salary_max_cents));
    if (fields.requires_vehicle) inputs.vehicle.checked = true;
  }
  async function saveOffer() {
    const low = cents(inputs.salary_min.value);
    const high = cents(inputs.salary_max.value);
    if (Number.isNaN(low) || Number.isNaN(high)) return toast("Revisa el salario: importe anual en euros.", { error: true });
    try {
      app = await api.updateCareerApplication(app.id, { offer: {
        company: inputs.company.value, title: inputs.title.value, location: inputs.location.value, sector: inputs.sector.value,
        modality: inputs.modality.value || null, contract_type: inputs.contract_type.value, workday: inputs.workday.value,
        salary_min_cents: low, salary_max_cents: high, requires_vehicle: inputs.vehicle.checked ? true : null,
      } });
      toast("Oferta guardada.");
      await reloadList();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  // ----- Requisitos -----
  const reqList = h("ul", { class: "factory-reqs" });
  const suggestions = h("div", { class: "factory-suggestions", hidden: true });
  function renderReqs() {
    reqList.replaceChildren(...(reqs.length ? reqs.map((r, index) => h("li", {},
      h("span", { class: `factory-kind career-importance is-${r.importance}` }, `R${index + 1} · ${r.importance === "obligatorio" ? "Obligatorio" : "Valorable"}`),
      h("span", { class: "factory-req-text" }, r.text, h("small", { class: "hint" }, ` ${categoryLabel[r.category]}`)),
      h("button", { class: "icon-button", type: "button", "aria-label": `Quitar requisito: ${r.text}`, onclick: () => { reqs.splice(index, 1); renderReqs(); } }, icon("close", { size: 14 })))) : [h("li", { class: "hint" }, "Sin requisitos todavía.")]));
  }
  const newImportance = select({ "aria-label": "Importancia" }, [["obligatorio", "Obligatorio"], ["valorable", "Valorable"]]);
  const newCategory = select({ "aria-label": "Categoría" }, CATEGORIES);
  const newText = h("input", { id: "career-req-text", maxlength: "500", "aria-label": "Nuevo requisito", placeholder: "Nuevo requisito" });
  function addReq(event) {
    event.preventDefault();
    if (!newText.value.trim()) return;
    reqs.push({ importance: newImportance.value, category: newCategory.value, text: newText.value.trim(), origin: "usuario" });
    newText.value = "";
    renderReqs();
  }
  async function saveReqs() {
    try {
      app = await api.saveCareerRequirements(app.id, { items: reqs, extracted_model: extractedModel });
      toast("Requisitos guardados. Ya puedes analizar el encaje.");
      renderMatchIntro();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }
  async function extract() {
    suggestions.hidden = false;
    const waiting = aiProgress("Analizando oferta...");
    suggestions.replaceChildren(waiting.element);
    let result;
    try {
      result = await withCloudConsent((allow) => api.extractCareerOffer(app.id, { allow_cloud: allow }));
    } catch (error) {
      return suggestions.replaceChildren(aiErrorState(error, { onRetry: extract }));
    } finally {
      waiting.stop();
    }
    if (result.refused) return suggestions.replaceChildren(h("p", { class: "message-note" }, "El asistente no ha respondido a esta petición."));
    const fieldNames = { company: "Empresa", title: "Puesto", location: "Ubicación", sector: "Sector", modality: "Modalidad", contract_type: "Contrato", workday: "Jornada", salary_min_cents: "Salario mínimo", salary_max_cents: "Salario máximo", requires_vehicle: "Pide vehículo" };
    const shown = (key, value) => (key.endsWith("_cents") ? `${euros(value)} €` : key === "modality" ? Object.fromEntries(MODALITY)[value] : value === true ? "Sí" : value);
    const fieldCheck = h("input", { type: "checkbox", checked: true });
    const checks = result.requirements.map(() => h("input", { type: "checkbox", checked: true }));
    const notes = [
      `Propuesta del asistente (${result.model_used ?? "modelo"})`,
      result.ignored_lines ? `${result.ignored_lines} líneas descartadas por formato` : null,
      result.input_truncated ? "la oferta era más larga de lo que cabe y solo se leyó el principio" : null,
      result.truncated ? "la respuesta se cortó" : null,
    ].filter(Boolean).join("; ");
    const fieldEntries = Object.entries(result.fields);
    suggestions.replaceChildren(
      h("p", { class: "hint" }, `${notes}. Revisa antes de añadir: los datos solo rellenan campos vacíos.`),
      fieldEntries.length ? h("label", { class: "factory-check" }, fieldCheck, h("span", {}, fieldEntries.map(([k, v]) => `${fieldNames[k]}: ${shown(k, v)}`).join(" · "))) : null,
      result.requirements.length
        ? h("ul", { class: "factory-suggestion-list" }, result.requirements.map((r, i) => h("li", {}, h("label", {}, checks[i], h("span", {}, `${r.importance === "obligatorio" ? "Obligatorio" : "Valorable"} · ${categoryLabel[r.category]}: ${r.text}`)))))
        : h("p", { class: "hint" }, "No ha devuelto requisitos aprovechables. Añádelos a mano o prueba de nuevo."),
      h("div", { class: "factory-actions" },
        h("button", { class: "button primary small", type: "button", onclick: () => {
          if (fieldCheck.checked) applyFields(result.fields);
          reqs.push(...result.requirements.filter((_, i) => checks[i].checked));
          extractedModel = result.model_used;
          renderReqs();
          suggestions.hidden = true;
          toast("Añadido. Revisa y pulsa «Guardar oferta» y «Guardar requisitos».");
        } }, "Añadir seleccionados"),
        h("button", { class: "button secondary small", type: "button", onclick: () => { suggestions.hidden = true; } }, "Descartar")));
  }

  // ----- Encaje -----
  const matchBox = h("div", { class: "career-match" });
  const progress = h("p", { class: "hint", role: "status" });
  function renderMatchIntro() {
    if (!items.length) {
      return matchBox.replaceChildren(h("p", { class: "hint" }, "Tu perfil no tiene elementos verificados: sin ellos no hay nada que demuestre los requisitos. ", h("a", { href: "#/career/profile" }, "Completa el perfil profesional"), "."));
    }
    if (!app.offer.requirements.length) return matchBox.replaceChildren(h("p", { class: "hint" }, "Guarda primero los requisitos de la oferta."));
    matchBox.replaceChildren(app.match ? matchResult(app.match, itemTitle) : h("p", { class: "hint" }, "Sin análisis guardado."));
  }
  async function analyse(button) {
    // Los veredictos son de ESTOS requisitos: si se guardan otros mientras tanto, el servidor
    // rechaza el análisis por la huella (`requirements_revision`).
    const saved = app.offer.requirements;
    const revision = app.offer.requirements_revision;
    if (!saved.length) return toast("Guarda primero los requisitos de la oferta.", { error: true });
    button.disabled = true;
    const verdicts = new Map();
    let model = null;
    let ignored = 0;
    try {
      for (let start = 0; start < saved.length; start += BATCH) {
        const batch = saved.slice(start, start + BATCH);
        progress.textContent = `Analizando requisitos ${start + 1}-${start + batch.length} de ${saved.length}...`;
        const result = await withCloudConsent((allow) => api.suggestCareerMatch(app.id, { positions: batch.map((r) => r.position), allow_cloud: allow }));
        if (result.refused) throw new Error("El asistente no ha respondido a esta petición.");
        model = result.model_used ?? model;
        ignored += result.ignored_lines;
        for (const v of result.verdicts) verdicts.set(v.position, v);
      }
    } catch (error) {
      progress.textContent = "";
      button.disabled = false;
      return matchBox.replaceChildren(aiErrorState(error, { onRetry: () => analyse(button) }));
    }
    button.disabled = false;
    progress.textContent = `Propuesta del asistente${model ? ` (${model})` : ""}${ignored ? `, ${ignored} líneas descartadas` : ""}. Revisa cada veredicto y guarda.`;
    matchBox.replaceChildren(verdictEditor(saved, revision, verdicts, model));
  }
  function verdictEditor(saved, revision, verdicts, model) {
    const rows = saved.map((r) => {
      const v = verdicts.get(r.position) ?? { verdict: "sin_datos", evidence: [], note: "" };
      const verdict = select({ "aria-label": `Veredicto de R${r.position}` }, VERDICTS, v.verdict);
      const evidence = h("select", { multiple: true, size: String(Math.min(4, Math.max(2, items.length))), "aria-label": `Evidencias del perfil para R${r.position}` },
        items.map((i) => h("option", { value: String(i.id), selected: v.evidence.includes(i.id) }, `${kindLabel[i.kind]}: ${itemTitle[i.id]}`)));
      const note = h("input", { maxlength: "300", value: v.note, "aria-label": `Nota de R${r.position}` });
      return { r, verdict, evidence, note };
    });
    async function save() {
      const body = rows.map(({ r, verdict, evidence, note }) => ({ position: r.position, verdict: verdict.value, evidence: [...evidence.selectedOptions].map((o) => Number(o.value)), note: note.value }));
      try {
        app = await api.saveCareerMatch(app.id, { verdicts: body, model, requirements_revision: revision });
        toast("Análisis guardado.");
        status.value = app.status;
        renderMatchIntro();
        progress.textContent = "";
        await reloadList();
      } catch (error) {
        toast(error.message, { error: true });
      }
    }
    return h("div", { class: "career-verdicts stack" },
      h("table", { class: "factory-items career-verdict-table" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Requisito"), h("th", { scope: "col" }, "Veredicto"), h("th", { scope: "col" }, "Evidencias del perfil"), h("th", { scope: "col" }, "Nota"))),
        h("tbody", {}, rows.map(({ r, verdict, evidence, note }) => h("tr", {},
          h("td", {}, h("strong", {}, `R${r.position} `), r.text, h("small", { class: "hint" }, ` ${r.importance}`)),
          h("td", {}, verdict), h("td", {}, evidence), h("td", {}, note))))),
      h("p", { class: "hint" }, "«Cumple» y «Parcial» necesitan al menos una evidencia de tu perfil (Ctrl o Cmd para elegir varias)."),
      h("div", { class: "factory-actions" }, h("button", { class: "button primary small", type: "button", onclick: save }, "Guardar análisis")));
  }

  renderReqs();
  renderMatchIntro();
  const auto = takeCareerAutoExtract(app.id);
  if (auto) {
    const source = auto.method === "jobposting" ? "con los datos estructurados que publica la página" : "con el texto visible de la página";
    toast(`Oferta leída ${source}${auto.truncated ? " (era muy larga: se guardó el principio)" : ""}. El asistente propone ahora los requisitos.`);
    // Tras pintar la ficha: lanza la propuesta y lleva la vista a ella.
    setTimeout(() => { extract(); suggestions.scrollIntoView?.({ block: "center" }); }, 0);
  }
  const analyseButton = h("button", { class: "button secondary small", type: "button" }, "Analizar encaje con IA");
  analyseButton.addEventListener("click", () => analyse(analyseButton));
  const original = h("pre", { class: "career-offer-text" }, o.raw_text);
  sheet.append(
    h("section", { class: "factory-section" },
      h("h2", {}, o.title || "Oferta sin título"),
      h("div", { class: "factory-grid" }, field("Estado", status), field("Próximo paso", nextStep), field("Seguimiento", followUp), field("Fecha de candidatura", applied)),
      field("Notas", notes),
      h("div", { class: "factory-actions" },
        h("button", { class: "button primary small", type: "button", onclick: saveTracking }, "Guardar seguimiento"),
        h("button", { class: "button danger small", type: "button", onclick: remove }, "Eliminar candidatura"))),
    h("section", { class: "factory-section" },
      h("h2", {}, "Oferta"),
      h("details", { class: "career-original" }, h("summary", {}, "Texto original"), original, o.url ? h("p", { class: "hint" }, h("a", { href: o.url, target: "_blank", rel: "noopener noreferrer" }, "Abrir el enlace de la oferta")) : null),
      h("div", { class: "factory-grid" },
        field("Empresa", inputs.company), field("Puesto", inputs.title), field("Ubicación", inputs.location), field("Sector", inputs.sector),
        field("Modalidad", inputs.modality), field("Contrato", inputs.contract_type), field("Jornada", inputs.workday),
        field("Salario mínimo (€/año)", inputs.salary_min), field("Salario máximo (€/año)", inputs.salary_max)),
      h("label", { class: "factory-check" }, inputs.vehicle, h("span", {}, "Exige vehículo propio")),
      h("div", { class: "factory-actions" },
        h("button", { class: "button secondary small", type: "button", onclick: extract }, "Extraer con IA"),
        h("button", { class: "button primary small", type: "button", onclick: saveOffer }, "Guardar oferta"))),
    h("section", { class: "factory-section" },
      h("h2", {}, "Requisitos"),
      reqList,
      h("form", { class: "factory-add", onsubmit: addReq }, newImportance, newCategory, newText, h("button", { class: "button secondary small", type: "submit" }, "Añadir")),
      h("div", { class: "factory-actions" }, h("button", { class: "button primary small", type: "button", onclick: saveReqs }, "Guardar requisitos")),
      suggestions),
    h("section", { class: "factory-section" },
      h("h2", {}, "Encaje con tu perfil"),
      h("p", { class: "hint" }, "La puntuación es una estimación del sistema calculada con tus veredictos revisados, no una medida exacta."),
      h("div", { class: "factory-actions" }, analyseButton),
      progress,
      matchBox),
  );
  return sheet;
}

function matchResult(m, itemTitle) {
  const tone = m.overall >= 70 ? "ok" : m.overall >= 40 ? "warn" : "bad";
  const list = (title, entries, empty) => h("div", { class: "career-list" }, h("h3", {}, title),
    entries.length
      ? h("ul", {}, entries.map((e) => h("li", {}, h("strong", {}, `R${e.position} `), e.text,
        e.evidence.length ? h("small", { class: "hint" }, ` — ${e.evidence.map((id) => itemTitle[id] ?? `elemento ${id} (ya no está en el perfil)`).join("; ")}`) : null,
        e.note ? h("small", { class: "hint" }, ` — ${e.note}`) : null)))
      : h("p", { class: "hint" }, empty));
  return h("div", { class: "career-result stack" },
    h("p", { class: "career-score" },
      h("span", { class: `badge ${tone}` }, `${m.overall} %`), " ", h("strong", {}, m.tier_label), ` · ${RECOMMENDATION[m.recommendation]}`),
    h("ul", { class: "career-reasons" }, m.reasons.map((r) => h("li", {}, r))),
    h("table", { class: "factory-budget-table career-breakdown" },
      h("caption", { class: "visually-hidden" }, "Desglose de la puntuación"),
      h("tbody", {}, BLOCKS.filter(([key]) => m.breakdown[key] != null).map(([key, label]) => h("tr", {}, h("th", { scope: "row" }, label), h("td", {}, `${m.breakdown[key]} %`))))),
    h("ul", { class: "career-conditions" }, m.conditions.map((c) => h("li", {}, h("span", { class: `badge ${c.result === "ok" ? "ok" : c.result === "fail" ? "bad" : c.result === "warn" ? "warn" : ""}` }, { ok: "Sí", fail: "No", warn: "Ojo", unknown: "?" }[c.result]), ` ${CRITERION[c.criterion] ?? c.criterion}: ${c.detail}`))),
    list("Fortalezas", m.strengths, "Ninguna acreditada."),
    list("Experiencia transferible", m.transferable, "Ninguna."),
    list("Carencias", m.gaps, "Ninguna."),
    list("Riesgos de descarte", m.risks, "Ningún obligatorio sin acreditar."),
    h("p", { class: "hint" }, `Algoritmo v${m.algorithm_version}${m.model ? `, veredictos propuestos por ${m.model}` : ""}, revisados por ti.`));
}

// ---------------------------------------------------------------------------- perfil

function profileSheet(data, reloadList) {
  const sheet = h("div", { class: "writing-sheet factory-sheet career-profile" });
  let { profile, items } = data;
  const text = (id, key, max, attrs = {}) => h("input", { id, maxlength: String(max), value: profile[key] ?? "", ...attrs });
  const listArea = (id, key) => { const t = h("textarea", { id, rows: "3" }); t.value = (profile[key] ?? []).join("\n"); return t; };
  const tri = (id, value) => select({ id }, [["", "Sin indicar"], ["yes", "Sí"], ["no", "No"]], value == null ? "" : value ? "yes" : "no");
  const f = {
    full_name: text("career-name", "full_name", 120, { autocomplete: "name" }),
    headline: text("career-headline", "headline", 160),
    location: text("career-home", "location", 120),
    phone: text("career-phone", "phone", 40, { type: "tel", autocomplete: "tel" }),
    email: text("career-email", "email", 254, { type: "email", autocomplete: "email" }),
    workday: text("career-workday-pref", "workday", 80),
    availability: text("career-availability", "availability", 120),
    summary: h("textarea", { id: "career-summary", rows: "4", maxlength: "3000" }),
    links: listArea("career-links", "links"),
    desired_roles: listArea("career-roles", "desired_roles"),
    sectors: listArea("career-sectors", "sectors"),
    contract_types: listArea("career-contracts", "contract_types"),
    accepts_remote: h("input", { type: "checkbox", checked: profile.accepts_remote }),
    accepts_hybrid: h("input", { type: "checkbox", checked: profile.accepts_hybrid }),
    accepts_onsite: h("input", { type: "checkbox", checked: profile.accepts_onsite }),
    has_driving_licence: tri("career-licence", profile.has_driving_licence),
    has_vehicle: tri("career-vehicle-own", profile.has_vehicle),
    min_salary: h("input", { id: "career-min-salary", inputmode: "decimal", value: euros(profile.min_salary_cents) }),
    max_distance: h("input", { id: "career-distance", type: "number", min: "0", max: "20000", value: profile.max_distance_km ?? "" }),
  };
  f.summary.value = profile.summary;
  async function saveProfile() {
    const salary = cents(f.min_salary.value);
    if (Number.isNaN(salary)) return toast("Revisa el salario mínimo: importe anual en euros.", { error: true });
    const triValue = (s) => (s.value === "" ? null : s.value === "yes");
    try {
      ({ profile, items } = await api.saveCareerProfile({
        full_name: f.full_name.value, headline: f.headline.value, location: f.location.value, phone: f.phone.value, email: f.email.value,
        workday: f.workday.value, availability: f.availability.value, summary: f.summary.value,
        links: lines(f.links.value), desired_roles: lines(f.desired_roles.value), sectors: lines(f.sectors.value), contract_types: lines(f.contract_types.value),
        accepts_remote: f.accepts_remote.checked, accepts_hybrid: f.accepts_hybrid.checked, accepts_onsite: f.accepts_onsite.checked,
        has_driving_licence: triValue(f.has_driving_licence), has_vehicle: triValue(f.has_vehicle),
        min_salary_cents: salary, max_distance_km: f.max_distance.value === "" ? null : Number(f.max_distance.value),
      }));
      toast("Perfil guardado.");
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  // ----- Elementos -----
  const groups = h("div", { class: "career-groups stack" });
  const editor = h("div", { class: "career-item-editor" });
  function renderItems() {
    groups.replaceChildren(...KINDS.map(([kind, label]) => {
      const own = items.filter((i) => i.kind === kind);
      return h("div", { class: "career-group" },
        h("h3", {}, `${label} (${own.length})`),
        own.length ? h("ul", { class: "factory-reqs" }, own.map((i) => h("li", {},
          h("span", { class: "factory-req-text" }, i.needs_verification ? h("span", { class: "badge warn" }, "Pendiente de verificar") : null, i.needs_verification ? " " : null, h("strong", {}, i.title), describeItem(i)),
          h("button", { class: "button secondary small", type: "button", onclick: () => showEditor(kind, i) }, "Editar"),
          h("button", { class: "icon-button", type: "button", "aria-label": `Eliminar ${i.title}`, onclick: () => removeItem(i) }, icon("close", { size: 14 })))))
          : h("p", { class: "hint" }, "Nada todavía."),
        h("button", { class: "button secondary small", type: "button", onclick: () => showEditor(kind, null) }, `Añadir ${label.toLowerCase()}`));
    }));
  }
  async function removeItem(item) {
    const ok = await confirmDialog({ title: `¿Eliminar «${item.title}»?`, message: "Los análisis ya guardados que lo citan lo mostrarán como «ya no está en el perfil».", confirmLabel: "Eliminar", danger: true });
    if (!ok) return;
    try {
      await api.deleteCareerItem(item.id);
      items = items.filter((i) => i.id !== item.id);
      renderItems();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }
  function showEditor(kind, item) {
    const v = item ?? {};
    const title = h("input", { id: "career-item-title", maxlength: "200", required: true, value: v.title ?? "" });
    const org = h("input", { id: "career-item-org", maxlength: "200", value: v.organization ?? "" });
    const start = h("input", { id: "career-item-start", type: "month", value: v.start_month ?? "" });
    const end = h("input", { id: "career-item-end", type: "month", value: v.end_month ?? "" });
    const statusField = STATUS_OPTIONS[kind] ? select({ id: "career-item-status" }, STATUS_OPTIONS[kind], v.status) : null;
    const levelField = LEVEL_OPTIONS[kind] ? select({ id: "career-item-level" }, LEVEL_OPTIONS[kind], v.level) : null;
    const category = h("input", { id: "career-item-category", maxlength: "60", value: v.category ?? "", placeholder: "Atención al cliente, Administración, Desarrollo..." });
    const description = h("textarea", { id: "career-item-desc", rows: "4", maxlength: "4000" });
    description.value = v.description ?? "";
    const detailKey = kind === "project" ? "tecnologias" : kind === "experience" ? "logros" : null;
    const detail = detailKey ? h("textarea", { id: "career-item-detail", rows: "3" }) : null;
    if (detail) detail.value = (v.details?.[detailKey] ?? []).join("\n");
    const pending = h("input", { id: "career-item-pending", type: "checkbox", checked: Boolean(v.needs_verification) });
    const orgLabel = { experience: "Empresa", education: "Centro", certification: "Emisor", project: "Enlace o repositorio" }[kind];
    async function onSubmit(event) {
      event.preventDefault();
      const body = {
        title: title.value, organization: org.value, start_month: start.value || null, end_month: end.value || null,
        status: statusField?.value || null, level: levelField?.value || null, category: category.value, description: description.value,
        needs_verification: pending.checked,
      };
      if (detail) body.details = { ...(v.details ?? {}), [detailKey]: lines(detail.value) };
      try {
        const saved = item ? await api.updateCareerItem(item.id, body) : await api.createCareerItem({ kind, ...body });
        items = item ? items.map((i) => (i.id === saved.id ? saved : i)) : [...items, saved];
        editor.replaceChildren();
        renderItems();
        toast(item ? "Elemento actualizado." : "Elemento añadido.");
      } catch (error) {
        toast(error.message, { error: true });
      }
    }
    const dated = ["experience", "education", "certification", "project"].includes(kind);
    editor.replaceChildren(h("form", { class: "factory-suggestions career-item-form stack", onsubmit: onSubmit },
      h("h3", {}, `${item ? "Editar" : "Añadir"}: ${kindLabel[kind]}`),
      h("div", { class: "factory-grid" },
        field(kind === "experience" ? "Puesto" : kind === "language" ? "Idioma" : "Nombre", title),
        orgLabel ? field(orgLabel, org) : null,
        dated ? field("Desde", start) : null,
        dated ? field("Hasta", end, kind === "experience" ? "Vacío si sigue" : null) : null,
        statusField ? field("Estado", statusField) : null,
        levelField ? field("Nivel", levelField) : null,
        kind === "skill" ? field("Categoría", category) : null),
      field(kind === "skill" || kind === "language" ? "Evidencia (dónde lo has usado o cómo lo acreditas)" : "Descripción y responsabilidades", description),
      detail ? field(kind === "project" ? "Tecnologías (una por línea)" : "Logros con evidencia (uno por línea)", detail) : null,
      h("label", { class: "factory-check" }, pending, h("span", {}, "Pendiente de verificar: se guarda, pero no se usa como evidencia ni en documentos hasta que lo confirmes")),
      h("div", { class: "factory-actions" },
        h("button", { class: "button primary small", type: "submit" }, "Guardar"),
        h("button", { class: "button secondary small", type: "button", onclick: () => editor.replaceChildren() }, "Cancelar"))));
    title.focus();
  }

  async function exportAll() {
    try {
      const data = await api.careerExport();
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const link = h("a", { href: url, download: "nexaro-empleo.json" });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }
  // Campo nativo oculto (hidden: fuera del orden de foco); lo abre un botón real accesible.
  const importInput = h("input", { id: "career-import", type: "file", accept: "application/json,.json", hidden: true, "aria-label": "Archivo de perfil (JSON)" });
  importInput.addEventListener("change", async () => {
    const file = importInput.files?.[0];
    importInput.value = "";
    if (!file) return;
    if (file.size > 2_000_000) return toast("El archivo es demasiado grande (máximo 2 MB).", { error: true });
    let body;
    try {
      body = JSON.parse(await file.text());
    } catch {
      return toast("El archivo no es un JSON válido.", { error: true });
    }
    try {
      const result = await api.importCareerProfile(body);
      ({ profile, items } = result);
      toast(`Importado: ${result.created} nuevos, ${result.skipped} ya existían${result.pending ? `, ${result.pending} pendientes de verificar` : ""}.`);
      sheet.replaceWith(profileSheet({ profile, items }, reloadList));
    } catch (error) {
      toast(error.message, { error: true });
    }
  });
  const documentLine = h("p", { class: "hint", role: "status" });
  const renderDocumentLine = () => documentLine.replaceChildren(profile.context_document_id
    ? h("a", { href: `#/writing/${encodeURIComponent(profile.context_document_id)}` }, "Abrir el contexto profesional en Writing")
    : "Todavía no has generado el documento de contexto.");
  async function makeDocument() {
    try {
      const result = await api.careerContextDocument();
      profile = { ...profile, context_document_id: result.document_id };
      renderDocumentLine();
      toast(result.created ? "Contexto profesional creado en Writing." : `Contexto profesional actualizado (versión ${result.version}).`);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }
  async function deleteAll() {
    const ok = await confirmDialog({ title: "¿Eliminar todo el perfil y las candidaturas?", message: "Se borran el perfil, sus elementos, las ofertas, los requisitos y los análisis. No se puede deshacer. Exporta antes si quieres conservar una copia.", confirmLabel: "Eliminar todo", danger: true });
    if (!ok) return;
    try {
      await api.deleteCareerData();
      toast("Datos de empleo eliminados.");
      await reloadList();
      ({ profile, items } = await api.careerProfile());
      sheet.replaceWith(profileSheet({ profile, items }, reloadList));
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  renderItems();
  renderDocumentLine();
  const pendingCount = items.filter((i) => i.needs_verification).length;
  sheet.append(
    h("section", { class: "factory-section" },
      h("h2", {}, "Perfil profesional"),
      h("p", { class: "hint" }, "Es la única fuente de hechos del análisis: el asistente no da por cumplido nada que no esté aquí. Los datos de contacto son opcionales."),
      h("div", { class: "factory-grid" },
        field("Nombre", f.full_name), field("Titular", f.headline), field("Ubicación", f.location), field("Teléfono", f.phone), field("Email", f.email)),
      field("Resumen profesional", f.summary),
      field("Enlaces (uno por línea)", f.links)),
    h("section", { class: "factory-section" },
      h("h2", {}, "Preferencias"),
      h("div", { class: "factory-grid" },
        field("Puestos deseados (uno por línea)", f.desired_roles), field("Sectores", f.sectors), field("Tipos de contrato", f.contract_types)),
      h("fieldset", { class: "career-modalities" }, h("legend", {}, "Modalidades que aceptas"),
        h("label", { class: "factory-check" }, f.accepts_remote, "Teletrabajo"),
        h("label", { class: "factory-check" }, f.accepts_hybrid, "Híbrido"),
        h("label", { class: "factory-check" }, f.accepts_onsite, "Presencial")),
      h("div", { class: "factory-grid" },
        field("Salario mínimo (€ brutos/año)", f.min_salary), field("Distancia máxima (km)", f.max_distance),
        field("Jornada", f.workday), field("Disponibilidad", f.availability),
        field("Carnet de conducir", f.has_driving_licence), field("Vehículo propio", f.has_vehicle)),
      h("div", { class: "factory-actions" }, h("button", { class: "button primary small", type: "button", onclick: saveProfile }, "Guardar perfil"))),
    h("section", { class: "factory-section" },
      h("h2", {}, "Experiencia, formación y competencias"),
      h("p", { class: "hint" }, "Cada elemento verificado puede citarse como evidencia. No subas niveles: «básico» no demuestra un requisito avanzado."),
      pendingCount ? h("p", { class: "hint" }, `${pendingCount} elemento(s) pendientes de verificar: no se usan hasta que los confirmes.`) : null,
      editor,
      groups),
    h("section", { class: "factory-section" },
      h("h2", {}, "Contexto profesional"),
      h("p", { class: "hint" }, "Documento en Writing generado con tu perfil, sin IA, con reglas de uso para asistentes y CV. Lo pendiente de verificar va aparte. Vuelve a generarlo cuando cambies el perfil: Writing guarda las versiones."),
      documentLine,
      h("div", { class: "factory-actions" }, h("button", { class: "button primary small", type: "button", onclick: makeDocument }, "Generar o actualizar en Writing"))),
    h("section", { class: "factory-section" },
      h("h2", {}, "Tus datos"),
      h("p", { class: "hint" }, "Importar acepta un perfil de NEXARO o una exportación (JSON). No duplica elementos ni cambia los que ya tienes. Las ofertas y candidaturas no se importan."),
      importInput,
      h("div", { class: "factory-actions" },
        h("button", { class: "button secondary small", type: "button", onclick: () => importInput.click() }, "Importar perfil (JSON)"),
        h("button", { class: "button secondary small", type: "button", onclick: exportAll }, "Exportar (JSON)"),
        h("button", { class: "button danger small", type: "button", onclick: deleteAll }, "Eliminar todo"))),
  );
  return sheet;
}

function describeItem(i) {
  const parts = [
    i.organization,
    i.start_month || i.end_month ? `${i.start_month ?? "?"} → ${i.end_month ?? "actualidad"}` : null,
    i.level ? (LEVEL_OPTIONS[i.kind] ? Object.fromEntries(LEVEL_OPTIONS[i.kind])[i.level] : i.level) : null,
    i.status ? Object.fromEntries(STATUS_OPTIONS[i.kind] ?? [])[i.status] : null,
  ].filter(Boolean);
  return parts.length ? h("small", { class: "hint" }, ` — ${parts.join(" · ")}`) : null;
}
