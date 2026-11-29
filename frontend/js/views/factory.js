// Fábrica de software, fase 1 (ADR-0036): encargos de clientes. A la izquierda los encargos; a la
// derecha el encargo abierto: brief, requisitos, desglose con horas, presupuesto y propuesta.
// La IA solo PROPONE requisitos y tareas: el usuario elige qué añadir y guarda. El presupuesto lo
// calcula el servidor; aquí solo se muestra.
import { api } from "../api.js";
import { confirmDialog } from "../components/dialog.js";
import { icon } from "../components/icons.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { toast } from "../components/toast.js";
import { clear, h } from "../dom.js";
import { navigate } from "../router.js";
import { rememberedTemperature } from "../state.js";

const STATUS = [
  ["brief", "Brief"],
  ["requisitos", "Requisitos"],
  ["presupuesto", "Presupuesto"],
  ["propuesta", "Propuesta enviada"],
  ["en_curso", "En curso"],
  ["entregado", "Entregado"],
  ["cancelado", "Cancelado"],
];
const KINDS = [["funcional", "Funcional"], ["no_funcional", "Calidad"], ["supuesto", "Supuesto"], ["pregunta", "Pregunta al cliente"]];
const kindLabel = Object.fromEntries(KINDS);
const statusLabel = Object.fromEntries(STATUS);

const euros = (cents) => (cents / 100).toLocaleString("es-ES", { style: "currency", currency: "EUR" });
const hoursText = (value) => value.toLocaleString("es-ES", { maximumFractionDigits: 2 });
// «45», «45,5» o «45.50» → céntimos. null si no es un importe válido (vacío no es 0).
function toCents(text) {
  const trimmed = String(text).trim();
  if (trimmed === "") return null;
  const value = Number(trimmed.replace(",", "."));
  return Number.isFinite(value) && value >= 0 ? Math.round(value * 100) : null;
}

