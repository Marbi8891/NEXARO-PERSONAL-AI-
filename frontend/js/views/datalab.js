// Data Lab (ADR-0028, revisada por ADR-0030): CSV y JSON procesados en el navegador. Persistir es
// decisión del usuario: «Guardar en Archivos» lo deja en el almacenamiento común y «Abrir desde
// Archivos» lo trae de vuelta (se descarga y se procesa aquí). Lo único que sale hacia el modelo
// es el resumen de summarize(), y el usuario lo ve tal cual antes de enviarlo.
import { api } from "../api.js";
import { barChart } from "../components/chart.js";
import { emptyState, errorState, loadingState } from "../components/states.js";
import { popover } from "../components/popover.js";
import { toast } from "../components/toast.js";
import { clear, h } from "../dom.js";
import { renderMarkdown } from "../markdown.js";
import { takeDatalabFile } from "../state.js";
import { CLEANERS, DatasetError, MAX_BYTES, chartSeries, clean, dropColumn, filterRows, readDataset, summarize, toCsv, toJson, withTypes } from "../dataset.js";

const PAGE = 50;
const TYPE_LABELS = { number: "Número", text: "Texto", date: "Fecha", boolean: "Sí/No", empty: "Vacía" };
const OPERATORS = [["contains", "contiene"], ["eq", "es igual a"], ["gt", "mayor que"], ["lt", "menor que"]];
const MAX_QUESTION = 1000;
const format = (value) => (typeof value === "number" ? value.toLocaleString("es-ES", { maximumFractionDigits: 2 }) : value ?? "—");

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = h("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const baseName = (name) => name.replace(/\.[^.]+$/, "") || "datos";

export async function datalabView({ container, shell }) {
  shell.setTitle("Data Lab");
  const root = h("div", { class: "page-body stack datalab" });
  container.append(root);

  let dataset = null;
  const history = []; // conjuntos anteriores, para deshacer la limpieza
  let filter = { query: "", column: null, operator: "contains", value: "" };
  let page = 0;
  let chartColumn = 0;

  // ----- Carga -----
  const input = h("input", { id: "datalab-file", type: "file", accept: ".csv,.tsv,.txt,.json,text/csv,application/json", class: "visually-hidden", onchange: () => input.files[0] && load(input.files[0]) });
  const drop = h("label", { class: "datalab-drop", for: "datalab-file" },
    h("strong", {}, "Elige un archivo CSV o JSON"),
    h("span", {}, "o arrástralo aquí. Hasta 10 MB y 100 000 filas."),
    h("span", { class: "hint" }, "Se procesa en este navegador. Solo se guarda si pulsas «Guardar en Archivos»."));

  // Abrir un archivo de datos del almacenamiento común.
  const stored = popover({
    trigger: { class: "button secondary", "aria-label": "Abrir desde Archivos", content: ["Abrir desde Archivos"] },
    panelClass: "menu stored-files-menu",
    panelLabel: "Archivos de datos",
    onOpen: async (panel) => {
      panel.replaceChildren(h("p", { class: "picker-group" }, "Cargando..."));
      try {
        const { files } = await api.files({ kind: "data" });
        panel.replaceChildren(files.length
          ? h("p", { class: "picker-group" }, "Tus archivos de datos")
          : h("p", { class: "picker-status" }, "No tienes archivos de datos guardados."),
        ...files.map((f) => h("button", { class: "menu-item", type: "button", onclick: () => { stored.close(); openStored(f.id); } }, f.name)));
      } catch (error) {
        panel.replaceChildren(h("p", { class: "picker-status" }, error.message));
      }
    },
  });
  async function openStored(fileId) {
    try {
      const [meta, text] = await Promise.all([api.file(fileId), api.fileText(fileId), projectsReady]);
      loadText(meta.name, text, meta.project_id);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }
  drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("is-over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("is-over"));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    drop.classList.remove("is-over");
    const file = event.dataTransfer?.files?.[0];
    if (file) load(file);
  });

  async function load(file) {
    if (file.size > MAX_BYTES) return toast("El archivo supera 10 MB.", { error: true });
    loadText(file.name, await file.text());
  }

  function loadText(name, text, projectId = null) {
    try {
      dataset = readDataset(name, text);
    } catch (error) {
      toast(error instanceof DatasetError ? error.message : "No se pudo leer el archivo.", { error: true });
      return;
    }
    if (projectId && [...projectSelect.options].some((o) => o.value === projectId)) projectSelect.value = projectId;
    history.length = 0;
    filter = { query: "", column: null, operator: "contains", value: "" };
    page = 0;
    chartColumn = Math.max(0, dataset.columns.findIndex((c) => c.type === "number"));
    review.hidden = true;
    answer.replaceChildren();
    draw();
  }

  function change(next, message) {
    history.push(dataset);
    if (history.length > 20) history.shift();
    dataset = next;
    page = 0;
    if (chartColumn >= dataset.columns.length) chartColumn = 0;
    draw();
    toast(message);
  }

  function draw() {
    clear(root);
    if (!dataset) {
      root.append(input, drop, h("div", { class: "datalab-or" }, stored.element));
      return;
    }
    const rows = filterRows(dataset, filter);
    root.append(input, overview(), columnsPanel(), tablePanel(rows), chartPanel(), analysisPanel());
  }

  // ----- Resumen y acciones -----
  function overview() {
    const undo = h("button", { class: "button secondary small", type: "button", disabled: !history.length, onclick: () => { dataset = history.pop(); page = 0; draw(); toast("Cambio deshecho."); } }, "Deshacer");
    const cleaners = Object.entries(CLEANERS).map(([key, { label }]) => h("button", { class: "chip", type: "button", onclick: () => {
      const before = dataset.rows.length;
      const next = clean(dataset, key);
      const removed = before - next.rows.length;
      change(next, key === "trim" ? "Espacios sobrantes eliminados." : `${removed} ${removed === 1 ? "fila eliminada" : "filas eliminadas"}.`);
    } }, label));
    const exportName = baseName(dataset.name);
    return h("section", { class: "datalab-head", "aria-label": "Conjunto de datos" },
      h("div", {},
        h("h2", {}, dataset.name),
        h("p", { class: "hint" }, `${dataset.rows.length.toLocaleString("es-ES")} filas, ${dataset.columns.length} columnas.`)),
      h("div", { class: "datalab-actions" },
        cleaners, undo,
        h("button", { class: "button secondary small", type: "button", onclick: () => download(`${exportName}.csv`, toCsv(dataset, filterRows(dataset, filter)), "text/csv;charset=utf-8") }, "Exportar CSV"),
        h("button", { class: "button secondary small", type: "button", onclick: () => download(`${exportName}.json`, toJson(dataset, filterRows(dataset, filter)), "application/json") }, "Exportar JSON"),
        h("button", { class: "button secondary small", type: "button", onclick: saveToFiles }, "Guardar en Archivos"),
        h("button", { class: "button secondary small", type: "button", onclick: () => { dataset = null; history.length = 0; input.value = ""; draw(); } }, "Cerrar archivo")),
    );
  }

  // Guarda el estado actual (con la limpieza aplicada) como CSV en el almacenamiento común.
  async function saveToFiles() {
    const name = `${baseName(dataset.name)}.csv`;
    try {
      await api.uploadFile(new Blob([toCsv(dataset)], { type: "text/csv" }), name, { projectId: projectSelect.value || null, source: "datalab" });
      toast(`«${name}» guardado en Archivos.`);
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  // ----- Columnas: tipo y estadísticas -----
  function columnsPanel() {
    const { columns } = summarize(dataset, { sampleRows: 0 });
    const body = columns.map((c, index) => h("tr", {},
      h("th", { scope: "row" }, c.name),
      h("td", {}, TYPE_LABELS[c.type]),
      h("td", { class: "num" }, format(c.missing)),
      h("td", { class: "num" }, format(c.unique)),
      h("td", {}, c.type === "number" ? `${format(c.min)} / ${format(c.mean)} / ${format(c.max)}` : c.type === "date" ? `${c.min} – ${c.max}` : c.top.slice(0, 3).map(([v, n]) => `${v} (${n})`).join(", ") || "—"),
      h("td", {}, h("button", { class: "button secondary small", type: "button", "aria-label": `Quitar la columna ${c.name}`, disabled: dataset.columns.length === 1, onclick: () => change(withTypes(dropColumn(dataset, index)), `Columna «${c.name}» quitada.`) }, "Quitar"))));
    return h("details", { class: "datalab-section", open: true },
      h("summary", {}, "Columnas"),
      h("div", { class: "table-scroll" }, h("table", { class: "table compact" },
        h("thead", {}, h("tr", {}, ["Columna", "Tipo", "Vacíos", "Distintos", "Mín / media / máx o más frecuentes", ""].map((t) => h("th", { scope: "col" }, t)))),
        h("tbody", {}, body))));
  }

  // ----- Tabla con filtro y paginación (solo se pinta una página) -----
  function tablePanel(rows) {
    const pages = Math.max(1, Math.ceil(rows.length / PAGE));
    page = Math.min(page, pages - 1);
    const query = h("input", { id: "datalab-search", type: "search", value: filter.query, placeholder: "Buscar en todas las columnas", "aria-label": "Buscar en los datos" });
    const column = h("select", { id: "datalab-column", "aria-label": "Columna del filtro" }, h("option", { value: "" }, "Cualquier columna"), dataset.columns.map((c, i) => h("option", { value: String(i), selected: filter.column === i }, c.name)));
    const operator = h("select", { id: "datalab-operator", "aria-label": "Condición" }, OPERATORS.map(([value, label]) => h("option", { value, selected: filter.operator === value }, label)));
    const value = h("input", { id: "datalab-value", type: "text", value: filter.value, placeholder: "Valor", "aria-label": "Valor del filtro" });
    const apply = (event) => {
      event.preventDefault();
      filter = { query: query.value, column: column.value === "" ? null : Number(column.value), operator: operator.value, value: value.value.trim() };
      page = 0;
      draw();
      document.getElementById("datalab-search")?.focus();
    };
    const visible = rows.slice(page * PAGE, (page + 1) * PAGE);
    const pager = h("div", { class: "pager" },
      h("button", { class: "button secondary small", type: "button", disabled: page === 0, onclick: () => { page -= 1; draw(); } }, "Anterior"),
      h("span", { role: "status" }, `${rows.length.toLocaleString("es-ES")} ${rows.length === 1 ? "fila" : "filas"}${rows.length !== dataset.rows.length ? " filtradas" : ""}, página ${page + 1} de ${pages}`),
      h("button", { class: "button secondary small", type: "button", disabled: page >= pages - 1, onclick: () => { page += 1; draw(); } }, "Siguiente"));
    return h("section", { class: "datalab-section", "aria-label": "Datos" },
      h("form", { class: "datalab-filter", onsubmit: apply },
        query, column, operator, value,
        h("button", { class: "button secondary small", type: "submit" }, "Filtrar"),
        filter.query || filter.value ? h("button", { class: "button secondary small", type: "button", onclick: () => { filter = { query: "", column: null, operator: "contains", value: "" }; page = 0; draw(); } }, "Quitar filtro") : null),
      visible.length
        ? h("div", { class: "table-scroll" }, h("table", { class: "table compact datalab-table" },
          h("thead", {}, h("tr", {}, dataset.columns.map((c) => h("th", { scope: "col", class: c.type === "number" ? "num" : null }, c.name)))),
          h("tbody", {}, visible.map((r) => h("tr", {}, r.map((cell, i) => h("td", { class: dataset.columns[i].type === "number" ? "num" : null }, cell)))))))
        : emptyState({ title: "Sin resultados", text: "Ninguna fila cumple el filtro." }),
      pager);
  }

  // ----- Gráfico de una columna -----
  function chartPanel() {
    const select = h("select", { id: "datalab-chart-column", "aria-label": "Columna del gráfico", onchange: (event) => { chartColumn = Number(event.target.value); draw(); } },
      dataset.columns.map((c, i) => h("option", { value: String(i), selected: i === chartColumn }, c.name)));
    const series = chartSeries(dataset, chartColumn);
    const numeric = dataset.columns[chartColumn].type === "number";
    return h("details", { class: "datalab-section", open: true },
      h("summary", {}, "Gráfico"),
      h("div", { class: "datalab-filter" }, select, h("span", { class: "hint" }, numeric ? "Distribución en 10 tramos." : "Los 10 valores más frecuentes.")),
      series.length
        ? barChart({ data: series, valueKey: "count", labelKey: "label", formatLabel: String, label: dataset.columns[chartColumn].name, unit: "filas", periodNoun: numeric ? "tramos" : "valores", maxWord: numeric ? "por tramo" : "por valor", keyHeader: numeric ? "Tramo" : "Valor" })
        : h("p", { class: "hint" }, "La columna no tiene valores."));
  }

  // ----- Análisis con IA: primero se enseña lo que se enviará -----
  // Se crean una vez: filtrar o limpiar no borra la pregunta ni la última respuesta.
  const question = h("textarea", { id: "datalab-question", rows: "3", maxlength: String(MAX_QUESTION), placeholder: "Ej.: ¿qué región tiene el importe medio más alto?", "aria-label": "Pregunta sobre los datos" });
  const review = h("div", { class: "datalab-review", hidden: true });
  const answer = h("div", { class: "datalab-answer", "aria-live": "polite" });
  // Proyecto opcional (ADR-0029): sus instrucciones, agente y modelo entran en el análisis.
  const projectSelect = h("select", { id: "datalab-project", "aria-label": "Proyecto", hidden: true }, h("option", { value: "" }, "Sin proyecto"));
  const projectsReady = api.projects().then(({ projects }) => {
    projectSelect.append(...projects.map((p) => h("option", { value: p.id }, p.name)));
    projectSelect.hidden = !projects.length;
  }).catch(() => {});

  function analysisPanel() {
    function prepare(event) {
      event.preventDefault();
      if (!question.value.trim()) return toast("Escribe una pregunta.", { error: true });
      const summary = summarize(dataset);
      review.hidden = false;
      review.replaceChildren(
        h("p", {}, h("strong", {}, "Se enviará exactamente esto al modelo"), " (esquema, estadísticas y las primeras 10 filas; el resto del archivo no sale del navegador):"),
        h("pre", { class: "datalab-payload", tabindex: "0" }, JSON.stringify(summary, null, 2)),
        h("div", { class: "proposal-actions" },
          h("button", { class: "button primary small", type: "button", onclick: () => send(summary, question.value.trim()) }, "Enviar"),
          h("button", { class: "button secondary small", type: "button", onclick: () => { review.hidden = true; } }, "Cancelar")));
      review.querySelector("button")?.focus();
    }

    async function send(summary, text) {
      review.hidden = true;
      answer.replaceChildren(loadingState("Analizando..."));
      try {
        const result = await api.analyzeData(summary, text, projectSelect.value || null);
        answer.replaceChildren(result.refused ? h("p", { class: "message-note" }, result.answer) : h("div", { class: "md" }, renderMarkdown(result.answer)));
      } catch (error) {
        answer.replaceChildren(errorState(error.message));
      }
    }

    return h("section", { class: "datalab-section", "aria-label": "Preguntar a la IA" },
      h("h2", {}, "Preguntar sobre los datos"),
      h("p", { class: "hint" }, "El modelo solo ve el resumen y unas filas de muestra, no el archivo completo. Revisa sus cifras antes de usarlas."),
      h("form", { class: "datalab-ask", onsubmit: prepare }, question, h("div", { class: "datalab-filter" }, projectSelect, h("button", { class: "button secondary small", type: "submit" }, "Revisar y enviar"))),
      review, answer);
  }

  draw();
  const pending = takeDatalabFile();
  if (pending) await openStored(pending);
  return () => stored.destroy();
}