export async function factoryView({ container, params, shell }) {
  shell.setTitle("Fábrica");
  const engagementId = params[0] ?? null;
  const layout = h("div", { class: "writing factory" });
  const list = h("nav", { class: "writing-list", "aria-label": "Encargos" });
  const pane = h("div", { class: "writing-pane" });
  layout.append(list, pane);
  container.append(layout);

  async function loadList() {
    clear(list).append(h("button", { class: "button primary writing-new", type: "button", onclick: showNewForm }, icon("plus", { size: 16 }), "Nuevo encargo"));
    try {
      const { engagements } = await api.engagements();
      if (!engagements.length) return list.append(h("p", { class: "hint" }, "Aún no hay encargos."));
      list.append(h("ul", {}, engagements.map((e) => h("li", {}, h("a", {
        href: `#/factory/${encodeURIComponent(e.id)}`,
        class: `writing-link${e.id === engagementId ? " active" : ""}`,
        "aria-current": e.id === engagementId ? "page" : null,
      }, h("strong", {}, e.title), h("small", {}, `${e.client_name}, ${statusLabel[e.status]}, ${hoursText(e.hours)} h`))))));
    } catch (error) {
      list.append(h("p", { class: "hint" }, error.message));
    }
  }

  // Cada cambio del panel invalida las respuestas pendientes: un detalle que llega tarde no
  // sustituye al formulario de un encargo nuevo que ya se está escribiendo.
  let paneGeneration = 0;

  function showNewForm() {
    paneGeneration += 1;
    const client = h("input", { id: "factory-client", maxlength: "120", required: true, autocomplete: "organization" });
    const title = h("input", { id: "factory-title", maxlength: "160", required: true });
    const brief = h("textarea", { id: "factory-brief", rows: "8", maxlength: "20000", placeholder: "Qué necesita el cliente, para quién, plazos, lo que ya tiene..." });
    const withProject = h("input", { id: "factory-project", type: "checkbox", checked: true });
    const submit = h("button", { class: "button primary", type: "submit" }, "Crear encargo");
    async function onSubmit(event) {
      event.preventDefault();
      submit.disabled = true;
      try {
        const created = await api.createEngagement({ client_name: client.value, title: title.value, brief: brief.value, create_project: withProject.checked });
        navigate(`/factory/${encodeURIComponent(created.id)}`);
      } catch (error) {
        toast(error.message, { error: true });
        submit.disabled = false;
      }
    }
    clear(pane).append(h("form", { class: "writing-sheet factory-form stack", onsubmit: onSubmit },
      h("h2", {}, "Nuevo encargo"),
      h("label", { class: "field" }, h("span", {}, "Cliente"), client),
      h("label", { class: "field" }, h("span", {}, "Encargo"), title),
      h("label", { class: "field" }, h("span", {}, "Brief"), brief),
      h("label", { class: "factory-check" }, withProject, h("span", {}, "Crear un proyecto para sus conversaciones, documentos y archivos")),
      h("div", { class: "factory-actions" }, submit),
    ));
    client.focus();
  }

  async function openEngagement() {
    const generation = ++paneGeneration;
    pane.append(loadingState());
    let engagement;
    try {
      engagement = await api.engagement(engagementId);
    } catch (error) {
      if (generation === paneGeneration) clear(pane).append(errorState(error.message));
      return;
    }
    if (generation === paneGeneration) clear(pane).append(detail(engagement));
  }

  function detail(e) {
    let reqs = e.requirements.map(({ kind, text, origin }) => ({ kind, text, origin }));
    let items = e.work_items.map(({ phase, description, hours, origin }) => ({ phase, description, hours, origin }));
    const sheet = h("div", { class: "writing-sheet factory-sheet" });

    // ----- Datos del encargo -----
    const client = h("input", { id: "factory-client", value: e.client_name, maxlength: "120" });
    const title = h("input", { id: "factory-title", value: e.title, maxlength: "160" });
    const status = h("select", { id: "factory-status" }, STATUS.map(([value, label]) => h("option", { value, selected: value === e.status }, label)));
    const brief = h("textarea", { id: "factory-brief", rows: "8", maxlength: "20000" });
    brief.value = e.brief;
    async function saveHeader() {
      try {
        e = await api.updateEngagement(e.id, { client_name: client.value, title: title.value, status: status.value, brief: brief.value });
        toast("Encargo guardado.");
        await loadList();
      } catch (error) {
        toast(error.message, { error: true });
      }
    }
    async function remove() {
      const ok = await confirmDialog({ title: `¿Eliminar «${e.title}»?`, message: "Se borran el encargo, sus requisitos y su desglose. El proyecto y la propuesta en Writing se conservan.", confirmLabel: "Eliminar", danger: true });
      if (!ok) return;
      try {
        await api.deleteEngagement(e.id);
        toast("Encargo eliminado.");
        navigate("/factory");
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    // ----- Requisitos -----
    const reqList = h("ul", { class: "factory-reqs" });
    const reqSuggestions = h("div", { class: "factory-suggestions", hidden: true });
    function renderReqs() {
      reqList.replaceChildren(...(reqs.length ? reqs.map((r, index) => h("li", {},
        h("span", { class: `factory-kind is-${r.kind}` }, kindLabel[r.kind]),
        h("span", { class: "factory-req-text" }, r.text),
        h("button", { class: "icon-button", type: "button", "aria-label": `Quitar requisito: ${r.text}`, onclick: () => { reqs.splice(index, 1); renderReqs(); } }, icon("close", { size: 14 })))) : [h("li", { class: "hint" }, "Sin requisitos todavía.")]));
    }
    const newKind = h("select", { id: "factory-req-kind", "aria-label": "Tipo de requisito" }, KINDS.map(([value, label]) => h("option", { value }, label)));
    const newText = h("input", { id: "factory-req-text", maxlength: "1000", "aria-label": "Nuevo requisito", placeholder: "Nuevo requisito" });
    function addReq(event) {
      event.preventDefault();
      if (!newText.value.trim()) return;
      reqs.push({ kind: newKind.value, text: newText.value.trim(), origin: "usuario" });
      newText.value = "";
      renderReqs();
    }
    async function saveReqs() {
      try {
        e = await api.saveRequirements(e.id, reqs);
        toast("Requisitos guardados.");
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    // Propuestas de la IA: casillas para elegir qué añadir. Nada se guarda hasta pulsar Guardar.
    function suggestionsBox(box, result, describe, onAdd) {
      if (result.refused) return box.replaceChildren(h("p", { class: "message-note" }, "El asistente no ha respondido a esta petición."));
      if (!result.items.length) return box.replaceChildren(h("p", { class: "hint" }, "El modelo no ha devuelto nada aprovechable. Prueba de nuevo o completa el brief."));
      const checks = result.items.map((item) => h("input", { type: "checkbox", checked: true }));
      box.replaceChildren(
        h("p", { class: "hint" }, `Propuesta del asistente (${result.model_used})${result.ignored_lines ? `: ${result.ignored_lines} líneas descartadas por formato` : ""}. Revisa antes de añadir.`),
        h("ul", { class: "factory-suggestion-list" }, result.items.map((item, index) => h("li", {}, h("label", {}, checks[index], h("span", {}, describe(item)))))),
        h("div", { class: "factory-actions" },
          h("button", { class: "button primary small", type: "button", onclick: () => { onAdd(result.items.filter((_, i) => checks[i].checked)); box.hidden = true; } }, "Añadir seleccionados"),
          h("button", { class: "button secondary small", type: "button", onclick: () => { box.hidden = true; } }, "Descartar")),
      );
    }
    async function suggest(box, call, describe, onAdd) {
      box.hidden = false;
      box.replaceChildren(loadingState("El asistente está preparando una propuesta..."));
      try {
        suggestionsBox(box, await call(e.id, { temperature: rememberedTemperature() }), describe, onAdd);
      } catch (error) {
        box.replaceChildren(errorState(error.message));
      }
    }

    // ----- Desglose -----
    const itemsBody = h("tbody");
    const workSuggestions = h("div", { class: "factory-suggestions", hidden: true });
    const totalHours = h("p", { class: "hint", role: "status" });
    function renderItems() {
      itemsBody.replaceChildren(...items.map((item, index) => {
        const phase = h("input", { value: item.phase, maxlength: "80", "aria-label": `Fase de la tarea ${index + 1}`, oninput: (ev) => { item.phase = ev.target.value; } });
        const desc = h("input", { value: item.description, maxlength: "300", "aria-label": `Tarea ${index + 1}`, oninput: (ev) => { item.description = ev.target.value; } });
        const hours = h("input", { value: String(item.hours).replace(".", ","), inputmode: "decimal", class: "factory-hours", "aria-label": `Horas de la tarea ${index + 1}`, oninput: (ev) => { item.hours = Number(ev.target.value.replace(",", ".")); updateTotal(); } });
        return h("tr", {}, h("td", {}, phase), h("td", {}, desc), h("td", {}, hours),
          h("td", {}, h("button", { class: "icon-button", type: "button", "aria-label": `Quitar tarea ${index + 1}`, onclick: () => { items.splice(index, 1); renderItems(); } }, icon("close", { size: 14 }))));
      }));
      updateTotal();
    }
    function updateTotal() {
      const sum = items.reduce((acc, i) => acc + (Number.isFinite(i.hours) ? i.hours : 0), 0);
      totalHours.textContent = `${items.length} tareas, ${hoursText(sum)} horas (sin guardar hasta pulsar Guardar desglose).`;
    }
    async function saveItems() {
      try {
        e = await api.saveWorkItems(e.id, items.map((i) => ({ ...i, hours: Number(i.hours) })));
        toast("Desglose guardado.");
        renderBudget();
        await loadList();
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    // ----- Presupuesto -----
    const rate = h("input", { id: "factory-rate", inputmode: "decimal", value: String(e.hourly_rate_cents / 100).replace(".", ",") });
    const contingency = h("input", { id: "factory-contingency", type: "number", min: "0", max: "100", value: String(e.contingency_pct) });
    const vat = h("input", { id: "factory-vat", inputmode: "decimal", value: String(e.vat_bp / 100).replace(".", ",") });
    const budgetBox = h("div", { class: "factory-budget" });
    function renderBudget() {
      const b = e.budget;
      const row = (label, value, strong = false) => h("tr", {}, h("th", { scope: "row" }, label), h("td", {}, strong ? h("strong", {}, value) : value));
      budgetBox.replaceChildren(h("table", { class: "factory-budget-table" },
        h("caption", { class: "visually-hidden" }, "Presupuesto"),
        h("tbody", {},
          row(`${hoursText(b.hours)} h a ${euros(b.hourly_rate_cents)}/h`, euros(b.subtotal_cents)),
          row(`Imprevistos (${b.contingency_pct} %)`, euros(b.contingency_cents)),
          row("Base imponible", euros(b.base_cents)),
          row(`IVA (${hoursText(b.vat_bp / 100)} %)`, euros(b.vat_cents)),
          row("Total", euros(b.total_cents), true))));
    }
    async function saveBudget() {
      const rateCents = toCents(rate.value);
      const vatBp = toCents(vat.value); // mismo cálculo: 21 → 2100 puntos básicos
      const pct = contingency.value.trim() === "" ? NaN : Number(contingency.value);
      if (rateCents === null || vatBp === null || vatBp > 10000 || !Number.isInteger(pct) || pct < 0 || pct > 100) {
        return toast("Revisa la tarifa, los imprevistos (0-100) y el IVA (0-100).", { error: true });
      }
      try {
        e = await api.updateEngagement(e.id, { hourly_rate_cents: rateCents, contingency_pct: pct, vat_bp: vatBp });
        renderBudget();
        toast("Presupuesto recalculado.");
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    // ----- Propuesta -----
    const proposalLine = h("p", { class: "hint", role: "status" });
    const renderProposal = () => {
      proposalLine.replaceChildren(e.proposal_document_id
        ? h("a", { href: `#/writing/${encodeURIComponent(e.proposal_document_id)}` }, "Abrir la propuesta en Writing")
        : "Todavía no hay propuesta.");
    };
    async function makeProposal() {
      try {
        const result = await api.engagementProposal(e.id);
        e = { ...e, proposal_document_id: result.document_id };
        renderProposal();
        toast(result.created ? "Propuesta creada en Writing." : `Propuesta actualizada (versión ${result.version}).`);
      } catch (error) {
        toast(error.message, { error: true });
      }
    }

    renderReqs();
    renderItems();
    renderBudget();
    renderProposal();
    sheet.append(
      h("section", { class: "factory-section" },
        h("div", { class: "factory-grid" },
          h("label", { class: "field" }, h("span", {}, "Cliente"), client),
          h("label", { class: "field" }, h("span", {}, "Encargo"), title),
          h("label", { class: "field" }, h("span", {}, "Estado"), status)),
        h("label", { class: "field" }, h("span", {}, "Brief"), brief),
        e.project_id ? h("p", { class: "hint" }, h("a", { href: `#/projects/${encodeURIComponent(e.project_id)}` }, "Ver el proyecto del encargo")) : null,
        h("div", { class: "factory-actions" },
          h("button", { class: "button primary small", type: "button", onclick: saveHeader }, "Guardar"),
          h("button", { class: "button danger small", type: "button", onclick: remove }, "Eliminar encargo"))),
      h("section", { class: "factory-section" },
        h("h2", {}, "Requisitos"),
        reqList,
        h("form", { class: "factory-add", onsubmit: addReq }, newKind, newText, h("button", { class: "button secondary small", type: "submit" }, "Añadir")),
        h("div", { class: "factory-actions" },
          h("button", { class: "button secondary small", type: "button", onclick: () => suggest(reqSuggestions, api.suggestRequirements, (r) => `${kindLabel[r.kind]}: ${r.text}`, (picked) => { reqs.push(...picked); renderReqs(); }) }, "Proponer con IA"),
          h("button", { class: "button primary small", type: "button", onclick: saveReqs }, "Guardar requisitos")),
        reqSuggestions),
      h("section", { class: "factory-section" },
        h("h2", {}, "Desglose del trabajo"),
        h("table", { class: "factory-items" },
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Fase"), h("th", { scope: "col" }, "Tarea"), h("th", { scope: "col" }, "Horas"), h("th", { scope: "col" }, h("span", { class: "visually-hidden" }, "Acciones")))),
          itemsBody),
        totalHours,
        h("div", { class: "factory-actions" },
          h("button", { class: "button secondary small", type: "button", onclick: () => { items.push({ phase: items.at(-1)?.phase ?? "Desarrollo", description: "", hours: 1, origin: "usuario" }); renderItems(); itemsBody.querySelector("tr:last-child td:nth-child(2) input")?.focus(); } }, "Añadir tarea"),
          h("button", { class: "button secondary small", type: "button", onclick: () => suggest(workSuggestions, api.suggestWorkItems, (i) => `${i.phase}: ${i.description} (${hoursText(i.hours)} h)`, (picked) => { items.push(...picked); renderItems(); }) }, "Proponer con IA"),
          h("button", { class: "button primary small", type: "button", onclick: saveItems }, "Guardar desglose")),
        workSuggestions),
      h("section", { class: "factory-section" },
        h("h2", {}, "Presupuesto"),
        h("div", { class: "factory-grid" },
          h("label", { class: "field" }, h("span", {}, "Tarifa (€/hora)"), rate),
          h("label", { class: "field" }, h("span", {}, "Imprevistos (%)"), contingency),
          h("label", { class: "field" }, h("span", {}, "IVA (%)"), vat)),
        h("p", { class: "hint" }, "El IVA por defecto es el tipo general en España. Compruébalo para cada servicio y cliente."),
        h("div", { class: "factory-actions" }, h("button", { class: "button secondary small", type: "button", onclick: saveBudget }, "Recalcular")),
        budgetBox),
      h("section", { class: "factory-section" },
        h("h2", {}, "Propuesta"),
        h("p", { class: "hint" }, "Se escribe en Writing con lo guardado aquí. Revísala y completa las condiciones antes de enviarla."),
        proposalLine,
        h("div", { class: "factory-actions" }, h("button", { class: "button primary small", type: "button", onclick: makeProposal }, "Crear o actualizar propuesta"))),
    );
    return sheet;
  }

  const startGeneration = paneGeneration;
  await loadList();
  if (paneGeneration !== startGeneration) return; // ya se abrió «Nuevo encargo» mientras cargaba
  if (engagementId) await openEngagement();
  else pane.append(emptyState({ title: "Fábrica de software", text: "Un encargo lleva el trabajo de un cliente desde el brief hasta la propuesta, con requisitos, desglose y presupuesto.", action: h("button", { class: "button primary", type: "button", onclick: showNewForm }, "Nuevo encargo") }));
}
